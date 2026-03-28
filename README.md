# Polymarket Insider Trading Detection System

Production-grade system for detecting insider trading on Polymarket prediction markets.

## Architecture

```
polymarket-insider/
├── config/
│   ├── config.yaml           # Main configuration
│   └── detector.conf        # C++ detector config
├── cpp/
│   ├── detector.hpp         # Fast C++ detection engine
│   └── main.cpp             # C++ CLI + benchmark
├── src/
│   ├── indexer/
│   │   └── blockchain_indexer.py    # Blockchain event indexing
│   ├── storage/
│   │   └── database.py              # PostgreSQL storage
│   ├── detection/
│   │   ├── detector.py              # Basic detector
│   │   └── enhanced_detector.py     # Enhanced detector (more factors)
│   └── utils/
│       ├── data_collector.py        # GraphQL data collection
│       └── known_insiders.py        # Known insider wallets
├── tests/
│   └── test_detection.py    # Test suite
├── main.py                  # CLI
├── Dockerfile
└── docker-compose.yml
```

## Quick Start

```bash
# Install deps & build C++
cd polymarket-insider
pip install -r requirements.txt
cmake -B build -DCMAKE_BUILD_TYPE=Release
cmake --build build --config Release
cp build/detector /usr/local/bin/

# Run tests
python -m pytest tests/ -v

# Run C++ benchmark
./build/detector --benchmark
# Output: ~2M detections/sec

# Index blockchain
python main.py index --sync

# Detect
python main.py detect --save

# Check wallet
python main.py wallet 0xd4vd...
```

## Detection Algorithm

### Basic Factors (from PDF requirements)
1. **Wallet Age**: Time between first deposit and first trade
2. **Trade Size**: Large single trades
3. **Timing**: Trading close to market resolution (< 3 days)
4. **Market Concentration**: Few markets traded

### Enhanced Factors (additional)
5. **Velocity**: High trades per hour
6. **Position Size**: Position relative to market liquidity
7. **Cross-Market**: Related market betting patterns
8. **Outcome Correctness**: For resolved markets

## Data Collection Strategies

### 1. Blockchain Indexing
- Index `OrderFilled` events from Polymarket contract
- Index `Transfer` events from USDC.e contract
- Track first deposit to identify new wallets

### 2. GraphQL Subgraph
```python
from src.utils.data_collector import DataCollector
collector = DataCollector()
markets = collector.get_active_markets(50)
trades = collector.get_trades_from_subgraph(market_id)
```

### 3. Market Analysis
```python
from src.utils.data_collector import MarketAnalyzer
analyzer = MarketAnalyzer()
risk = analyzer.find_concentration_risk(market_id)
late_traders = analyzer.find_late_traders(market_id)
```

## Known Insider Wallets (from PDF)

```python
from src.utils.known_insiders import KNOWN_INSIDER_WALLETS
# 0xd4vd - Google d4vd market alpha raccoon
# 0xee50a31c3f5a7c77824b12a941a54388a2827ed6 - drizzl3r
# 0xc51eedc01790252d571648cb4abd8e9876de5202 - hogriddahhhh
# ... more in known_insiders.py
```

## Ideas for More Data & Improvements

### Data Sources
1. **Twitter/X API** - Monitor accounts that post early about events
2. **Discord/Telegram** - Alert bots in prediction market groups
3. **News APIs** - Correlate with breaking news timing
4. **Polymarket API** - Official API for historical data
5. **Dune Analytics** - Community analytics & queries
6. ** RPC** - Get your own Polygon RPC (Alchemy, Infura)

### Algorithm Improvements
1. **Machine Learning** - Train classifier on known insiders
2. **Graph Analysis** - Network of wallet interactions
3. **Sentiment Analysis** - News/social sentiment scoring
4. **Time Series** - Anomaly detection on trading patterns
5. **Ensemble** - Combine multiple detection methods

### Real-time Features
1. **WebSocket Feed** - Live trade monitoring
2. **Alert System** - Push notifications for suspicious activity
3. **Dashboard** - Web UI for monitoring
4. **Historical Backtesting** - Test detection on past events

## C++ Performance

```
Running benchmark...
Processed 10000 wallets in 4540 microseconds
Average per wallet: 0.454 microseconds
Throughput: 2.20264e+06 detections/sec
```

The C++ detector can process **2.2 million wallet analyses per second**.

## Docker

```bash
# Start all services
docker-compose up -d

# With custom RPC
POLYGON_RPC_URL=https://your-rpc.com docker-compose up
```
