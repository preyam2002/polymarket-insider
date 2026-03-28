import yaml
import os
from typing import List, Dict, Optional, Any
from dataclasses import dataclass
from datetime import datetime
from collections import defaultdict
import logging

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)


@dataclass
class WalletFeatures:
    wallet_address: str
    wallet_age_hours: float
    first_trade_timestamp: int
    first_deposit_timestamp: Optional[int]
    
    trade_count: int
    unique_markets: int
    total_volume_usd: float
    avg_trade_size: float
    max_trade_size: float
    
    trades_per_market: float
    concentration_score: float
    
    trades_last_24h: int
    trades_last_3d: int
    trades_last_7d: int
    
    avg_time_before_resolution_hours: float
    
    related_market_count: int
    outcome_concentration: float
    has_market_timing_data: bool = False


@dataclass
class DetectionResult:
    wallet_address: str
    is_insider: bool
    probability: float
    
    wallet_age_score: float
    trade_size_score: float
    timing_score: float
    concentration_score: float
    
    wallet_age_hours: float
    trade_size_usd: float
    time_before_resolution_hours: float
    market_count: int
    
    flags: List[str]


class InsiderDetector:
    def __init__(self, config_path: str = "config/config.yaml"):
        with open(config_path, 'r') as f:
            self.config = yaml.safe_load(f)
        
        detection_config = self.config.get('INSIDER_DETECTION', {})
        
        self.min_trade_size_usd = detection_config.get('min_trade_size_usd', 1000)
        self.min_wallet_age_hours = detection_config.get('min_wallet_age_hours', 0)
        self.max_markets_per_wallet = detection_config.get('max_markets_per_wallet', 5)
        self.max_days_before_resolution = detection_config.get('max_days_before_resolution', 3)
        self.min_total_volume_usd = detection_config.get('min_total_volume_usd', 5000)
        
        self.weights = detection_config.get('weights', {
            'wallet_age': 0.15,
            'trade_size': 0.25,
            'trade_timing': 0.25,
            'market_concentration': 0.20,
            'related_markets': 0.15
        })
        
        default_thresholds = {
            'new_wallet_score': 0.7,
            'large_trade_score': 0.6,
            'late_trade_score': 0.6,
            'concentrated_score': 0.5,
            'insider_probability': 0.65,
        }
        cfg_thresholds = detection_config.get('thresholds') or {}
        # Merge so missing keys fall back safely
        self.thresholds = {**default_thresholds, **cfg_thresholds}
    
    def extract_features(self, wallet_trades: List[Dict], wallet_deposits: List[Dict], 
                        market_end_dates: Dict[str, int]) -> WalletFeatures:
        if not wallet_trades:
            return None
        
        trades_sorted = sorted(wallet_trades, key=lambda x: x.get('timestamp', 0))
        
        first_trade = trades_sorted[0]
        first_trade_ts = first_trade.get('timestamp', 0)
        
        first_deposit_ts = None
        if wallet_deposits:
            first_deposit = min(wallet_deposits, key=lambda x: x.get('timestamp', 0))
            first_deposit_ts = first_deposit.get('timestamp')
        
        wallet_age_hours = 0
        if first_deposit_ts and first_trade_ts:
            wallet_age_hours = (first_trade_ts - first_deposit_ts) / 3600
        elif first_trade_ts:
            wallet_age_hours = 0
        
        unique_markets = set(t.get('condition_id', '') for t in wallet_trades)
        
        total_volume = sum(t.get('amount_usd', 0) for t in wallet_trades)
        
        trade_sizes = [t.get('amount_usd', 0) for t in wallet_trades]
        
        now = datetime.utcnow().timestamp()
        
        trades_last_24h = sum(1 for t in wallet_trades if now - t.get('timestamp', 0) < 86400)
        trades_last_3d = sum(1 for t in wallet_trades if now - t.get('timestamp', 0) < 259200)
        trades_last_7d = sum(1 for t in wallet_trades if now - t.get('timestamp', 0) < 604800)
        
        time_before_resolutions = []
        for t in wallet_trades:
            condition_id = t.get('condition_id', '')
            if condition_id and condition_id in market_end_dates:
                end_date = market_end_dates[condition_id]
                trade_ts = t.get('timestamp', 0)
                if end_date > trade_ts:
                    hours = (end_date - trade_ts) / 3600
                    time_before_resolutions.append(hours)
        
        avg_time_before = sum(time_before_resolutions) / len(time_before_resolutions) if time_before_resolutions else 0
        has_market_data = len(time_before_resolutions) > 0
        
        market_trade_counts = defaultdict(int)
        for t in wallet_trades:
            market_trade_counts[t.get('condition_id', '')] += 1
        
        trades_per_market = len(wallet_trades) / len(unique_markets) if unique_markets else 0
        
        market_concentration = max(market_trade_counts.values()) / len(wallet_trades) if wallet_trades else 0
        
        outcome_counts = defaultdict(int)
        for t in wallet_trades:
            outcome_counts[t.get('outcome', '')] += 1
        outcome_concentration = max(outcome_counts.values()) / len(wallet_trades) if wallet_trades else 0
        
        return WalletFeatures(
            wallet_address=wallet_trades[0].get('wallet_address', ''),
            wallet_age_hours=wallet_age_hours,
            first_trade_timestamp=first_trade_ts,
            first_deposit_timestamp=first_deposit_ts,
            trade_count=len(wallet_trades),
            unique_markets=len(unique_markets),
            total_volume_usd=total_volume,
            avg_trade_size=sum(trade_sizes) / len(trade_sizes),
            max_trade_size=max(trade_sizes) if trade_sizes else 0,
            trades_per_market=trades_per_market,
            concentration_score=market_concentration,
            trades_last_24h=trades_last_24h,
            trades_last_3d=trades_last_3d,
            trades_last_7d=trades_last_7d,
            avg_time_before_resolution_hours=avg_time_before,
            related_market_count=len(unique_markets),
            outcome_concentration=outcome_concentration,
            has_market_timing_data=has_market_data
        )
    
    def calculate_wallet_age_score(self, features: WalletFeatures) -> float:
        if features.wallet_age_hours <= 1:
            return 1.0
        elif features.wallet_age_hours <= 24:
            return 0.8
        elif features.wallet_age_hours <= 168:
            return 0.5
        else:
            return 0.2
    
    def calculate_trade_size_score(self, features: WalletFeatures) -> float:
        max_size = features.max_trade_size
        avg_size = features.avg_trade_size
        total_volume = features.total_volume_usd
        
        size_score = 0.0
        
        if max_size >= 50000:
            size_score = 1.0
        elif max_size >= 10000:
            size_score = 0.8
        elif max_size >= 5000:
            size_score = 0.6
        elif max_size >= 1000:
            size_score = 0.3
        else:
            size_score = 0.1
        
        if total_volume >= 100000:
            size_score = min(1.0, size_score + 0.2)
        elif total_volume >= 50000:
            size_score = min(1.0, size_score + 0.1)
        
        return size_score
    
    def calculate_timing_score(self, features: WalletFeatures) -> float:
        avg_hours = features.avg_time_before_resolution_hours
        
        if not features.has_market_timing_data:
            return 0.5
        
        if avg_hours <= 24:
            return 1.0
        elif avg_hours <= 72:
            return 0.8
        elif avg_hours <= 168:
            return 0.5
        else:
            return 0.2
    
    def calculate_concentration_score(self, features: WalletFeatures) -> float:
        market_count = features.unique_markets
        concentration = features.concentration_score
        
        if market_count == 1:
            return 1.0
        elif market_count == 2:
            return 0.8
        elif market_count <= 5:
            return 0.5
        else:
            return 0.2
    
    def calculate_probability(self, features: WalletFeatures) -> float:
        wallet_age_score = self.calculate_wallet_age_score(features)
        trade_size_score = self.calculate_trade_size_score(features)
        timing_score = self.calculate_timing_score(features)
        concentration_score = self.calculate_concentration_score(features)

        # Normalize by sum of used weights so probability is comparable across configs
        w_age = float(self.weights.get('wallet_age', 0.0))
        w_size = float(self.weights.get('trade_size', 0.0))
        w_time = float(self.weights.get('trade_timing', 0.0))
        w_conc = float(self.weights.get('market_concentration', 0.0))
        denom = w_age + w_size + w_time + w_conc

        if denom <= 0:
            return 0.0

        probability = (
            w_age * wallet_age_score +
            w_size * trade_size_score +
            w_time * timing_score +
            w_conc * concentration_score
        ) / denom

        return min(1.0, max(0.0, probability))
    
    def detect(self, wallet_trades: List[Dict], wallet_deposits: List[Dict],
              market_end_dates: Dict[str, int] = None) -> Optional[DetectionResult]:
        
        if market_end_dates is None:
            market_end_dates = {}
        
        features = self.extract_features(wallet_trades, wallet_deposits, market_end_dates)
        
        if not features:
            return None
        
        if features.total_volume_usd < self.min_total_volume_usd:
            return None
        
        wallet_age_score = self.calculate_wallet_age_score(features)
        trade_size_score = self.calculate_trade_size_score(features)
        timing_score = self.calculate_timing_score(features)
        concentration_score = self.calculate_concentration_score(features)
        
        probability = self.calculate_probability(features)
        
        threshold = self.thresholds['insider_probability']
        is_insider = probability >= threshold
        
        flags = []
        
        if wallet_age_score >= self.thresholds['new_wallet_score']:
            flags.append("New wallet (< 24h old)")
        
        if trade_size_score >= self.thresholds['large_trade_score']:
            flags.append("Large trade size")
        
        if features.has_market_timing_data and timing_score >= self.thresholds['late_trade_score']:
            flags.append("Late trading (close to resolution)")
        
        if concentration_score >= self.thresholds['concentrated_score']:
            flags.append("Concentrated markets")
        
        if features.trade_count <= 3:
            flags.append("Few trades")
        
        if features.has_market_timing_data and features.avg_time_before_resolution_hours <= 24:
            flags.append("Very close to resolution")
        
        if features.total_volume_usd >= 50000:
            flags.append("High total volume")
        
        return DetectionResult(
            wallet_address=features.wallet_address,
            is_insider=is_insider,
            probability=probability,
            wallet_age_score=wallet_age_score,
            trade_size_score=trade_size_score,
            timing_score=timing_score,
            concentration_score=concentration_score,
            wallet_age_hours=features.wallet_age_hours,
            trade_size_usd=features.max_trade_size,
            time_before_resolution_hours=features.avg_time_before_resolution_hours,
            market_count=features.unique_markets,
            flags=flags
        )
    
    def scan_wallets(self, all_trades: List[Dict], all_deposits: List[Dict],
                    market_end_dates: Dict[str, int] = None) -> List[DetectionResult]:
        
        if market_end_dates is None:
            market_end_dates = {}
        
        wallet_trades = defaultdict(list)
        wallet_deposits = defaultdict(list)
        
        for trade in all_trades:
            wallet = trade.get('wallet_address', '')
            if wallet:
                wallet_trades[wallet].append(trade)
        
        for deposit in all_deposits:
            wallet = deposit.get('wallet_address', '')
            if wallet:
                wallet_deposits[wallet].append(deposit)
        
        results = []
        
        for wallet_addr, trades in wallet_trades.items():
            deposits = wallet_deposits.get(wallet_addr, [])
            
            result = self.detect(trades, deposits, market_end_dates)
            
            if result and result.is_insider:
                results.append(result)
        
        results.sort(key=lambda x: x.probability, reverse=True)
        
        return results


