import os
from enum import Enum
from typing import Optional, List
from pydantic_settings import BaseSettings

class Tier(str, Enum):
    FREE = "free"
    PAID = "paid"

class Provider(str, Enum):
    YFINANCE = "yfinance"
    ALPHAVANTAGE = "alphavantage"
    ALPACA = "alpaca"
    TWELVEDATA = "twelvedata"

class Settings(BaseSettings):
    # API Keys (set in .env)
    ALPACA_API_KEY: Optional[str] = None
    ALPACA_SECRET_KEY: Optional[str] = None
    ALPHAVANTAGE_API_KEY: Optional[str] = None
    TWELVEDATA_API_KEY: Optional[str] = None # Add this line

    # Rate Limits
    FREE_TIER_LIMIT: str = "60/hour"
    PAID_TIER_LIMIT: str = "1000/hour"

    # Cache
    REDIS_URL: str = "redis://localhost:6380"
    CACHE_TTL: int = 300  # 5 minutes

    # TradingView Compliance
    SUPPORTED_RESOLUTIONS_FREE: List[str] = ["1D"]
    SUPPORTED_RESOLUTIONS_ALPHAVANTAGE: List[str] = ["1m", "5m", "15m", "30m", "1h", "1D", "1W", "1M"]
    SUPPORTED_RESOLUTIONS_PAID: List[str] = ["1m", "5m", "15m", "1h", "4h", "1D", "1W", "1M"]
    SUPPORTED_RESOLUTIONS_TWELVEDATA: List[str] = ["1m", "5m", "15m", "30m", "1h", "2h", "4h", "1D", "1W", "1M"]
    MAX_BARS_FREE: int = 1000
    MAX_BARS_PAID: int = 50000

    class Config:
        env_file = ".env"

settings = Settings()

# In-memory API key store (replace with database in production)
API_KEYS = {
    "demo_free_key": {"tier": Tier.FREE, "name": "Free Demo"},
    "demo_paid_key": {"tier": Tier.PAID, "name": "Paid Demo"},
}
