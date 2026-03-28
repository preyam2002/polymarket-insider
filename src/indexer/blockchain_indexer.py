import os
import json
import yaml
import logging
from datetime import datetime
from typing import List, Dict, Optional, Any
from dataclasses import dataclass, asdict
from web3 import Web3
from web3.middleware import ExtraDataToPOAMiddleware
import requests
from concurrent.futures import ThreadPoolExecutor, as_completed
from tqdm import tqdm

from src.utils.data_collector import DataCollector

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)


@dataclass
class Trade:
    tx_hash: str
    log_index: int
    transaction_index: int
    block_number: int
    timestamp: int
    wallet_address: str
    market_question: str
    condition_id: str
    outcome: str
    amount_usd: float
    maker_fee: float
    taker_fee: float
    trade_type: str
    token_id: str = ""  # ERC1155 token ID for subgraph lookup


@dataclass
class WalletDeposit:
    tx_hash: str
    log_index: int
    transaction_index: int
    block_number: int
    timestamp: int
    wallet_address: str
    amount_usdc: float


@dataclass
class MarketInfo:
    condition_id: str
    question: str
    end_date: int
    outcome_prices: Dict[str, float]
    volume_usd: float
    resolved: bool = False
    resolution: Optional[str] = None


SUBGRAPH_POSITIONS = "https://api.goldsky.com/api/public/project_cl6mb8i9h0003e201j6li0diw/subgraphs/positions-subgraph/0.0.7/gn"
SUBGRAPH_ACTIVITY = "https://api.goldsky.com/api/public/project_cl6mb8i9h0003e201j6li0diw/subgraphs/activity-subgraph/0.0.4/gn"
SUBGRAPH_LEGACY = "https://api.thegraph.com/subgraphs/name/polymarket/matic-markets"


