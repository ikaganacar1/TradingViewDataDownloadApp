from pydantic import BaseModel, Field, field_validator
from typing import Optional

class HistoricalDataRequest(BaseModel):
    symbol: str = Field(..., description="Symbol in format EXCHANGE:TICKER (e.g., NASDAQ:AAPL)")
    resolution: str = Field(..., description="Time interval: 1D for free, 1m-1M for paid")
    from_timestamp: Optional[int] = Field(None, description="Unix timestamp (seconds)")
    to_timestamp: Optional[int] = Field(None, description="Unix timestamp (seconds)")
    api_key: str = Field(..., description="User API key for tier detection")

    @field_validator('symbol')
    @classmethod
    def validate_symbol(cls, v):
        if ':' not in v:
            raise ValueError('Symbol must be in format EXCHANGE:TICKER')
        exchange, ticker = v.split(':')
        if not exchange or not ticker:
            raise ValueError('Invalid symbol format')
        return v.upper()

    @field_validator('resolution')
    @classmethod
    def validate_resolution(cls, v):
        # We'll validate against tier in the endpoint
        return v

class SymbolInfoRequest(BaseModel):
    symbol: str
    api_key: str

class QuotesRequest(BaseModel):
    symbols: str  # Comma-separated
    api_key: str
