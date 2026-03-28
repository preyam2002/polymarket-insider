import logging
import networkx as nx
import pandas as pd
from typing import List, Dict, Set
from collections import defaultdict
from tqdm import tqdm

from src.storage.database import Database, WalletDeposit, Trade

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

class GraphAnalyzer:
    """
    Detects clusters of wallets that are funded by the same sources or trade in coordinated patterns.
    """
    def __init__(self, db_config: Dict = None):
        self.db = Database(config_dict=db_config)
        self.graph = nx.Graph() # Undirected graph for general connectivity
        self.directed_graph = nx.DiGraph() # Directed for flow of funds

    def build_funding_graph(self):
        """
        Build a graph where edges represent funding relationships (USDC transfers).
        Nodes: Wallet addresses.
        Edges: Transfers (Deposits).
        """
        logger.info("Building funding graph...")
        session = self.db.get_session()
        try:
            # Get all transfers/deposits
            # Note: The indexer only captures transfers TO the wallet from USDC contract, 
            # but we need "From -> To" relationships.
            # Ideally, we query the blockchain for `Transfer(from, to, value)` events where `to` is our target wallet.
            
            # Since our current indexer schema `WalletDeposit` might store the transaction hash,
            # we can infer the 'funder' if we query enriched data.
            # FOR NOW: Let's assume we have a table or way to get 'from_address'.
            # If not, we can only cluster by "Same Funder" if the funding source is an exchange or bridge, which is less useful.
            #
            # However, we CAN cluster by "Co-trading": Wallets trading the same market at similar times.
            pass
        finally:
            session.close()

    def build_co_trading_graph(self, time_window_seconds: int = 3600):
        """
        Build a graph where edges connect wallets that traded the SAME market within a small time window.
        """
        logger.info("Building co-trading graph...")
        session = self.db.get_session()
        try:
            trades = session.query(Trade).order_by(Trade.condition_id, Trade.timestamp).all()
            
            market_trades = defaultdict(list)
            for t in trades:
                market_trades[t.condition_id].append(t)
            
            for market_id, m_trades in tqdm(market_trades.items(), desc="Processing markets"):
                # Sliding window to find co-traders
                for i in range(len(m_trades)):
                    t1 = m_trades[i]
                    for j in range(i + 1, len(m_trades)):
                        t2 = m_trades[j]
                        
                        if t2.timestamp - t1.timestamp > time_window_seconds:
                            break
                        
                        if t1.wallet.address != t2.wallet.address:
                            # Add edge
                            w1 = t1.wallet.address
                            w2 = t2.wallet.address
                            
                            if self.graph.has_edge(w1, w2):
                                self.graph[w1][w2]['weight'] += 1
                            else:
                                self.graph.add_edge(w1, w2, weight=1)
            
            logger.info(f"Graph built: {self.graph.number_of_nodes()} nodes, {self.graph.number_of_edges()} edges.")
            
        finally:
            session.close()

    def detect_sybil_clusters(self, min_co_trades: int = 5) -> List[Set[str]]:
        """
        Find clusters of wallets that trade together frequently (Sybil / Bot networks).
        """
        # Filter edges by weight
        strong_edges = [(u, v) for u, v, d in self.graph.edges(data=True) if d['weight'] >= min_co_trades]
        
        filtered_graph = nx.Graph()
        filtered_graph.add_edges_from(strong_edges)
        
        clusters = list(nx.connected_components(filtered_graph))
        
        # Sort by size
        clusters.sort(key=len, reverse=True)
        
        return [c for c in clusters if len(c) > 1]

    def export_graph_json(self, filepath: str = "wallet_graph.json"):
        """Export for visualization (e.g. D3.js or Gephi)"""
        data = nx.node_link_data(self.graph)
        import json
        with open(filepath, 'w') as f:
            json.dump(data, f)
        logger.info(f"Graph exported to {filepath}")
