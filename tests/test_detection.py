import os
import sys
import pytest
from collections import defaultdict

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from src.detection.detector import InsiderDetector, DetectionResult
from src.storage.database import Database, Base


class TestDetector:
    @pytest.fixture
    def detector(self):
        return InsiderDetector()
    
    @pytest.fixture
    def sample_insider_trades(self):
        return [
            {'wallet_address': '0xABC123', 'timestamp': 1706000000, 'amount_usd': 50000, 'condition_id': '0xMARKET1', 'outcome': 'Yes'},
            {'wallet_address': '0xABC123', 'timestamp': 1706003600, 'amount_usd': 30000, 'condition_id': '0xMARKET2', 'outcome': 'Yes'},
        ]
    
    @pytest.fixture
    def sample_insider_deposits(self):
        return [
            {'wallet_address': '0xABC123', 'timestamp': 1705999940, 'amount_usdc': 100000},
        ]
    
    @pytest.fixture
    def sample_normal_trades(self):
        return [
            {'wallet_address': '0xNORMAL1', 'timestamp': 1704000000, 'amount_usd': 500, 'condition_id': '0xMARKET1', 'outcome': 'No'},
            {'wallet_address': '0xNORMAL1', 'timestamp': 1704100000, 'amount_usd': 300, 'condition_id': '0xMARKET2', 'outcome': 'Yes'},
            {'wallet_address': '0xNORMAL1', 'timestamp': 1704200000, 'amount_usd': 700, 'condition_id': '0xMARKET3', 'outcome': 'No'},
        ]
    
    @pytest.fixture
    def sample_normal_deposits(self):
        return [
            {'wallet_address': '0xNORMAL1', 'timestamp': 1703000000, 'amount_usdc': 2000},
        ]
    
    def test_detector_identifies_insider(self, detector, sample_insider_trades, sample_insider_deposits):
        market_end_dates = {
            '0xMARKET1': 1706100000,
            '0xMARKET2': 1706100000,
        }
        
        result = detector.detect(sample_insider_trades, sample_insider_deposits, market_end_dates)
        
        assert result is not None
        assert result.is_insider is True
        assert result.probability > 0.5
        assert 'New wallet' in result.flags or 'Large trade size' in result.flags
    
    def test_detector_rejects_normal(self, detector, sample_normal_trades, sample_normal_deposits):
        market_end_dates = {
            '0xMARKET1': 1750000000,
            '0xMARKET2': 1750000000,
            '0xMARKET3': 1750000000,
        }
        
        trades = [
            {'wallet_address': '0xNORMAL1', 'timestamp': 1704000000, 'amount_usd': 5000, 'condition_id': '0xMARKET1', 'outcome': 'No'},
            {'wallet_address': '0xNORMAL1', 'timestamp': 1704100000, 'amount_usd': 3000, 'condition_id': '0xMARKET2', 'outcome': 'Yes'},
            {'wallet_address': '0xNORMAL1', 'timestamp': 1704200000, 'amount_usd': 7000, 'condition_id': '0xMARKET3', 'outcome': 'No'},
        ]
        
        result = detector.detect(trades, sample_normal_deposits, market_end_dates)
        
        assert result is not None
        assert result.is_insider is False
    
    def test_scan_wallets_finds_insiders(self, detector):
        all_trades = [
            {'wallet_address': '0xINSIDER1', 'timestamp': 1706000000, 'amount_usd': 80000, 'condition_id': '0xM1', 'outcome': 'Yes'},
            {'wallet_address': '0xINSIDER1', 'timestamp': 1706003600, 'amount_usd': 40000, 'condition_id': '0xM2', 'outcome': 'Yes'},
            {'wallet_address': '0xNORMAL1', 'timestamp': 1704000000, 'amount_usd': 100, 'condition_id': '0xM1', 'outcome': 'No'},
            {'wallet_address': '0xNORMAL1', 'timestamp': 1704100000, 'amount_usd': 150, 'condition_id': '0xM2', 'outcome': 'Yes'},
        ]
        
        all_deposits = [
            {'wallet_address': '0xINSIDER1', 'timestamp': 1705999900, 'amount_usdc': 150000},
            {'wallet_address': '0xNORMAL1', 'timestamp': 1703000000, 'amount_usdc': 500},
        ]
        
        market_end_dates = {'0xM1': 1706100000, '0xM2': 1706100000}
        
        results = detector.scan_wallets(all_trades, all_deposits, market_end_dates)
        
        assert len(results) > 0
        
        insider_addresses = [r.wallet_address for r in results if r.is_insider]
        assert '0xINSIDER1' in insider_addresses
    
    def test_wallet_age_calculation(self, detector):
        trades = [
            {'wallet_address': '0xTEST', 'timestamp': 1706000000, 'amount_usd': 10000, 'condition_id': '0xM1', 'outcome': 'Yes'},
        ]
        deposits = [
            {'wallet_address': '0xTEST', 'timestamp': 1705999900, 'amount_usdc': 20000},
        ]
        
        result = detector.detect(trades, deposits, {'0xM1': 1706100000})
        
        assert result.wallet_age_hours < 1
    
    def test_timing_score(self, detector):
        trades = [
            {'wallet_address': '0xTEST', 'timestamp': 1706080000, 'amount_usd': 10000, 'condition_id': '0xM1', 'outcome': 'Yes'},
        ]
        
        result = detector.detect(trades, [], {'0xM1': 1706090000})
        
        assert result.timing_score > 0.7


class TestCppDetector:
    def test_cpp_benchmark_runs(self):
        import subprocess
        import os
        
        detector_path = os.path.join(os.path.dirname(os.path.dirname(__file__)), 'build', 'detector')
        
        if not os.path.exists(detector_path):
            pytest.skip("C++ detector not built")
        
        result = subprocess.run(
            [detector_path, '--benchmark'],
            capture_output=True,
            text=True,
            timeout=30
        )
        
        assert result.returncode == 0
        assert 'Processed' in result.stdout
        assert 'detections/sec' in result.stdout
    
    def test_cpp_single_detection(self):
        import subprocess
        import os
        
        detector_path = os.path.join(os.path.dirname(os.path.dirname(__file__)), 'build', 'detector')
        
        if not os.path.exists(detector_path):
            pytest.skip("C++ detector not built")
        
        result = subprocess.run(
            [detector_path, '0x1234567890abcdef1234567890abcdef12345678'],
            capture_output=True,
            text=True,
            timeout=10
        )
        
        assert result.returncode == 0
        assert 'Insider:' in result.stdout


class TestEdgeCases:
    def test_empty_trades(self):
        from src.detection.detector import InsiderDetector
        
        detector = InsiderDetector()
        result = detector.detect([], [], {})
        
        assert result is None
    
    def test_zero_volume(self):
        from src.detection.detector import InsiderDetector
        
        detector = InsiderDetector()
        trades = [
            {'wallet_address': '0xTEST', 'timestamp': 1706000000, 'amount_usd': 10, 'condition_id': '0xM1', 'outcome': 'Yes'},
        ]
        
        result = detector.detect(trades, [], {'0xM1': 1706100000})
        
        assert result is None
    
    def test_unknown_wallet(self):
        from src.detection.detector import InsiderDetector
        
        detector = InsiderDetector()
        
        assert detector.detect([], [], {}) is None


if __name__ == '__main__':
    pytest.main([__file__, '-v'])
