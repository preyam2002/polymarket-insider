import yaml
import os
from typing import List, Dict, Optional, Tuple
from dataclasses import dataclass
from datetime import datetime
from collections import defaultdict
import logging

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)


@dataclass
class EnhancedFeatures:
    wallet_address: str
    
    # Basic features
    wallet_age_hours: float
    first_trade_timestamp: int
    first_deposit_timestamp: Optional[int]
    
    # Volume features
    trade_count: int
    unique_markets: int
    total_volume_usd: float
    avg_trade_size: float
    max_trade_size: float
    
    # Timing features
    trades_last_24h: int
    trades_last_3d: int
    avg_time_before_resolution_hours: float
    
    # Concentration features
    concentration_score: float
    market_concentration: float
    
    # NEW: Velocity features
    trades_per_hour: float
    avg_time_between_trades_hours: float
    
    # NEW: Position features
    avg_position_size_vs_liquidity: float
    position_to_volume_ratio: float
    
    # NEW: Outcome features
    outcome_correctness: float
    winning_trades: int
    total_trades: int
    
    # NEW: Cross-market features
    related_market_count: int
    same_outcome_count: int


@dataclass
class EnhancedDetectionResult:
    wallet_address: str
    is_insider: bool
    probability: float
    
    # Score components
    wallet_age_score: float
    trade_size_score: float
    timing_score: float
    concentration_score: float
    velocity_score: float
    position_score: float
    
    # Additional metrics
    wallet_age_hours: float
    trade_size_usd: float
    time_before_resolution_hours: float
    market_count: int
    
    flags: List[str]


