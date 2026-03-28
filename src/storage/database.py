from sqlalchemy import create_engine, Column, Integer, String, Float, DateTime, Boolean, Text, Index, ForeignKey
from sqlalchemy.ext.declarative import declarative_base
from sqlalchemy.orm import sessionmaker, relationship
from sqlalchemy.exc import IntegrityError
from datetime import datetime
from typing import List, Optional
import yaml
import os

Base = declarative_base()


class Wallet(Base):
    __tablename__ = 'wallets'
    
    id = Column(Integer, primary_key=True)
    address = Column(String(42), unique=True, index=True)
    first_deposit_tx = Column(String(66))
    first_deposit_block = Column(Integer)
    first_deposit_timestamp = Column(Integer)
    first_deposit_amount = Column(Float)
    total_deposits = Column(Float, default=0)
    total_volume = Column(Float, default=0)
    created_at = Column(DateTime, default=datetime.utcnow)
    
    trades = relationship("Trade", back_populates="wallet")
    deposits = relationship("WalletDeposit", back_populates="wallet")


class Market(Base):
    __tablename__ = 'markets'
    
    id = Column(Integer, primary_key=True)
    condition_id = Column(String(66), unique=True, index=True)
    question = Column(Text)
    end_date = Column(Integer)
    resolution = Column(String(10))
    volume_usd = Column(Float, default=0)
    created_at = Column(DateTime, default=datetime.utcnow)
    
    trades = relationship("Trade", back_populates="market")


class Trade(Base):
    __tablename__ = 'trades'
    
    id = Column(Integer, primary_key=True)
    tx_hash = Column(String(66), index=True)
    log_index = Column(Integer, nullable=False, default=0)
    transaction_index = Column(Integer, nullable=False, default=0)
    block_number = Column(Integer)
    timestamp = Column(Integer, index=True)
    
    wallet_id = Column(Integer, ForeignKey('wallets.id'), index=True)
    market_id = Column(Integer, ForeignKey('markets.id'), index=True)
    
    condition_id = Column(String(66), index=True)
    outcome = Column(String(50))
    amount_usd = Column(Float, index=True)
    maker_fee = Column(Float)
    taker_fee = Column(Float)
    
    wallet = relationship("Wallet", back_populates="trades")
    market = relationship("Market", back_populates="trades")
    
    __table_args__ = (
        Index('uq_trade_tx_log', 'tx_hash', 'log_index', unique=True),
        Index('idx_wallet_timestamp', 'wallet_id', 'timestamp'),
        Index('idx_market_timestamp', 'market_id', 'timestamp'),
        Index('idx_amount_timestamp', 'amount_usd', 'timestamp'),
    )


class WalletDeposit(Base):
    __tablename__ = 'wallet_deposits'
    
    id = Column(Integer, primary_key=True)
    tx_hash = Column(String(66), index=True)
    log_index = Column(Integer, nullable=False, default=0)
    transaction_index = Column(Integer, nullable=False, default=0)
    block_number = Column(Integer)
    timestamp = Column(Integer, index=True)
    wallet_id = Column(Integer, ForeignKey('wallets.id'), index=True)
    amount_usdc = Column(Float)
    is_first_deposit = Column(Boolean, default=False)
    
    wallet = relationship("Wallet", back_populates="deposits")

    __table_args__ = (
        Index('uq_deposit_tx_log', 'tx_hash', 'log_index', unique=True),
    )


class InsiderDetection(Base):
    __tablename__ = 'insider_detections'
    
    id = Column(Integer, primary_key=True)
    wallet_id = Column(Integer, ForeignKey('wallets.id'), index=True)
    market_id = Column(Integer, ForeignKey('markets.id'), index=True)
    
    probability = Column(Float)
    is_insider = Column(Boolean)
    
    wallet_age_hours = Column(Float)
    trade_size_usd = Column(Float)
    time_before_resolution_hours = Column(Float)
    market_count = Column(Integer)
    concentration_score = Column(Float)
    
    flags = Column(Text)
    detected_at = Column(DateTime, default=datetime.utcnow, index=True)
    
    wallet = relationship("Wallet")
    market = relationship("Market")


