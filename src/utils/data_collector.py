import requests
import json
import time
from typing import List, Dict, Optional, Any
from datetime import datetime
import logging
from concurrent.futures import ThreadPoolExecutor, as_completed
from dateutil import parser as dateparser

logger = logging.getLogger(__name__)

SUBGRAPH_ACTIVITY = "https://api.goldsky.com/api/public/project_cl6mb8i9h0003e201j6li0diw/subgraphs/activity-subgraph/0.0.4/gn"
SUBGRAPH_LEGACY = "https://api.thegraph.com/subgraphs/name/polymarket/matic-markets"

GAMMA_API = "https://gamma-api.polymarket.com"


class DataCollector:
    """Collects data from multiple sources for Polymarket analysis."""
    
    def __init__(self):
        self.session = requests.Session()
        self.session.headers.update({'User-Agent': 'Polymarket-Indexer/1.0'})

    def _gamma_get(self, path: str, params: Dict[str, Any], timeout: int = 30):
        url = f"{GAMMA_API}{path}"
        resp = self.session.get(url, params=params, timeout=timeout)
        resp.raise_for_status()
        return resp.json()

    def get_market_metadata_by_condition_ids(self, condition_ids: List[str], max_workers: int = 8) -> Dict[str, Dict[str, Any]]:
        """Fetch market metadata from Polymarket Gamma API keyed by conditionId."""
        condition_ids = [c for c in condition_ids if c]
        if not condition_ids:
            return {}

        def fetch_one(cid: str):
            # Gamma API supports filtering by conditionId
            data = self._gamma_get("/markets", {"conditionId": cid, "limit": 1})
            if not data:
                return cid, None
            m = data[0]
            end_date = m.get("endDate")
            end_ts = 0
            if end_date:
                try:
                    end_ts = int(dateparser.parse(end_date).timestamp())
                except Exception:
                    end_ts = 0
            outcomes = []
            try:
                outcomes = json.loads(m.get("outcomes", "[]"))
            except Exception:
                outcomes = []
            clob_token_ids = []
            try:
                clob_token_ids = json.loads(m.get("clobTokenIds", "[]"))
            except Exception:
                clob_token_ids = []
            return cid, {
                "question": m.get("question", ""),
                "end_ts": end_ts,
                "end_date": end_date,
                "volume": float(m.get("volumeNum", m.get("volume", 0)) or 0),
                "liquidity": float(m.get("liquidityNum", m.get("liquidity", 0)) or 0),
                "market_maker_address": m.get("marketMakerAddress", ""),
                "outcomes": outcomes,
                "clob_token_ids": clob_token_ids,
                "active": bool(m.get("active", False)),
                "closed": bool(m.get("closed", False)),
                "category": m.get("category", ""),
                "slug": m.get("slug", ""),
            }

        results: Dict[str, Dict[str, Any]] = {}
        # Threaded fetch with small worker count to avoid Gamma rate limits
        with ThreadPoolExecutor(max_workers=max_workers) as ex:
            futures = {ex.submit(fetch_one, cid): cid for cid in condition_ids}
            for fut in as_completed(futures):
                cid = futures[fut]
                try:
                    k, v = fut.result()
                    if v:
                        results[k] = v
                except Exception as e:
                    logger.debug(f"Gamma fetch failed for {cid[:12]}: {e}")

        return results
    
    def get_condition_end_dates(self, condition_ids: List[str]) -> Dict[str, int]:
        """Fetch end timestamps for condition IDs using Gamma API."""
        meta = self.get_market_metadata_by_condition_ids(condition_ids)
        return {cid: m.get("end_ts", 0) for cid, m in meta.items() if m.get("end_ts")}
    
    def get_markets_from_subgraph(self, limit: int = 100, offset: int = 0) -> List[Dict]:
        """Get markets from Polymarket subgraph."""
        query = """
        query($first: Int!, $skip: Int!) {
            fixedProductMarketMakers(
                first: $first,
                skip: $skip,
                orderBy: volume,
                orderDirection: desc,
                where: { volume_gt: "1000" }
            ) {
                id
                condition {
                    id
                    question {
                        id
                        title
                        description
                        endDateFixed
                        createdAt
                    }
                    resolved
                    questionId
                }
                volume
                liquidity
                outcomesPrices
                outcomeTokenAmounts
                creator
                createdAt
            }
        }
        """
        
        try:
            response = self.session.post(
                SUBGRAPH_LEGACY,
                json={
                    'query': query,
                    'variables': {'first': limit, 'skip': offset}
                },
                timeout=30
            )
            
            data = response.json()
            
            if 'errors' in data:
                logger.warning(f"GraphQL errors: {data['errors']}")
                return []
            
            markets = []
            for fpm in data.get('data', {}).get('fixedProductMarketMakers', []):
                cond = fpm.get('condition', {})
                q = cond.get('question', {})
                
                try:
                    prices = json.loads(fpm.get('outcomesPrices', '[]'))
                except:
                    prices = []
                
                try:
                    amounts = json.loads(fpm.get('outcomeTokenAmounts', '[]'))
                except:
                    amounts = []
                
                markets.append({
                    'condition_id': cond.get('id', ''),
                    'question_id': cond.get('questionId', ''),
                    'question': q.get('title', ''),
                    'description': q.get('description', ''),
                    'end_date': int(q.get('endDateFixed', 0)) if q.get('endDateFixed') else 0,
                    'created_at': int(q.get('createdAt', 0)) if q.get('createdAt') else 0,
                    'resolved': cond.get('resolved', False),
                    'volume': float(fpm.get('volume', 0)),
                    'liquidity': float(fpm.get('liquidity', 0)),
                    'prices': prices,
                    'outcome_amounts': amounts,
                    'creator': fpm.get('creator', ''),
                    'fpm_id': fpm.get('id', ''),
                })
            
            return markets
            
        except Exception as e:
            logger.error(f"Failed to fetch markets: {e}")
            return []
    
    def get_trades_from_subgraph(self, market_id: str, limit: int = 100) -> List[Dict]:
        """Get recent trades for a specific market."""
        query = """
        query($market: String!, $first: Int!) {
            trades(
                where: { market: $market },
                first: $first,
                orderBy: timestamp,
                orderDirection: desc
            ) {
                id
                hash
                timestamp
                trader
                market {
                    id
                }
                outcome
                amount
                price
                fees
            }
        }
        """
        
        try:
            response = self.session.post(
                SUBGRAPH_LEGACY,
                json={
                    'query': query,
                    'variables': {'market': market_id, 'first': limit}
                },
                timeout=30
            )
            
            data = response.json()
            
            trades = []
            for t in data.get('data', {}).get('trades', []):
                trades.append({
                    'tx_hash': t.get('hash', ''),
                    'timestamp': int(t.get('timestamp', 0)),
                    'trader': t.get('trader', ''),
                    'market_id': t.get('market', {}).get('id', ''),
                    'outcome': t.get('outcome', ''),
                    'amount': float(t.get('amount', 0)),
                    'price': float(t.get('price', 0)),
                    'fees': float(t.get('fees', 0)),
                })
            
            return trades
            
        except Exception as e:
            logger.error(f"Failed to fetch trades: {e}")
            return []
    
    def get_active_markets(self, limit: int = 50) -> List[Dict]:
        """Get active (unresolved) markets with high volume."""
        query = """
        query($now: Int!, $first: Int!) {
            fixedProductMarketMakers(
                where: { endDate_gt: $now, volume_gt: "5000" },
                first: $first,
                orderBy: volume,
                orderDirection: desc
            ) {
                id
                volume
                condition {
                    question {
                        title
                        endDateFixed
                    }
                }
            }
        }
        """
        
        try:
            now = int(datetime.utcnow().timestamp())
            response = self.session.post(
                SUBGRAPH_LEGACY,
                json={'query': query, 'variables': {'now': now, 'first': limit}},
                timeout=30
            )
            
            data = response.json()
            return data.get('data', {}).get('fixedProductMarketMakers', [])
        except Exception as e:
            logger.error(f"Failed to fetch active markets: {e}")
            return []
    
    def get_resolved_markets(self, days: int = 7, limit: int = 100) -> List[Dict]:
        """Get recently resolved markets."""
        query = """
        query($startTime: Int!, $first: Int!) {
            conditions(
                where: { resolvedAt_gt: $startTime },
                first: $first,
                orderBy: resolvedAt,
                orderDirection: desc
            ) {
                id
                resolved
                resolvedAt
                question {
                    title
                    endDateFixed
                }
                fixedProductMarketMakers(first: 1) {
                    volume
                    outcomePrices
                }
            }
        }
        """
        
        try:
            import time
            start_time = int(time.time()) - (days * 86400)
            
            response = self.session.post(
                SUBGRAPH_LEGACY,
                json={'query': query, 'variables': {'startTime': start_time, 'first': limit}},
                timeout=30
            )
            
            data = response.json()
            return data.get('data', {}).get('conditions', [])
        except Exception as e:
            logger.error(f"Failed to fetch resolved markets: {e}")
            return []
    
    def get_big_traders(self, limit: int = 50) -> List[Dict]:
        """Get biggest traders by volume."""
        query = """
        query($first: Int!) {
            traders(
                first: $first,
                orderBy: tradingVolume,
                orderDirection: desc
            ) {
                id
                tradingVolume
                firstTrade
                lastTrade
                marketsTraded
            }
        }
        """
        
        try:
            response = self.session.post(
                SUBGRAPH_LEGACY,
                json={'query': query, 'variables': {'first': limit}},
                timeout=30
            )
            
            data = response.json()
            return data.get('data', {}).get('traders', [])
        except Exception as e:
            logger.error(f"Failed to fetch big traders: {e}")
            return []