class PolymarketIndexer:
    POLYMARKET_EXCHANGE = "0x4bFb41d5B3570DeFd03C39a9A4D8dE6Bd8B8982E"
    USDC_E = "0x2791Bca1f2de4661ED88A30c99A7a9449Aa84174"
    
    ORDER_FILLED_EVENT = "OrderFilled(bytes32,address,address,uint256,uint256,uint256,uint256,uint256)"
    # Filled at runtime: keccak256(ORDER_FILLED_EVENT)
    ORDER_FILLED_SIG = ""
    TRANSFER_SIG = "0xddf252ad1be2c89b69c2b068fc378daa952ba7f163c4a11628f55a4df523b3ef"
    
    def __init__(self, config_path: str = "config/config.yaml"):
        with open(config_path, 'r') as f:
            self.config = yaml.safe_load(f)

        self.rpc_url = self._select_rpc_url()
        self.w3 = Web3(Web3.HTTPProvider(self.rpc_url, request_kwargs={'timeout': 30}))

        # Polygon is PoA-style; required for some providers
        try:
            self.w3.middleware_onion.inject(ExtraDataToPOAMiddleware, layer=0)
        except Exception:
            pass

        # Fail fast if provider requires auth (401/403)
        _ = self.w3.eth.block_number

        # Compute correct topic0 for OrderFilled
        sig = Web3.keccak(text=self.ORDER_FILLED_EVENT).hex()
        if not sig.startswith('0x'):
            sig = '0x' + sig
        self.ORDER_FILLED_SIG = sig

        logger.info(f"Connected to Polygon RPC: {self.rpc_url}. Current block: {self.w3.eth.block_number}")
        
        self.usdc_price = self._get_usdc_price()
        self.batch_size = 5000
        self.max_workers = 4

        self.collector = DataCollector()

        self._block_ts_cache: Dict[int, int] = {}

    def _select_rpc_url(self) -> str:
        env = os.environ.get('POLYGON_RPC_URL')
        cfg = None
        if isinstance(self.config, dict):
            cfg = self.config.get('POLYGON_RPC_URL')

        candidates = [u for u in [env, cfg] if u]
        candidates.extend([
            "https://rpc.ankr.com/polygon",
            "https://polygon-bor.publicnode.com",
            "https://polygon-rpc.com",
        ])

        last_err: Optional[Exception] = None
        for url in candidates:
            try:
                w3 = Web3(Web3.HTTPProvider(url, request_kwargs={'timeout': 10}))
                if not w3.is_connected():
                    continue
                _ = w3.eth.block_number
                return url
            except Exception as e:
                last_err = e
                continue

        raise ConnectionError(f"Cannot connect to any Polygon RPC. Last error: {last_err}")
    
    def _get_usdc_price(self) -> float:
        try:
            response = requests.get(
                "https://api.coingecko.com/api/v3/simple/price",
                params={"ids": "usd-coin", "vs_currencies": "usd"},
                timeout=10
            )
            return response.json().get("usd-coin", {}).get("usd", 1.0)
        except Exception as e:
            logger.warning(f"Failed to get USDC price: {e}. Using 1.0")
            return 1.0
    
    def _get_block_timestamp(self, block_num: int) -> int:
        try:
            if block_num in self._block_ts_cache:
                return self._block_ts_cache[block_num]
            block = self.w3.eth.get_block(block_num)
            ts = int(block.get('timestamp'))
            self._block_ts_cache[block_num] = ts
            return ts
        except Exception as e:
            logger.warning(f"Failed to get block {block_num} timestamp: {e}")
            return int(datetime.utcnow().timestamp())
    
    def _fetch_logs(self, from_block: int, to_block: int, address: str, topics: List[str]) -> List[Dict]:
        try:
            filter_params = {
                'fromBlock': from_block,
                'toBlock': to_block,
                'address': Web3.to_checksum_address(address),
                # web3.py accepts topic0 as hex string
                'topics': topics,
            }
            
            logs = self.w3.eth.get_logs(filter_params)
            return [dict(log) for log in logs]
        except Exception as e:
            logger.warning(f"Failed to fetch logs {from_block}-{to_block}: {e}")
            return []
    
    def _parse_order_filled(self, log: Dict) -> Optional[Trade]:
        """Parse OrderFilled event. Structure: topics[1]=orderHash, [2]=maker, [3]=taker;
           data: makerAssetId, takerAssetId, makerAmountFilled, takerAmountFilled, fee"""
        try:
            data = log['data'] if isinstance(log['data'], str) else log['data'].hex()
            if not data.startswith('0x'):
                data = '0x' + data
            
            # Need 5 uint256s (160 bytes = 320 hex chars) + 0x
            if len(data) < 322:
                return None
            
            maker = '0x' + log['topics'][2].hex()[-40:]
            taker = '0x' + log['topics'][3].hex()[-40:]
            
            maker_asset_id = int(data[2:66], 16) if len(data) > 64 else 0
            taker_asset_id = int(data[66:130], 16) if len(data) > 128 else 0
            maker_amount_filled = int(data[130:194], 16) if len(data) > 192 else 0
            taker_amount_filled = int(data[194:258], 16) if len(data) > 256 else 0
            fee = int(data[258:322], 16) if len(data) > 320 else 0
            
            timestamp = self._get_block_timestamp(log['blockNumber'])
            
            collateral_amount = 0
            if maker_asset_id == 0:
                collateral_amount = maker_amount_filled
            elif taker_asset_id == 0:
                collateral_amount = taker_amount_filled

            amount_usd = (collateral_amount / 1e6) * self.usdc_price if collateral_amount else 0.0

            outcome_token_id = maker_asset_id if maker_asset_id else taker_asset_id
            token_id = hex(outcome_token_id) if outcome_token_id else ""
            
            return Trade(
                tx_hash=log['transactionHash'].hex(),
                log_index=int(log.get('logIndex', 0) or 0),
                transaction_index=int(log.get('transactionIndex', 0) or 0),
                block_number=log['blockNumber'],
                timestamp=timestamp,
                wallet_address=Web3.to_checksum_address(taker),
                market_question="",
                condition_id="",
                outcome="",
                amount_usd=amount_usd,
                maker_fee=fee / 1e6,
                taker_fee=0,
                trade_type="taker",
                token_id=token_id
            )
        except Exception as e:
            logger.debug(f"Failed to parse OrderFilled: {e}")
            return None
    
    def _parse_transfer(self, log: Dict) -> Optional[WalletDeposit]:
        try:
            from_addr = '0x' + log['topics'][1].hex()[-40:]
            to_addr = '0x' + log['topics'][2].hex()[-40:]
            
            amount_hex = log['data'][2:66] if len(log['data']) > 64 else '0x0'
            amount = int(amount_hex, 16)
            
            if amount < 1000000:
                return None
            
            timestamp = self._get_block_timestamp(log['blockNumber'])
            
            return WalletDeposit(
                tx_hash=log['transactionHash'].hex(),
                log_index=int(log.get('logIndex', 0) or 0),
                transaction_index=int(log.get('transactionIndex', 0) or 0),
                block_number=log['blockNumber'],
                timestamp=timestamp,
                wallet_address=Web3.to_checksum_address(to_addr),
                amount_usdc=amount / 1e6,
            )
        except Exception as e:
            logger.debug(f"Failed to parse Transfer: {e}")
            return None
    
    def _get_trades_in_range(self, from_block: int, to_block: int) -> List[Trade]:
        logs = self._fetch_logs(from_block, to_block, self.POLYMARKET_EXCHANGE, [self.ORDER_FILLED_SIG])
        
        trades = []
        for log in logs:
            trade = self._parse_order_filled(log)
            if trade:
                trades.append(trade)
        
        return trades
    
    def _get_deposits_in_range(self, from_block: int, to_block: int) -> List[WalletDeposit]:
        logs = self._fetch_logs(from_block, to_block, self.USDC_E, [self.TRANSFER_SIG])
        
        deposits = []
        for log in logs:
            deposit = self._parse_transfer(log)
            if deposit:
                deposits.append(deposit)
        
        return deposits

    def _address_topic(self, address: str) -> str:
        a = address.lower()
        if a.startswith('0x'):
            a = a[2:]
        return '0x' + ('0' * 24) + a

    def _fetch_usdc_transfers_to(self, wallet: str, from_block: int, to_block: int) -> List[Dict]:
        """Fetch USDC Transfer logs where `to` equals wallet."""
        topic_to = self._address_topic(wallet)
        try:
            filter_params = {
                'fromBlock': from_block,
                'toBlock': to_block,
                'address': Web3.to_checksum_address(self.USDC_E),
                'topics': [self.TRANSFER_SIG, None, topic_to],
            }
            logs = self.w3.eth.get_logs(filter_params)
            return [dict(l) for l in logs]
        except Exception:
            return []

    def find_first_usdc_deposit(self, wallet: str, to_block: int, start_block: int = 5013591) -> Optional[WalletDeposit]:
        """Binary-search earliest USDC.e Transfer(to=wallet) up to to_block."""
        # First confirm there is any deposit at all
        if not self._fetch_usdc_transfers_to(wallet, start_block, to_block):
            return None

        lo = start_block
        hi = to_block
        # Narrow down to earliest block with a matching log
        while lo < hi:
            mid = (lo + hi) // 2
            logs = self._fetch_usdc_transfers_to(wallet, start_block, mid)
            if logs:
                hi = mid
            else:
                lo = mid + 1

        # Fetch logs in the earliest block (or small range)
        logs = self._fetch_usdc_transfers_to(wallet, lo, lo)
        if not logs:
            # Fallback: small window
            logs = self._fetch_usdc_transfers_to(wallet, max(start_block, lo - 10), lo)
        if not logs:
            return None

        # Choose earliest by (blockNumber, transactionIndex, logIndex)
        def sort_key(l):
            return (l.get('blockNumber', 0), l.get('transactionIndex', 0), l.get('logIndex', 0))

        first = sorted(logs, key=sort_key)[0]
        deposit = self._parse_transfer(first)
        return deposit

    def index_first_deposits_for_wallets(self, wallets: List[str], to_block: int, start_block: int = 5013591, max_wallets: int = 200) -> List[WalletDeposit]:
        """Index first USDC.e deposit for each wallet (bounded)."""
        wallets = [w for w in wallets if w][:max_wallets]
        out: List[WalletDeposit] = []
        for w in wallets:
            dep = self.find_first_usdc_deposit(w, to_block=to_block, start_block=start_block)
            if dep:
                out.append(dep)
        return out
    
    def index_blocks(
        self,
        from_block: int,
        to_block: int,
        progress: bool = True,
        index_first_deposits: bool = False,
    ) -> tuple[List[Trade], List[WalletDeposit]]:
        all_trades = []
        all_deposits: List[WalletDeposit] = []
        
        blocks = list(range(from_block, to_block + 1, self.batch_size))
        
        iterator = tqdm(blocks, desc="Indexing blocks") if progress else blocks
        
        for batch_start in iterator:
            batch_end = min(batch_start + self.batch_size - 1, to_block)
            
            trades = self._get_trades_in_range(batch_start, batch_end)
            deposits: List[WalletDeposit] = []
            
            all_trades.extend(trades)
            all_deposits.extend(deposits)
            
            if progress:
                iterator.set_postfix({
                    'trades': len(all_trades),
                    'deposits': len(all_deposits)
                })
        
        logger.info(f"Indexed {len(all_trades)} trades and {len(all_deposits)} deposits")

        if index_first_deposits and all_trades:
            wallets = list({t.wallet_address for t in all_trades if t.wallet_address})
            logger.info(f"Indexing first deposits for {len(wallets)} wallets...")
            all_deposits = self.index_first_deposits_for_wallets(wallets, to_block=to_block)

        return all_trades, all_deposits
    
    def _fetch_condition_from_token_id(self, token_id: str) -> Optional[tuple[str, int]]:
        """Fetch (condition_id, outcome_index) from token ID via Positions subgraph."""
        if not token_id or token_id == "0x0":
            return None
        try:
            if token_id.startswith('0x'):
                tid = str(int(token_id, 16))
            else:
                tid = token_id
            query = """
            query($id: ID!) {
                tokenIdCondition(id: $id) {
                    id
                    complement
                    outcomeIndex
                    condition { id }
                }
            }
            """
            resp = requests.post(
                SUBGRAPH_POSITIONS,
                json={'query': query, 'variables': {'id': tid}},
                timeout=15
            )
            data = resp.json()
            if 'errors' in data:
                logger.debug(f"Subgraph errors: {data['errors']}")
                return None
            tc = data.get('data', {}).get('tokenIdCondition')
            if not tc:
                return None
            cond_obj = tc.get('condition') or {}
            cond = cond_obj.get('id')
            if not cond:
                return None
            outcome_index = int(tc.get('outcomeIndex') or 0)
            return (cond, outcome_index)
        except Exception as e:
            logger.debug(f"Subgraph lookup for token: {e}")
            return None
    
    def enrich_trades_with_condition(self, trades: List[Trade]) -> List[Trade]:
        """Enrich trades with condition_id and outcome from subgraph."""
        unique_tokens = list({t.token_id for t in trades if t.token_id and not t.condition_id})
        token_to_cond: Dict[str, tuple[str, int]] = {}
        for tid in unique_tokens[:200]:
            result = self._fetch_condition_from_token_id(tid)
            if result:
                token_to_cond[tid] = result

        condition_ids = list({cond for cond, _ in token_to_cond.values()})
        market_meta = self.collector.get_market_metadata_by_condition_ids(condition_ids)

        for t in trades:
            if t.token_id and t.token_id in token_to_cond:
                cond, outcome_index = token_to_cond[t.token_id]
                t.condition_id = cond
                outcomes = market_meta.get(cond, {}).get('outcomes') or []
                if 0 <= outcome_index < len(outcomes):
                    t.outcome = outcomes[outcome_index]
                else:
                    t.outcome = f"outcome_{outcome_index}"
        return trades
    
    def sync_to_latest(self, from_block: Optional[int] = None) -> tuple[List[Trade], List[WalletDeposit]]:
        current_block = self.w3.eth.block_number
        
        if from_block is None:
            from_block = self.config.get('INDEXER_START_BLOCK', 55000000)
        
        logger.info(f"Syncing from block {from_block} to {current_block}")
        
        return self.index_blocks(from_block, current_block)
    
    def get_market_info_from_subgraph(self, condition_id: str) -> Optional[MarketInfo]:
        try:
            query = """
            query($id: String!) {
                condition(id: $id) {
                    question {
                        title
                        endDateFixed
                    }
                    fixedProductMarketMakers(first: 1) {
                        volume
                        outcomesPrices
                    }
                    resolved
                    questionId
                }
            }
            """
            response = requests.post(
                SUBGRAPH_LEGACY,
                json={'query': query, 'variables': {'id': condition_id}},
                timeout=30
            )
            
            data = response.json()
            if 'errors' in data:
                logger.warning(f"GraphQL errors: {data['errors']}")
                return None
            
            c = data.get('data', {}).get('condition')
            if not c:
                return None
            
            fpmms = c.get('fixedProductMarketMakers', [])
            volume = float(fpmms[0]['volume']) if fpmms else 0
            
            prices = {}
            if fpmms and fpmms[0].get('outcomesPrices'):
                import json
                try:
                    price_list = json.loads(fpmms[0]['outcomesPrices'])
                    prices = {f"outcome_{i}": float(p) for i, p in enumerate(price_list)}
                except:
                    pass
            
            end_date = int(c.get('question', {}).get('endDateFixed', 0)) or int(datetime.utcnow().timestamp()) + 86400 * 30
            
            return MarketInfo(
                condition_id=condition_id,
                question=c.get('question', {}).get('title', ''),
                end_date=end_date,
                outcome_prices=prices,
                volume_usd=volume,
                resolved=c.get('resolved', False)
            )
        except Exception as e:
            logger.debug(f"Failed to get market info: {e}")
            return None
    
    def get_recent_markets(self, limit: int = 100) -> List[MarketInfo]:
        try:
            query = """
            query {
                fixedProductMarketMakers(
                    first: %d,
                    orderBy: endDate,
                    orderDirection: asc,
                    where: {endDate_gt: %d}
                ) {
                    id
                    condition {
                        id
                        question {
                            title
                            endDateFixed
                        }
                        resolved
                    }
                    volume
                    outcomesPrices
                }
            }
            """ % (limit, int(datetime.utcnow().timestamp()))
            
            response = requests.post(
                SUBGRAPH_LEGACY,
                json={'query': query},
                timeout=30
            )
            
            markets = []
            data = response.json()
            for fpm in data.get('data', {}).get('fixedProductMarketMakers', []):
                cond = fpm.get('condition', {})
                question = cond.get('question', {})
                
                prices = {}
                if fpm.get('outcomesPrices'):
                    try:
                        import json
                        price_list = json.loads(fpm['outcomesPrices'])
                        prices = {f"outcome_{i}": float(p) for i, p in enumerate(price_list)}
                    except:
                        pass
                
                markets.append(MarketInfo(
                    condition_id=cond.get('id', ''),
                    question=question.get('title', ''),
                    end_date=int(question.get('endDateFixed', 0)) or 0,
                    outcome_prices=prices,
                    volume_usd=float(fpm.get('volume', 0)),
                    resolved=cond.get('resolved', False)
                ))
            
            return markets
        except Exception as e:
            logger.error(f"Failed to get recent markets: {e}")
            return []