class Database:
    def __init__(self, config_path: str = "config/config.yaml", config_dict: dict = None):
        if config_dict:
            config = config_dict
        else:
            try:
                with open(config_path, 'r') as f:
                    config = yaml.safe_load(f) or {}
            except Exception:
                config = {}
        
        db_url = os.environ.get('DATABASE_URL', config.get('DATABASE_URL'))
        
        if not db_url:
            db_url = "postgresql://localhost:5432/polymarket"
        
        self.engine = create_engine(db_url)
        self.Session = sessionmaker(bind=self.engine)
    
    def create_tables(self):
        Base.metadata.create_all(self.engine)
    
    def drop_tables(self):
        Base.metadata.drop_all(self.engine)
    
    def get_session(self):
        return self.Session()
    
    def add_wallet(self, address: str, first_deposit_tx: str, first_deposit_block: int, 
                   first_deposit_timestamp: int, first_deposit_amount: float) -> Wallet:
        session = self.get_session()
        try:
            wallet = Wallet(
                address=address,
                first_deposit_tx=first_deposit_tx,
                first_deposit_block=first_deposit_block,
                first_deposit_timestamp=first_deposit_timestamp,
                first_deposit_amount=first_deposit_amount,
                total_deposits=first_deposit_amount
            )
            session.add(wallet)
            session.commit()
            session.refresh(wallet)
            return wallet
        finally:
            session.close()
    
    def get_or_create_wallet(self, address: str) -> Wallet:
        session = self.get_session()
        try:
            wallet = session.query(Wallet).filter_by(address=address).first()
            if not wallet:
                wallet = Wallet(address=address)
                session.add(wallet)
                session.commit()
                session.refresh(wallet)
            return wallet
        finally:
            session.close()
    
    def add_trade(self, trade_data: dict) -> Trade:
        session = self.get_session()
        try:
            wallet = self.get_or_create_wallet(trade_data['wallet_address'])
            
            trade = Trade(
                tx_hash=trade_data['tx_hash'],
                log_index=int(trade_data.get('log_index', 0) or 0),
                transaction_index=int(trade_data.get('transaction_index', 0) or 0),
                block_number=trade_data['block_number'],
                timestamp=trade_data['timestamp'],
                wallet_id=wallet.id,
                condition_id=trade_data.get('condition_id', ''),
                outcome=trade_data.get('outcome', ''),
                amount_usd=trade_data['amount_usd'],
                maker_fee=trade_data.get('maker_fee', 0),
                taker_fee=trade_data.get('taker_fee', 0)
            )
            
            wallet.total_volume += trade_data['amount_usd']
            
            session.add(trade)
            try:
                session.commit()
            except IntegrityError:
                session.rollback()
                existing = session.query(Trade).filter_by(
                    tx_hash=trade.tx_hash,
                    log_index=trade.log_index,
                ).first()
                return existing

            session.refresh(trade)
            return trade
        finally:
            session.close()
    
    def add_deposit(self, deposit_data: dict) -> WalletDeposit:
        session = self.get_session()
        try:
            wallet = session.query(Wallet).filter_by(address=deposit_data['wallet_address']).first()
            
            is_first = False
            if not wallet:
                wallet = Wallet(
                    address=deposit_data['wallet_address'],
                    first_deposit_tx=deposit_data['tx_hash'],
                    first_deposit_block=deposit_data['block_number'],
                    first_deposit_timestamp=deposit_data['timestamp'],
                    first_deposit_amount=deposit_data['amount_usdc'],
                    total_deposits=deposit_data['amount_usdc']
                )
                is_first = True
                session.add(wallet)
            else:
                wallet.total_deposits += deposit_data['amount_usdc']
                if not wallet.first_deposit_tx:
                    wallet.first_deposit_tx = deposit_data['tx_hash']
                    wallet.first_deposit_block = deposit_data['block_number']
                    wallet.first_deposit_timestamp = deposit_data['timestamp']
                    wallet.first_deposit_amount = deposit_data['amount_usdc']
                    is_first = True
            
            deposit = WalletDeposit(
                tx_hash=deposit_data['tx_hash'],
                log_index=int(deposit_data.get('log_index', 0) or 0),
                transaction_index=int(deposit_data.get('transaction_index', 0) or 0),
                block_number=deposit_data['block_number'],
                timestamp=deposit_data['timestamp'],
                wallet=wallet,  # Use relationship instead of ID
                amount_usdc=deposit_data['amount_usdc'],
                is_first_deposit=is_first
            )
            
            session.add(deposit)
            try:
                session.commit()
            except IntegrityError:
                session.rollback()
                existing = session.query(WalletDeposit).filter_by(
                    tx_hash=deposit.tx_hash,
                    log_index=deposit.log_index,
                ).first()
                return existing

            session.refresh(deposit)
            return deposit
        finally:
            session.close()
    
    def get_wallet_trades(self, wallet_address: str, limit: int = 100) -> List[Trade]:
        session = self.get_session()
        try:
            wallet = session.query(Wallet).filter_by(address=wallet_address).first()
            if not wallet:
                return []
            
            return session.query(Trade).filter_by(wallet_id=wallet.id).order_by(Trade.timestamp.desc()).limit(limit).all()
        finally:
            session.close()
    
    def get_wallet_stats(self, wallet_address: str) -> dict:
        session = self.get_session()
        try:
            wallet = session.query(Wallet).filter_by(address=wallet_address).first()
            if not wallet:
                return {}
            
            trades = session.query(Trade).filter_by(wallet_id=wallet.id).all()
            
            return {
                'address': wallet.address,
                'first_deposit_timestamp': wallet.first_deposit_timestamp,
                'total_deposits': wallet.total_deposits,
                'total_volume': wallet.total_volume,
                'trade_count': len(trades),
                'total_traded': sum(t.amount_usd for t in trades)
            }
        finally:
            session.close()
    
    def get_recent_insider_trades(self, limit: int = 50) -> List[InsiderDetection]:
        session = self.get_session()
        try:
            return session.query(InsiderDetection).filter_by(
                is_insider=True
            ).order_by(InsiderDetection.detected_at.desc()).limit(limit).all()
        finally:
            session.close()
    
    def add_insider_detection(self, detection_data: dict) -> InsiderDetection:
        session = self.get_session()
        try:
            wallet = self.get_or_create_wallet(detection_data['wallet_address'])
            
            detection = InsiderDetection(
                wallet_id=wallet.id,
                probability=detection_data['probability'],
                is_insider=detection_data['is_insider'],
                wallet_age_hours=detection_data.get('wallet_age_hours', 0),
                trade_size_usd=detection_data.get('trade_size_usd', 0),
                time_before_resolution_hours=detection_data.get('time_before_resolution_hours', 0),
                market_count=detection_data.get('market_count', 0),
                concentration_score=detection_data.get('concentration_score', 0),
                flags=detection_data.get('flags', '')
            )
            
            session.add(detection)
            session.commit()
            session.refresh(detection)
            return detection
        finally:
            session.close()


if __name__ == "__main__":
    db = Database()
    db.create_tables()
    print("Database tables created")
