import pandas as pd
import numpy as np
import logging
from typing import List, Dict, Any, Tuple
from collections import defaultdict
from tqdm import tqdm
from datetime import datetime
import json
import itertools
from concurrent.futures import ProcessPoolExecutor

from src.storage.database import Database, Trade, Wallet, WalletDeposit
from src.detection.enhanced_detector import EnhancedDetector, EnhancedDetectionResult
from src.utils.known_insiders import KNOWN_INSIDER_WALLETS

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

class Backtester:
    def __init__(self, db_config: Dict[str, Any] = None):
        self.db = Database(config_dict=db_config)
        self.known_insiders = set(KNOWN_INSIDER_WALLETS)
        self.market_data = {}
        self.wallet_trades = defaultdict(list)
        self.wallet_deposits = defaultdict(list)
        self.resolved_outcomes = {}

    def load_historical_data(self, start_ts: int = 0, end_ts: int = int(datetime.utcnow().timestamp())):
        """
        Load historical trades, deposits, and market metadata from the database.
        """
        logger.info(f"Loading historical data from {datetime.fromtimestamp(start_ts)} to {datetime.fromtimestamp(end_ts)}...")
        session = self.db.get_session()
        try:
            # Query Trades
            trades = session.query(Trade).filter(
                Trade.timestamp >= start_ts,
                Trade.timestamp <= end_ts
            ).all()
            
            # Query Deposits
            deposits = session.query(WalletDeposit).filter(
                WalletDeposit.timestamp <= end_ts # Include all deposits up to end_ts for wallet age calc
            ).all()
            
            # Query Markets (for metadata)
            from src.storage.database import Market
            markets = session.query(Market).all()
            
            # Process into memory structures
            self.market_data = {
                m.condition_id: {
                    'end_date': m.end_date, 
                    'question': m.question,
                    'volume_usd': m.volume_usd,
                    'liquidity': m.volume_usd * 0.1 # Approximation if liquidity not stored directly
                } for m in markets
            }
            
            # Resolved outcomes (simulated or real if stored)
            # In a real scenario, fetch from subgraph or resolved events table
            self.resolved_outcomes = {
                m.condition_id: m.resolution for m in markets if m.resolution
            }
            
            # Group by wallet
            for t in tqdm(trades, desc="Processing trades"):
                w_addr = t.wallet.address
                self.wallet_trades[w_addr].append({
                    'wallet_address': w_addr,
                    'timestamp': t.timestamp,
                    'condition_id': t.condition_id,
                    'outcome': t.outcome,
                    'amount_usd': t.amount_usd,
                    'maker_fee': t.maker_fee,
                    'taker_fee': t.taker_fee
                })

            for d in tqdm(deposits, desc="Processing deposits"):
                w_addr = d.wallet.address
                self.wallet_deposits[w_addr].append({
                    'wallet_address': w_addr,
                    'timestamp': d.timestamp,
                    'amount_usdc': d.amount_usdc,
                    'is_first_deposit': d.is_first_deposit
                })
                
            logger.info(f"Loaded {len(trades)} trades for {len(self.wallet_trades)} wallets.")
            
        finally:
            session.close()

    def run_simulation(self, detector_config: Dict[str, Any] = None) -> Dict[str, Any]:
        """
        Run detection on all loaded wallets with a specific configuration.
        Returns metrics: Precision, Recall, F1-Score.
        """
        # Create a temporary config file for the detector instance
        import tempfile
        import yaml
        import os
        
        # Use default config if none provided, but override weights/thresholds
        base_config = {'INSIDER_DETECTION': detector_config or {}}
        
        with tempfile.NamedTemporaryFile(mode='w', suffix='.yaml', delete=False) as tmp:
            yaml.dump(base_config, tmp)
            tmp_path = tmp.name
            
        detector = EnhancedDetector(config_path=tmp_path)
        
        detected_insiders = set()
        results = []
        
        for wallet_addr, trades in self.wallet_trades.items():
            deposits = self.wallet_deposits.get(wallet_addr, [])
            
            res = detector.detect_enhanced(
                trades, 
                deposits, 
                self.market_data, 
                self.resolved_outcomes
            )
            
            if res and res.is_insider:
                detected_insiders.add(wallet_addr)
                results.append(res)
        
        os.remove(tmp_path)
        
        # Calculate Metrics
        true_positives = len(detected_insiders.intersection(self.known_insiders))
        false_positives = len(detected_insiders - self.known_insiders)
        false_negatives = len(self.known_insiders - detected_insiders)
        
        precision = true_positives / (true_positives + false_positives) if (true_positives + false_positives) > 0 else 0
        recall = true_positives / (true_positives + false_negatives) if (true_positives + false_negatives) > 0 else 0
        f1 = 2 * (precision * recall) / (precision + recall) if (precision + recall) > 0 else 0
        
        return {
            'precision': precision,
            'recall': recall,
            'f1': f1,
            'true_positives': true_positives,
            'false_positives': false_positives, # This might be high as we discover NEW insiders!
            'detected_count': len(detected_insiders),
            'config': detector_config
        }

    def optimize_weights(self, rounds: int = 20) -> Dict[str, Any]:
        """
        Random search (or Grid Search) to find optimal weights maximizing Recall @ Precision > 0.3
        (We care about catching insiders, and False Positives are acceptable leads).
        """
        logger.info(f"Starting optimization ({rounds} rounds)...")
        
        best_f1 = -1.0
        best_config = {}
        
        # Parameter Grid / Ranges
        ranges = {
            'wallet_age': (0.05, 0.4),
            'trade_size': (0.1, 0.4),
            'trade_timing': (0.1, 0.4),
            'market_concentration': (0.05, 0.3),
            'velocity': (0.05, 0.3),
            'position_size': (0.05, 0.2),
            'cross_market': (0.05, 0.2)
        }
        
        history = []
        
        for i in range(rounds):
            # Generate random weights
            weights = {}
            for k, (min_v, max_v) in ranges.items():
                weights[k] = np.random.uniform(min_v, max_v)
            
            # Normalize to sum to 1.0 (approx)
            total = sum(weights.values())
            weights = {k: v/total for k, v in weights.items()}
            
            # Config for this run
            run_config = {
                'min_trade_size_usd': 500, # Lower threshold for backtesting sensitivity
                'min_total_volume_usd': 2000,
                'weights': weights,
                'thresholds': {'insider_probability': 0.65}
            }
            
            metrics = self.run_simulation(run_config)
            
            # Score: Focus on Recall, but penalize extremely low precision
            score = metrics['f1']
            
            logger.info(f"Round {i+1}: F1={metrics['f1']:.4f}, Recall={metrics['recall']:.4f}, TP={metrics['true_positives']}")
            
            history.append(metrics)
            
            if score > best_f1:
                best_f1 = score
                best_config = run_config
        
        logger.info("Optimization Complete.")
        logger.info(f"Best F1: {best_f1:.4f}")
        logger.info(f"Best Weights: {json.dumps(best_config.get('weights'), indent=2)}")
        
        return best_config

if __name__ == "__main__":
    # Example Usage (Mock data if DB empty)
    backtester = Backtester()
    # In a real run, call: backtester.load_historical_data()
    # backtester.optimize_weights()
    pass
