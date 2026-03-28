#!/usr/bin/env python3
import os
import sys
import logging
import argparse
from datetime import datetime
from typing import Optional
import json

import yaml

logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s'
)
logger = logging.getLogger(__name__)


class Config:
    def __init__(self, config_path: str = "config/config.yaml"):
        self.config_path = config_path
        self._config = {}
        self._load()
    
    def _load(self):
        if os.path.exists(self.config_path):
            with open(self.config_path, 'r') as f:
                self._config = yaml.safe_load(f) or {}
        else:
            logger.warning(f"Config file not found: {self.config_path}")
    
    def get(self, key: str, default=None):
        keys = key.split('.')
        val = self._config
        for k in keys:
            if isinstance(val, dict):
                val = val.get(k)
            else:
                return default
            if val is None:
                return default
        return val
    
    def __getitem__(self, key):
        return self._config[key]
    
    def __contains__(self, key):
        return key in self._config


def run_indexer(args, config: Config):
    from src.indexer.blockchain_indexer import PolymarketIndexer
    from src.storage.database import Database
    
    logger.info("Starting indexer...")
    
    indexer = PolymarketIndexer(args.config)
    db = Database(args.config)
    
    db.create_tables()
    
    current_block = indexer.w3.eth.block_number
    
    if args.from_block and args.to_block:
        from_block = args.from_block
        to_block = args.to_block
    else:
        from_block = config.get('INDEXER_START_BLOCK', 55000000)
        to_block = current_block
    
    logger.info(f"Indexing blocks {from_block} to {to_block}")
    
    trades, deposits = indexer.index_blocks(from_block, to_block, index_first_deposits=bool(getattr(args, 'with_deposits', False)))
    
    logger.info("Enriching trades with condition_id from subgraph...")
    trades = indexer.enrich_trades_with_condition(trades)
    
    logger.info(f"Indexed {len(trades)} trades and {len(deposits)} deposits")
    
    if not args.no_save:
        for trade in trades:
            trade_data = {
                'tx_hash': trade.tx_hash,
                'log_index': getattr(trade, 'log_index', 0),
                'transaction_index': getattr(trade, 'transaction_index', 0),
                'block_number': trade.block_number,
                'timestamp': trade.timestamp,
                'wallet_address': trade.wallet_address,
                'condition_id': trade.condition_id,
                'outcome': trade.outcome,
                'amount_usd': trade.amount_usd,
                'maker_fee': trade.maker_fee,
                'taker_fee': trade.taker_fee
            }
            try:
                db.add_trade(trade_data)
            except Exception as e:
                logger.debug(f"Failed to add trade {trade.tx_hash[:20]}: {e}")
        
        for deposit in deposits:
            deposit_data = {
                'tx_hash': deposit.tx_hash,
                'log_index': getattr(deposit, 'log_index', 0),
                'transaction_index': getattr(deposit, 'transaction_index', 0),
                'block_number': deposit.block_number,
                'timestamp': deposit.timestamp,
                'wallet_address': deposit.wallet_address,
                'amount_usdc': deposit.amount_usdc
            }
            try:
                db.add_deposit(deposit_data)
            except Exception as e:
                logger.debug(f"Failed to add deposit {deposit.tx_hash[:20]}: {e}")
        
        logger.info("Data saved to database")
    
    print(f"\n=== Summary ===")
    print(f"Blocks: {from_block} -> {to_block}")
    print(f"Trades: {len(trades)}")
    print(f"Deposits: {len(deposits)}")