class MarketAnalyzer:
    """Analyzes markets to find potential insider trading patterns."""
    
    def __init__(self):
        self.collector = DataCollector()
    
    def find_concentration_risk(self, market_id: str) -> Dict:
        """Find if a market has concentration risk (few traders, large positions)."""
        trades = self.collector.get_trades_from_subgraph(market_id, 100)
        
        if not trades:
            return {'risk': 'unknown', 'details': {}}
        
        trader_volumes = {}
        for t in trades:
            trader = t['trader']
            amount = t['amount'] * t['price']
            trader_volumes[trader] = trader_volumes.get(trader, 0) + amount
        
        total_volume = sum(trader_volumes.values())
        num_traders = len(trader_volumes)
        
        if num_traders == 0:
            return {'risk': 'low', 'details': {'num_traders': 0}}
        
        avg_volume = total_volume / num_traders
        
        max_trader_volume = max(trader_volumes.values())
        concentration = max_trader_volume / total_volume if total_volume > 0 else 0
        
        return {
            'risk': 'high' if concentration > 0.5 else 'medium' if concentration > 0.3 else 'low',
            'num_traders': num_traders,
            'total_volume': total_volume,
            'avg_volume': avg_volume,
            'concentration': concentration,
            'top_traders': sorted(trader_volumes.items(), key=lambda x: -x[1])[:5]
        }
    
    def find_late_traders(self, market_id: str, hours_before_end: int = 24) -> List[Dict]:
        """Find traders who traded very close to market resolution."""
        markets = self.collector.get_markets_from_subgraph(limit=1000)
        
        market = None
        for m in markets:
            if m.get('fpm_id') == market_id or m.get('condition_id') == market_id:
                market = m
                break
        
        if not market:
            return []
        
        end_ts = market.get('end_date', 0)
        if not end_ts:
            return []
        
        cutoff_ts = end_ts - (hours_before_end * 3600)
        
        trades = self.collector.get_trades_from_subgraph(market_id, 500)
        
        late_traders = []
        for t in trades:
            if t['timestamp'] >= cutoff_ts:
                late_traders.append({
                    'trader': t['trader'],
                    'amount': t['amount'],
                    'price': t['price'],
                    'timestamp': t['timestamp'],
                    'hours_before_end': (end_ts - t['timestamp']) / 3600
                })
        
        return late_traders
    
    def get_market_anomaly_score(self, market_id: str) -> float:
        """Calculate anomaly score for a market (0-1, higher = more suspicious)."""
        risk = self.find_concentration_risk(market_id)
        
        if risk['risk'] == 'high':
            return 0.8
        elif risk['risk'] == 'medium':
            return 0.5
        else:
            return 0.2


def main():
    collector = DataCollector()
    
    print("=== Fetching Active Markets ===")
    markets = collector.get_active_markets(20)
    print(f"Found {len(markets)} active markets")
    
    if markets:
        print("\nTop markets:")
        for m in markets[:5]:
            print(f"  - {m.get('condition', {}).get('question', {}).get('title', '')[:50]}...")
            print(f"    Volume: ${float(m.get('volume', 0)):,.0f}")
    
    print("\n=== Fetching Big Traders ===")
    traders = collector.get_big_traders(10)
    print(f"Found {len(traders)} big traders")
    
    for t in traders[:5]:
        print(f"  - {t.get('id', '')[:20]}... Volume: ${float(t.get('tradingVolume', 0)):,.0f}")
    
    print("\n=== Market Analysis ===")
    analyzer = MarketAnalyzer()
    
    if markets:
        sample_market = markets[0].get('id', '')
        risk = analyzer.find_concentration_risk(sample_market)
        print(f"Market {sample_market[:20]}... Risk: {risk['risk']}")


if __name__ == "__main__":
    main()