def main():
    import argparse
    import sys
    
    parser = argparse.ArgumentParser(description='Polymarket Blockchain Indexer')
    parser.add_argument('--from-block', type=int, help='Start block')
    parser.add_argument('--to-block', type=int, help='End block')
    parser.add_argument('--sync', action='store_true', help='Sync to latest')
    parser.add_argument('--config', default='config/config.yaml', help='Config path')
    args = parser.parse_args()
    
    try:
        indexer = PolymarketIndexer(args.config)
        
        if args.sync:
            trades, deposits = indexer.sync_to_latest(args.from_block)
        elif args.from_block and args.to_block:
            trades, deposits = indexer.index_blocks(args.from_block, args.to_block)
        else:
            print("Use --sync or --from-block/--to-block")
            sys.exit(1)
        
        print(f"\n=== Results ===")
        print(f"Trades: {len(trades)}")
        print(f"Deposits: {len(deposits)}")
        
        if trades:
            print(f"\nSample trade:")
            t = trades[0]
            print(f"  Tx: {t.tx_hash[:40]}...")
            print(f"  Wallet: {t.wallet_address}")
            print(f"  Amount: ${t.amount_usd:,.2f}")
            print(f"  Block: {t.block_number}")
        
        if deposits:
            print(f"\nSample deposit:")
            d = deposits[0]
            print(f"  Tx: {d.tx_hash[:40]}...")
            print(f"  Wallet: {d.wallet_address}")
            print(f"  Amount: ${d.amount_usdc:,.2f}")
    
    except Exception as e:
        logger.error(f"Indexing failed: {e}")
        sys.exit(1)


if __name__ == "__main__":
    main()