def run_detection(args, config: Config):
    from src.storage.database import Database
    from src.detection.detector import InsiderDetector
    from src.utils.data_collector import DataCollector
    from collections import defaultdict
    
    logger.info("Running detection...")
    
    db = Database(args.config)
    detector = InsiderDetector(args.config)
    
    session = db.get_session()
    
    try:
        from src.storage.database import Trade, WalletDeposit, Wallet
        
        all_trades = session.query(Trade).all()
        all_deposits = session.query(WalletDeposit).all()
        
        logger.info(f"Loaded {len(all_trades)} trades and {len(all_deposits)} deposits")
        
        wallet_trades = defaultdict(list)
        wallet_deposits = defaultdict(list)
        
        condition_ids = set()
        for t in all_trades:
            wallet_trades[t.wallet.address].append({
                'wallet_address': t.wallet.address,
                'timestamp': t.timestamp,
                'condition_id': t.condition_id or '',
                'outcome': t.outcome or '',
                'amount_usd': t.amount_usd
            })
            if t.condition_id:
                condition_ids.add(t.condition_id)
        
        for d in all_deposits:
            wallet_deposits[d.wallet.address].append({
                'wallet_address': d.wallet.address,
                'timestamp': d.timestamp,
                'amount_usdc': d.amount_usdc
            })
    
    finally:
        session.close()
    
    market_end_dates = {}
    if condition_ids:
        logger.info(f"Fetching end dates for {len(condition_ids)} conditions from subgraph...")
        collector = DataCollector()
        market_end_dates = collector.get_condition_end_dates(list(condition_ids))
    
    results = detector.scan_wallets(
        [t for trades in wallet_trades.values() for t in trades],
        [d for deposits in wallet_deposits.values() for d in deposits],
        market_end_dates
    )
    
    logger.info(f"Found {len(results)} potential insiders")
    
    output_results = []
    
    for result in results[:args.limit]:
        print(f"\n{'='*60}")
        print(f"Wallet: {result.wallet_address}")
        print(f"Insider: {result.is_insider}")
        print(f"Probability: {result.probability:.2%}")
        print(f"Wallet Age: {result.wallet_age_hours:.1f} hours")
        print(f"Trade Size: ${result.trade_size_usd:,.2f}")
        print(f"Time to Resolution: {result.time_before_resolution_hours:.1f} hours")
        print(f"Markets: {result.market_count}")
        print(f"Flags: {', '.join(result.flags)}")
        
        output_results.append({
            'wallet': result.wallet_address,
            'is_insider': result.is_insider,
            'probability': result.probability,
            'wallet_age_hours': result.wallet_age_hours,
            'trade_size_usd': result.trade_size_usd,
            'time_before_resolution': result.time_before_resolution_hours,
            'market_count': result.market_count,
            'flags': result.flags
        })
        
        if args.save:
            db.add_insider_detection({
                'wallet_address': result.wallet_address,
                'probability': result.probability,
                'is_insider': result.is_insider,
                'wallet_age_hours': result.wallet_age_hours,
                'trade_size_usd': result.trade_size_usd,
                'time_before_resolution_hours': result.time_before_resolution_hours,
                'market_count': result.market_count,
                'concentration_score': result.concentration_score,
                'flags': ','.join(result.flags)
            })
    
    if args.output:
        with open(args.output, 'w') as f:
            json.dump(output_results, f, indent=2)
        logger.info(f"Results saved to {args.output}")


def run_fast_detection(args, config: Config):
    import subprocess
    from src.storage.database import Database
    from src.storage.database import Trade, Wallet, WalletDeposit
    from collections import defaultdict
    
    logger.info("Running C++ fast detection...")
    
    db = Database(args.config)
    
    session = db.get_session()
    
    try:
        all_trades = session.query(Trade).all()
        wallets_with_deposits = session.query(Wallet).filter(
            Wallet.first_deposit_timestamp.isnot(None)
        ).all()
        first_deposit_by_wallet = {w.address: w.first_deposit_timestamp for w in wallets_with_deposits}
        
        wallet_data = defaultdict(lambda: {
            'first_trade_ts': None,
            'first_deposit_ts': None,
            'trades': 0,
            'markets': set(),
            'volume': 0,
            'max_trade': 0,
            'time_before': []
        })
        
        for t in all_trades:
            addr = t.wallet.address
            w = wallet_data[addr]
            
            if w['first_trade_ts'] is None or t.timestamp < w['first_trade_ts']:
                w['first_trade_ts'] = t.timestamp
            w['trades'] += 1
            w['markets'].add(t.condition_id or '')
            w['volume'] += t.amount_usd
            w['max_trade'] = max(w['max_trade'], t.amount_usd)
            w['first_deposit_ts'] = first_deposit_by_wallet.get(addr)
        
    finally:
        session.close()
    
    from datetime import datetime
    now = int(datetime.utcnow().timestamp())
    
    input_data = ""
    for addr, data in wallet_data.items():
        first_deposit = data['first_deposit_ts']
        first_trade = data['first_trade_ts']
        wallet_age_hours = 0
        if first_deposit and first_trade:
            wallet_age_hours = max(0, (first_trade - first_deposit) / 3600)
        elif first_trade:
            wallet_age_hours = 0
        
        input_data += f"wallet={addr},"
        input_data += f"age={wallet_age_hours},"
        input_data += f"trades={data['trades']},"
        input_data += f"markets={len(data['markets'])},"
        input_data += f"volume={data['volume']},"
        input_data += f"max_trade={data['max_trade']},"
        input_data += f"time_before=48\n"
    
    try:
        result = subprocess.run(
            ['detector', '--batch'],
            input=input_data,
            capture_output=True,
            text=True,
            timeout=30
        )
        
        if result.returncode == 0:
            print(result.stdout)
        else:
            logger.error(f"C++ detector failed: {result.stderr}")
            
    except FileNotFoundError:
        logger.warning("C++ detector not found. Run: cmake -B build && cmake --build build")
    except Exception as e:
        logger.error(f"Failed to run C++ detector: {e}")