def optimize_weights(known_insiders: List[str], all_trades: List[Dict], 
                    all_deposits: List[Dict], market_end_dates: Dict[str, int] = None) -> Dict[str, float]:
    from itertools import product
    import numpy as np
    
    detector = InsiderDetector()
    
    best_weights = detector.weights.copy()
    best_f1 = 0
    
    weight_options = [0.1, 0.15, 0.2, 0.25, 0.3]
    
    for wa, ts, tt, mc in product(weight_options, repeat=4):
        total = wa + ts + tt + mc
        if total <= 0:
            continue
        
        detector.weights = {
            'wallet_age': wa / total,
            'trade_size': ts / total,
            'trade_timing': tt / total,
            'market_concentration': mc / total,
            'related_markets': 0
        }
        
        true_positives = 0
        false_positives = 0
        false_negatives = 0
        
        wallet_trades = defaultdict(list)
        for trade in all_trades:
            wallet_trades[trade.get('wallet_address', '')].append(trade)
        
        for wallet_addr, trades in wallet_trades.items():
            result = detector.detect(trades, [], market_end_dates)
            
            if result:
                if wallet_addr in known_insiders and result.is_insider:
                    true_positives += 1
                elif wallet_addr not in known_insiders and result.is_insider:
                    false_positives += 1
                elif wallet_addr in known_insiders and not result.is_insider:
                    false_negatives += 1
        
        precision = true_positives / (true_positives + false_positives) if (true_positives + false_positives) > 0 else 0
        recall = true_positives / (true_positives + false_negatives) if (true_positives + false_negatives) > 0 else 0
        f1 = 2 * precision * recall / (precision + recall) if (precision + recall) > 0 else 0
        
        if f1 > best_f1:
            best_f1 = f1
            best_weights = detector.weights.copy()
    
    return best_weights


if __name__ == "__main__":
    detector = InsiderDetector()
    
    sample_trades = [
        {'wallet_address': '0x1234', 'timestamp': 1705000000, 'amount_usd': 50000, 'condition_id': '0xabc', 'outcome': 'Yes'},
        {'wallet_address': '0x1234', 'timestamp': 1705000100, 'amount_usd': 30000, 'condition_id': '0xdef', 'outcome': 'Yes'},
    ]
    
    sample_deposits = [
        {'wallet_address': '0x1234', 'timestamp': 1704999900, 'amount_usdc': 100000}
    ]
    
    market_end_dates = {'0xabc': 1705200000, '0xdef': 1705200000}
    
    result = detector.detect(sample_trades, sample_deposits, market_end_dates)
    
    if result:
        print(f"Insider: {result.is_insider}")
        print(f"Probability: {result.probability:.2%}")
        print(f"Flags: {result.flags}")
