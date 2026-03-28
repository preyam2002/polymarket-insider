import asyncio
import logging
from typing import List, Optional
from web3 import Web3

from src.indexer.blockchain_indexer import PolymarketIndexer
from src.detection.enhanced_detector import EnhancedDetector
from src.storage.database import Database

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

class RealtimeWatcher:
    """
    Monitors Polymarket events in real-time, processes trades,
    and runs detection immediately.
    """
    def __init__(self, config_path: str = "config/config.yaml"):
        self.indexer = PolymarketIndexer(config_path)
        self.detector = EnhancedDetector(config_path)
        self.db = Database(config_path)
        self.db.create_tables()
        self.running = False
        
        # We need a WebSocket provider for real-time events,
        # but standard HTTP polling is safer for reliability if WS drops.
        # Let's use a tight polling loop (every 2-5 seconds).
        self.poll_interval = 2.0 

    async def start(self):
        logger.info("Starting real-time watcher...")
        self.running = True
        
        last_block = self.indexer.w3.eth.block_number
        
        while self.running:
            try:
                current_block = self.indexer.w3.eth.block_number
                
                if current_block > last_block:
                    logger.info(f"New block: {current_block} (since {last_block})")
                    
                    # 1. Index new trades & deposits
                    trades, deposits = self.indexer.index_blocks(last_block + 1, current_block, progress=False)
                    
                    if trades or deposits:
                        logger.info(f"Found {len(trades)} trades, {len(deposits)} deposits")
                        
                        # 2. Save to DB
                        self._save_to_db(trades, deposits)
                        
                        # 3. Run Detection on affected wallets
                        await self._process_detections(trades, deposits)
                    
                    last_block = current_block
                
                await asyncio.sleep(self.poll_interval)
                
            except Exception as e:
                logger.error(f"Error in watcher loop: {e}")
                await asyncio.sleep(5) # Backoff

    def stop(self):
        self.running = False
        logger.info("Watcher stopped.")

    def _save_to_db(self, trades, deposits):
        """Persist new events."""
        for t in trades:
            try:
                self.db.add_trade({
                    'tx_hash': t.tx_hash,
                    'block_number': t.block_number,
                    'timestamp': t.timestamp,
                    'wallet_address': t.wallet_address,
                    'condition_id': t.condition_id or "",
                    'outcome': t.outcome or "",
                    'amount_usd': t.amount_usd,
                    'maker_fee': t.maker_fee,
                    'taker_fee': t.taker_fee
                })
            except Exception as e:
                logger.debug(f"Failed to add trade {t.tx_hash}: {e}")
        
        for d in deposits:
            try:
                self.db.add_deposit({
                    'tx_hash': d.tx_hash,
                    'block_number': d.block_number,
                    'timestamp': d.timestamp,
                    'wallet_address': d.wallet_address,
                    'amount_usdc': d.amount_usdc
                })
            except Exception as e:
                logger.debug(f"Failed to add deposit {d.tx_hash}: {e}")

    async def _process_detections(self, trades, deposits):
        """
        Run detection for wallets involved in new activity.
        """
        active_wallets = set(t.wallet_address for t in trades) | set(d.wallet_address for d in deposits)
        
        if not active_wallets:
            return

        logger.info(f" analyzing {len(active_wallets)} active wallets...")
        
        # Get full history for these wallets to run accurate detection
        # Note: In production, fetching *all* history might be slow.
        # Ideally, we cache wallet state or use incremental updates.
        # For now, we query the DB.
        
        for wallet_addr in active_wallets:
            wallet_trades = self.db.get_wallet_trades(wallet_addr, limit=500) # Limit history for speed
            # We need deposits too for age calculation, but DB methods for deposits might need adding or direct query
            # Let's assume we fetch basic deposit info or mock it for speed if needed
            # For accurate age, we need at least the FIRST deposit.
            
            # Simple workaround: fetch wallet stats
            stats = self.db.get_wallet_stats(wallet_addr)
            
            # Convert DB models to dicts for detector
            t_dicts = [{
                'wallet_address': wallet_addr,
                'timestamp': t.timestamp,
                'condition_id': t.condition_id,
                'outcome': t.outcome,
                'amount_usd': t.amount_usd
            } for t in wallet_trades]
            
            # Mock deposits list with just the first deposit if available
            d_dicts = []
            if stats.get('first_deposit_timestamp'):
                d_dicts.append({
                    'wallet_address': wallet_addr,
                    'timestamp': stats['first_deposit_timestamp'],
                    'amount_usdc': stats['total_deposits']
                })

            # Run detection
            # Market data needs to be fetched or cached.
            # Empty market data for now (timing score will be 0, but others work)
            market_data = {} 
            
            result = self.detector.detect_enhanced(t_dicts, d_dicts, market_data, {})
            
            if result and result.is_insider:
                logger.warning(f"🚨 INSIDER DETECTED: {wallet_addr} (Prob: {result.probability:.2%})")
                self._send_alert(result)
                
                # Save detection
                self.db.add_insider_detection({
                    'wallet_address': result.wallet_address,
                    'probability': result.probability,
                    'is_insider': True,
                    'wallet_age_hours': result.wallet_age_hours,
                    'trade_size_usd': result.trade_size_usd,
                    'time_before_resolution_hours': result.time_before_resolution_hours,
                    'market_count': result.market_count,
                    'concentration_score': result.concentration_score,
                    'flags': ','.join(result.flags)
                })

    def _send_alert(self, result):
        """Send webhook alert."""
        # TODO: Implement Slack/Discord webhook
        pass

if __name__ == "__main__":
    watcher = RealtimeWatcher()
    try:
        asyncio.run(watcher.start())
    except KeyboardInterrupt:
        watcher.stop()
