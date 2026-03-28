import os
import sys
import unittest
import logging
from datetime import datetime, timedelta
import yaml
import shutil

# Ensure we can import from src
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from src.storage.database import Database, Base
from src.analysis.backtester import Backtester
from src.analysis.graph_analyzer import GraphAnalyzer
from src.indexer.watcher import RealtimeWatcher
from src.detection.enhanced_detector import EnhancedDetector

logging.basicConfig(level=logging.ERROR)

class TestFullSystem(unittest.TestCase):
    def setUp(self):
        # Use file-based SQLite so multiple connections share data
        self.db_path = "test_integration.db"
        self.db_url = f"sqlite:///{self.db_path}"
        self.config = {
            'DATABASE_URL': self.db_url,
            'INSIDER_DETECTION': {
                'min_trade_size_usd': 10,
                'min_total_volume_usd': 50
            }
        }
        
        # Initialize DB with schema
        self.db = Database(config_dict=self.config)
        self.db.create_tables()
        
        # Populate with synthetic data
        self._populate_data()

    def tearDown(self):
        if os.path.exists(self.db_path):
            os.remove(self.db_path)

    def _populate_data(self):
        # Create a market
        self.market_id = "0xMARKET_ABC"
        
        # Create wallets
        self.insider_wallet = "0xINSIDER"
        self.normal_wallet = "0xNORMAL"
        self.sybil_1 = "0xSYBIL1"
        self.sybil_2 = "0xSYBIL2"
        
        # Add deposits
        now = int(datetime.utcnow().timestamp())
        
        # Insider: Deposit then trade immediately
        self.db.add_deposit({
            'tx_hash': '0xdep1', 'block_number': 100, 'timestamp': now - 3600,
            'wallet_address': self.insider_wallet, 'amount_usdc': 10000
        })
        
        # Normal: Old deposit
        self.db.add_deposit({
            'tx_hash': '0xdep2', 'block_number': 50, 'timestamp': now - 86400*30,
            'wallet_address': self.normal_wallet, 'amount_usdc': 5000
        })
        
        # Sybils: Co-ordinated trading
        self.db.add_deposit({'tx_hash': '0xdep3', 'block_number': 100, 'timestamp': now - 7200, 'wallet_address': self.sybil_1, 'amount_usdc': 1000})
        self.db.add_deposit({'tx_hash': '0xdep4', 'block_number': 100, 'timestamp': now - 7200, 'wallet_address': self.sybil_2, 'amount_usdc': 1000})
        
        # Add trades
        # Insider buys big close to resolution (simulated)
        self.db.add_trade({
            'tx_hash': '0xtx1', 'block_number': 105, 'timestamp': now - 3500,
            'wallet_address': self.insider_wallet, 'condition_id': self.market_id,
            'outcome': 'Yes', 'amount_usd': 5000, 'maker_fee': 0, 'taker_fee': 0
        })
        
        # Normal trades small
        self.db.add_trade({
            'tx_hash': '0xtx2', 'block_number': 110, 'timestamp': now - 3000,
            'wallet_address': self.normal_wallet, 'condition_id': self.market_id,
            'outcome': 'No', 'amount_usd': 100, 'maker_fee': 0, 'taker_fee': 0
        })
        
        # Sybils trade together
        self.db.add_trade({
            'tx_hash': '0xtx3', 'block_number': 120, 'timestamp': now - 1000,
            'wallet_address': self.sybil_1, 'condition_id': self.market_id,
            'outcome': 'Yes', 'amount_usd': 500, 'maker_fee': 0, 'taker_fee': 0
        })
        self.db.add_trade({
            'tx_hash': '0xtx4', 'block_number': 120, 'timestamp': now - 990, # 10 seconds later
            'wallet_address': self.sybil_2, 'condition_id': self.market_id,
            'outcome': 'Yes', 'amount_usd': 500, 'maker_fee': 0, 'taker_fee': 0
        })

    def test_detector_integration(self):
        print("\nTesting Detector Integration...")
        detector = EnhancedDetector() # Uses default config, but we pass data manually
        
        # We need to extract data from DB manually or use a helper
        # Let's use the DB helper to get trades
        trades = self.db.get_wallet_trades(self.insider_wallet)
        stats = self.db.get_wallet_stats(self.insider_wallet)
        
        t_dicts = [{
            'wallet_address': self.insider_wallet,
            'timestamp': t.timestamp,
            'condition_id': t.condition_id,
            'outcome': t.outcome,
            'amount_usd': t.amount_usd
        } for t in trades]
        
        d_dicts = [{
            'wallet_address': self.insider_wallet,
            'timestamp': stats['first_deposit_timestamp'],
            'amount_usdc': stats['total_deposits']
        }]
        
        # Mock market data
        market_data = {
            self.market_id: {'end_date': int(datetime.utcnow().timestamp()) + 3600, 'volume': 10000, 'liquidity': 5000}
        }
        
        result = detector.detect_enhanced(t_dicts, d_dicts, market_data, {})
        
        self.assertIsNotNone(result)
        self.assertTrue(result.wallet_age_hours < 1.0)
        print(f"Insider Probability: {result.probability:.2%}")
        
    def test_backtester(self):
        print("\nTesting Backtester...")
        backtester = Backtester(db_config=self.config)
        backtester.load_historical_data()
        
        # Inject known insider for metrics calculation
        backtester.known_insiders.add(self.insider_wallet)
        
        # Run one simulation
        metrics = backtester.run_simulation()
        print(f"Simulation Metrics: {metrics}")
        
        self.assertGreaterEqual(metrics['true_positives'], 1)
        
        # Run optimization (short)
        best = backtester.optimize_weights(rounds=2)
        self.assertIsNotNone(best)

    def test_graph_analyzer(self):
        print("\nTesting Graph Analyzer...")
        analyzer = GraphAnalyzer(db_config=self.config)
        
        # Build co-trading graph
        # Sybils traded within 10 seconds, default window is 3600s
        analyzer.build_co_trading_graph()
        
        self.assertTrue(analyzer.graph.has_edge(self.sybil_1, self.sybil_2))
        
        clusters = analyzer.detect_sybil_clusters(min_co_trades=1)
        print(f"Clusters found: {clusters}")
        
        found_sybils = False
        for c in clusters:
            if self.sybil_1 in c and self.sybil_2 in c:
                found_sybils = True
                break
        self.assertTrue(found_sybils)

if __name__ == '__main__':
    unittest.main()