class EnhancedDetector:
    """Enhanced detector with more sophisticated scoring."""
    
    def __init__(self, config_path: str = "config/config.yaml"):
        with open(config_path, 'r') as f:
            self.config = yaml.safe_load(f)
        
        detection_config = self.config.get('INSIDER_DETECTION', {})
        
        self.min_trade_size_usd = detection_config.get('min_trade_size_usd', 1000)
        self.min_total_volume_usd = detection_config.get('min_total_volume_usd', 5000)
        
        self.weights = detection_config.get('weights', {
            'wallet_age': 0.12,
            'trade_size': 0.20,
            'trade_timing': 0.18,
            'market_concentration': 0.15,
            'velocity': 0.15,
            'position_size': 0.10,
            'cross_market': 0.10
        })
        
        self.thresholds = detection_config.get('thresholds', {
            'insider_probability': 0.60
        })
    
    def extract_enhanced_features(
        self,
        wallet_trades: List[Dict],
        wallet_deposits: List[Dict],
        market_data: Dict[str, Dict],
        resolved_outcomes: Dict[str, str]
    ) -> Optional[EnhancedFeatures]:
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
        
        time_before_resolutions = []
        for t in wallet_trades:
            condition_id = t.get('condition_id', '')
            market_info = market_data.get(condition_id, {})
            end_date = market_info.get('end_date', 0)
            
            if end_date > 0:
                trade_ts = t.get('timestamp', 0)
                if end_date > trade_ts:
                    hours = (end_date - trade_ts) / 3600
                    time_before_resolutions.append(hours)
        
        avg_time_before = sum(time_before_resolutions) / len(time_before_resolutions) if time_before_resolutions else 0
        
        market_trade_counts = defaultdict(int)
        for t in wallet_trades:
            market_trade_counts[t.get('condition_id', '')] += 1
        
        max_trades_in_market = max(market_trade_counts.values()) if market_trade_counts else 0
        concentration = max_trades_in_market / len(wallet_trades) if wallet_trades else 0
        
        # Velocity features
        if len(trades_sorted) > 1:
            time_span = trades_sorted[-1].get('timestamp', 0) - trades_sorted[0].get('timestamp', 0)
            hours_span = max(time_span / 3600, 1)
            trades_per_hour = len(wallet_trades) / hours_span
            
            timestamps = [t.get('timestamp', 0) for t in trades_sorted]
            time_diffs = [timestamps[i+1] - timestamps[i] for i in range(len(timestamps)-1)]
            avg_time_between = sum(time_diffs) / len(time_diffs) / 3600 if time_diffs else 0
        else:
            trades_per_hour = 0
            avg_time_between = 0
        
        # Position vs liquidity
        position_to_liquidity_ratios = []
        for t in wallet_trades:
            condition_id = t.get('condition_id', '')
            market_info = market_data.get(condition_id, {})
            liquidity = market_info.get('liquidity', 0)
            
            if liquidity > 0:
                ratio = t.get('amount_usd', 0) / liquidity
                position_to_liquidity_ratios.append(ratio)
        
        avg_position_vs_liquidity = sum(position_to_liquidity_ratios) / len(position_to_liquidity_ratios) if position_to_liquidity_ratios else 0
        
        # Outcome correctness (for resolved markets)
        winning_trades = 0
        total_resolved = 0
        
        for t in wallet_trades:
            condition_id = t.get('condition_id', '')
            outcome = t.get('outcome', '')
            resolved = resolved_outcomes.get(condition_id, '')
            
            if resolved:
                total_resolved += 1
                if outcome.lower() == resolved.lower():
                    winning_trades += 1
        
        outcome_correctness = winning_trades / total_resolved if total_resolved > 0 else 0.5
        
        # Cross-market features
        related_markets = self._find_related_markets(unique_markets, market_data)
        
        outcome_counts = defaultdict(int)
        for t in wallet_trades:
            outcome_counts[t.get('outcome', '')] += 1
        same_outcome = max(outcome_counts.values()) if outcome_counts else 0
        
        return EnhancedFeatures(
            wallet_address=wallet_trades[0].get('wallet_address', ''),
            wallet_age_hours=wallet_age_hours,
            first_trade_timestamp=first_trade_ts,
            first_deposit_timestamp=first_deposit_ts,
            trade_count=len(wallet_trades),
            unique_markets=len(unique_markets),
            total_volume_usd=total_volume,
            avg_trade_size=sum(trade_sizes) / len(trade_sizes),
            max_trade_size=max(trade_sizes) if trade_sizes else 0,
            trades_last_24h=trades_last_24h,
            trades_last_3d=trades_last_3d,
            avg_time_before_resolution_hours=avg_time_before,
            concentration_score=concentration,
            market_concentration=len(unique_markets) / max(len(wallet_trades), 1),
            trades_per_hour=trades_per_hour,
            avg_time_between_trades_hours=avg_time_between,
            avg_position_size_vs_liquidity=avg_position_vs_liquidity,
            position_to_volume_ratio=total_volume / sum(market_data.get(m, {}).get('volume', 1) for m in unique_markets),
            outcome_correctness=outcome_correctness,
            winning_trades=winning_trades,
            total_trades=total_resolved,
            related_market_count=related_markets,
            same_outcome_count=same_outcome
        )
    
    def _find_related_markets(self, market_ids: set, market_data: Dict) -> int:
        """Find markets that might be related (same category, similar topics)."""
        related = 0
        
        for mid in market_ids:
            market = market_data.get(mid, {})
            question = market.get('question', '').lower()
            
            keywords = ['trump', 'biden', 'election', 'will', 'outcome', 'yes', 'no']
            for other_mid, other_market in market_data.items():
                if other_mid == mid:
                    continue
                
                other_question = other_market.get('question', '').lower()
                
                for kw in keywords:
                    if kw in question and kw in other_question:
                        related += 1
                        break
        
        return related // 2
    
    def calculate_velocity_score(self, features: EnhancedFeatures) -> float:
        """Score based on trading velocity."""
        if features.trades_per_hour > 10:
            return 1.0
        elif features.trades_per_hour > 5:
            return 0.8
        elif features.trades_per_hour > 1:
            return 0.5
        elif features.trades_per_hour > 0.1:
            return 0.3
        else:
            return 0.1
    
    def calculate_position_score(self, features: EnhancedFeatures) -> float:
        """Score based on position size relative to liquidity."""
        if features.avg_position_size_vs_liquidity > 0.5:
            return 1.0
        elif features.avg_position_size_vs_liquidity > 0.2:
            return 0.8
        elif features.avg_position_size_vs_liquidity > 0.1:
            return 0.5
        elif features.avg_position_size_vs_liquidity > 0.05:
            return 0.3
        else:
            return 0.1
    
    def calculate_cross_market_score(self, features: EnhancedFeatures) -> float:
        """Score based on cross-market trading patterns."""
        if features.same_outcome_count >= features.trade_count * 0.8:
            return 1.0
        elif features.same_outcome_count >= features.trade_count * 0.6:
            return 0.7
        elif features.related_market_count > 3:
            return 0.6
        elif features.related_market_count > 0:
            return 0.4
        else:
            return 0.2
    
    def detect_enhanced(
        self,
        wallet_trades: List[Dict],
        wallet_deposits: List[Dict],
        market_data: Dict[str, Dict],
        resolved_outcomes: Dict[str, str]
    ) -> Optional[EnhancedDetectionResult]:
        
        features = self.extract_enhanced_features(
            wallet_trades, wallet_deposits, market_data, resolved_outcomes
        )
        
        if not features:
            return None
        
        if features.total_volume_usd < self.min_total_volume_usd:
            return None
        
        # Calculate scores
        wallet_age_score = self._calculate_wallet_age_score(features.wallet_age_hours)
        trade_size_score = self._calculate_trade_size_score(
            features.max_trade_size, features.total_volume_usd
        )
        timing_score = self._calculate_timing_score(features.avg_time_before_resolution_hours)
        concentration_score = self._calculate_concentration_score(
            features.market_concentration, features.unique_markets
        )
        velocity_score = self.calculate_velocity_score(features)
        position_score = self.calculate_position_score(features)
        cross_market_score = self.calculate_cross_market_score(features)
        
        # Weighted probability
        probability = (
            self.weights['wallet_age'] * wallet_age_score +
            self.weights['trade_size'] * trade_size_score +
            self.weights['trade_timing'] * timing_score +
            self.weights['market_concentration'] * concentration_score +
            self.weights['velocity'] * velocity_score +
            self.weights['position_size'] * position_score +
            self.weights['cross_market'] * cross_market_score
        )
        
        probability = max(0.0, min(1.0, probability))
        
        is_insider = probability >= self.thresholds['insider_probability']
        
        # Generate flags
        flags = []
        
        if wallet_age_score > 0.7:
            flags.append("New wallet")
        if trade_size_score > 0.6:
            flags.append("Large position")
        if timing_score > 0.7:
            flags.append("Late trading")
        if concentration_score > 0.6:
            flags.append("Market concentration")
        if velocity_score > 0.7:
            flags.append("High velocity")
        if position_score > 0.6:
            flags.append("Large vs liquidity")
        if cross_market_score > 0.6:
            flags.append("Related market betting")
        
        if features.avg_time_before_resolution_hours < 6:
            flags.append("Very close to resolution")
        
        if features.trade_count <= 3:
            flags.append("Few trades")
        
        return EnhancedDetectionResult(
            wallet_address=features.wallet_address,
            is_insider=is_insider,
            probability=probability,
            wallet_age_score=wallet_age_score,
            trade_size_score=trade_size_score,
            timing_score=timing_score,
            concentration_score=concentration_score,
            velocity_score=velocity_score,
            position_score=position_score,
            wallet_age_hours=features.wallet_age_hours,
            trade_size_usd=features.max_trade_size,
            time_before_resolution_hours=features.avg_time_before_resolution_hours,
            market_count=features.unique_markets,
            flags=flags
        )
    
    def _calculate_wallet_age_score(self, hours: float) -> float:
        if hours <= 1:
            return 1.0
        elif hours <= 6:
            return 0.9
        elif hours <= 24:
            return 0.7
        elif hours <= 168:
            return 0.4
        else:
            return 0.1
    
    def _calculate_trade_size_score(self, max_size: float, total_volume: float) -> float:
        score = 0.0
        if max_size >= 50000:
            score = 1.0
        elif max_size >= 10000:
            score = 0.8
        elif max_size >= 5000:
            score = 0.5
        elif max_size >= 1000:
            score = 0.3
        else:
            score = 0.1
        
        if total_volume >= 100000:
            score = min(1.0, score + 0.2)
        
        return score
    
    def _calculate_timing_score(self, hours: float) -> float:
        if hours <= 6:
            return 1.0
        elif hours <= 24:
            return 0.8
        elif hours <= 72:
            return 0.5
        elif hours <= 168:
            return 0.3
        else:
            return 0.1
    
    def _calculate_concentration_score(self, concentration: float, num_markets: int) -> float:
        if num_markets == 1:
            return 1.0
        elif num_markets == 2:
            return 0.8
        elif num_markets <= 5:
            return 0.5
        else:
            return 0.2