def check_wallet(args, config: Config):
    from src.storage.database import Database
    from src.detection.detector import InsiderDetector
    
    db = Database(args.config)
    detector = InsiderDetector(args.config)
    
    stats = db.get_wallet_stats(args.wallet)
    
    if not stats:
        print(f"No data found for wallet {args.wallet}")
        return
    
    print(f"\n=== Wallet Analysis ===")
    print(f"Address: {stats['address']}")
    print(f"First Deposit: {datetime.fromtimestamp(stats['first_deposit_timestamp']) if stats.get('first_deposit_timestamp') else 'Unknown'}")
    print(f"Total Deposits: ${stats['total_deposits']:,.2f}")
    print(f"Total Volume: ${stats['total_volume']:,.2f}")
    print(f"Trade Count: {stats['trade_count']}")
    
    trades = db.get_wallet_trades(args.wallet)
    
    if trades:
        trades_dict = [{
            'wallet_address': args.wallet,
            'timestamp': t.timestamp,
            'condition_id': t.condition_id,
            'outcome': t.outcome,
            'amount_usd': t.amount_usd
        } for t in trades]
        
        result = detector.detect(trades_dict, [], {})
        
        if result:
            print(f"\n=== Detection Result ===")
            print(f"Insider: {result.is_insider}")
            print(f"Probability: {result.probability:.2%}")
            print(f"Wallet Age Score: {result.wallet_age_score:.2%}")
            print(f"Trade Size Score: {result.trade_size_score:.2%}")
            print(f"Timing Score: {result.timing_score:.2%}")
            print(f"Concentration Score: {result.concentration_score:.2%}")
            print(f"Flags: {', '.join(result.flags)}")


def init_db(args, config: Config):
    from src.storage.database import Database
    
    db = Database(args.config)
    db.create_tables()
    print("Database initialized")


def main():
    parser = argparse.ArgumentParser(
        description='Polymarket Insider Detection System',
        formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument('--config', default='config/config.yaml', help='Config file path')
    subparsers = parser.add_subparsers(dest='command', help='Commands')
    
    index_parser = subparsers.add_parser('index', help='Index blockchain events')
    index_parser.add_argument('--from-block', type=int, help='Start block')
    index_parser.add_argument('--to-block', type=int, help='End block')
    index_parser.add_argument('--no-save', action='store_true', help='Do not save to DB')
    index_parser.add_argument('--with-deposits', action='store_true', help='Index first USDC deposit per wallet')
    
    detect_parser = subparsers.add_parser('detect', help='Run insider detection')
    detect_parser.add_argument('--limit', type=int, default=20)
    detect_parser.add_argument('--save', action='store_true', help='Save to DB')
    detect_parser.add_argument('--output', type=str, help='Output JSON file')
    
    # New Commands
    watch_parser = subparsers.add_parser('watch', help='Real-time monitoring')
    
    optimize_parser = subparsers.add_parser('optimize', help='Optimize detection weights')
    optimize_parser.add_argument('--rounds', type=int, default=20)
    
    graph_parser = subparsers.add_parser('graph', help='Build and analyze wallet graph')
    graph_parser.add_argument('--export', type=str, default='wallet_graph.json')
    
    fast_parser = subparsers.add_parser('fast', help='Run C++ fast detection')
    
    wallet_parser = subparsers.add_parser('wallet', help='Check wallet')
    wallet_parser.add_argument('wallet', help='Wallet address')
    
    init_parser = subparsers.add_parser('init', help='Initialize database')
    
    args = parser.parse_args()
    
    config = Config(args.config)
    
    if args.command == 'index':
        run_indexer(args, config)
    elif args.command == 'watch':
        from src.indexer.watcher import RealtimeWatcher
        import asyncio
        watcher = RealtimeWatcher(args.config)
        try:
            asyncio.run(watcher.start())
        except KeyboardInterrupt:
            watcher.stop()
    elif args.command == 'optimize':
        from src.analysis.backtester import Backtester
        backtester = Backtester(config._config)
        backtester.load_historical_data()
        backtester.optimize_weights(args.rounds)
    elif args.command == 'graph':
        from src.analysis.graph_analyzer import GraphAnalyzer
        analyzer = GraphAnalyzer(config._config)
        analyzer.build_co_trading_graph()
        analyzer.export_graph_json(args.export)
    elif args.command == 'detect':
        run_detection(args, config)
    elif args.command == 'fast':
        run_fast_detection(args, config)
    elif args.command == 'wallet':
        check_wallet(args, config)
    elif args.command == 'init':
        init_db(args, config)
    else:
        parser.print_help()


if __name__ == "__main__":
    main()
