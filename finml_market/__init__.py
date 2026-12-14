"""Daily A-share market data and factor interfaces."""
from .pool import MarketDataAdapter, MarketDataPool
from .provider import FactorBatch, FactorConfig, MarketFactorProvider
from .stock_index import StockIndex

__all__ = ["MarketDataAdapter", "MarketDataPool", "MarketFactorProvider",
           "FactorBatch", "FactorConfig", "StockIndex"]