def main():
    detector = EnhancedDetector()
    
    sample_trades = [
        {'wallet_address': '0xABC', 'timestamp': 1706000000, 'amount_usd': 50000, 'condition_id': '0xM1', 'outcome': 'Yes'},
        {'wallet_address': '0xABC', 'timestamp': 1706003600, 'amount_usd': 30000, 'condition_id': '0xM2', 'outcome': 'Yes'},
    ]
    
    sample_deposits = [
        {'wallet_address': '0xABC', 'timestamp': 1705999900, 'amount_usdc': 100000},
    ]
    
    market_data = {
        '0xM1': {'end_date': 1706100000, 'volume': 100000, 'liquidity': 50000, 'question': 'Will Trump win?'},
        '0xM2': {'end_date': 1706100000, 'volume': 80000, 'liquidity': 40000, 'question': 'Will Biden win?'},
    }
    
    result = detector.detect_enhanced(sample_trades, sample_deposits, market_data, {})
    
    if result:
        print(f"Insider: {result.is_insider}")
        print(f"Probability: {result.probability:.2%}")
        print(f"Scores:")
        print(f"  Wallet Age: {result.wallet_age_score:.2f}")
        print(f"  Trade Size: {result.trade_size_score:.2f}")
        print(f"  Timing: {result.timing_score:.2f}")
        print(f"  Concentration: {result.concentration_score:.2f}")
        print(f"  Velocity: {result.velocity_score:.2f}")
        print(f"  Position: {result.position_score:.2f}")
        print(f"Flags: {result.flags}")


if __name__ == "__main__":
    main()
