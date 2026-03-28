import os
import sys
from datetime import datetime
import shutil

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from src.storage.database import Database

def setup_demo():
    db_path = "demo.db"
    if os.path.exists(db_path):
        os.remove(db_path)
    
    config = {
        'DATABASE_URL': f"sqlite:///{db_path}",
        'INSIDER_DETECTION': {'min_trade_size_usd': 10}
    }
    
    print(f"Creating demo DB at {db_path}...")
    db = Database(config_dict=config)
    db.create_tables()
    
    # Populate
    now = int(datetime.utcnow().timestamp())
    
    # Insider Wallet (High volume, new wallet)
    wallet_addr = "0xINSIDER_DEMO_123"
    db.add_deposit({
        'tx_hash': '0x123', 'block_number': 100, 'timestamp': now - 7200,
        'wallet_address': wallet_addr, 'amount_usdc': 50000
    })
    db.add_trade({
        'tx_hash': '0xabc', 'block_number': 110, 'timestamp': now - 3600,
        'wallet_address': wallet_addr, 'condition_id': '0xMARKET_X',
        'outcome': 'Yes', 'amount_usd': 20000, 'maker_fee': 0, 'taker_fee': 0
    })
    
    print("Demo data populated.")
    
    # Create config file for CLI
    with open("config_demo.yaml", "w") as f:
        f.write(f"""
DATABASE_URL: sqlite:///{os.path.abspath(db_path)}
INSIDER_DETECTION:
  min_trade_size_usd: 10
  min_total_volume_usd: 100
  weights:
    wallet_age: 0.15
    trade_size: 0.25
    trade_timing: 0.25
    market_concentration: 0.20
    velocity: 0.05
    position_size: 0.05
    cross_market: 0.05
  thresholds:
    insider_probability: 0.5
""")

if __name__ == "__main__":
    setup_demo()
