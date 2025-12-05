from fastapi import FastAPI, HTTPException, Header, Query, Request
from fastapi.middleware.cors import CORSMiddleware
from slowapi import Limiter, _rate_limit_exceeded_handler
from slowapi.util import get_remote_address
from slowapi.errors import RateLimitExceeded
from datetime import datetime
import json

from .config import settings, API_KEYS, Tier
from .data_providers.base import BaseDataProvider
from .data_providers.free_provider import FreeDataProvider
from .data_providers.paid_provider import PaidDataProvider
from .utils.cache import CacheManager

# Initialize app
app = FastAPI(
    title="TradingView Datafeed API",
    description="Backend that implements TradingView's broker API spec",
    version="1.0.0"
)

# CORS middleware
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Rate limiting
limiter = Limiter(key_func=get_remote_address)
app.state.limiter = limiter
app.add_exception_handler(RateLimitExceeded, _rate_limit_exceeded_handler)

# Cache manager
cache_manager = CacheManager(settings.REDIS_URL)

# Data providers
free_provider = FreeDataProvider()
paid_provider = None
if settings.ALPACA_API_KEY and settings.ALPACA_SECRET_KEY:
    paid_provider = PaidDataProvider(
        settings.ALPACA_API_KEY,
        settings.ALPACA_SECRET_KEY
    )


def get_tier(api_key: str) -> Tier:
    """Validate API key and return tier"""
    if api_key not in API_KEYS:
        raise HTTPException(status_code=401, detail="Invalid API key")
    return API_KEYS[api_key]["tier"]


def get_provider(tier: Tier) -> BaseDataProvider:
    """Get appropriate data provider"""
    if tier == Tier.FREE:
        return free_provider
    elif tier == Tier.PAID:
        if not paid_provider:
            raise HTTPException(
                status_code=503,
                detail="Paid provider not configured. Set ALPACA_API_KEY."
            )
        return paid_provider
    raise HTTPException(status_code=400, detail="Invalid tier")


# ===== TradingView Broker API Endpoints =====

@app.get("/")
async def root():
    return {
        "message": "TradingView Datafeed API",
        "endpoints": {
            "history": "/history?symbol=NASDAQ:AAPL&resolution=1D&from=...&to=...",
            "symbol_info": "/symbol_info?symbol=NASDAQ:AAPL",
            "quotes": "/quotes?symbols=NASDAQ:AAPL,NYSE:SPY",
            "config": "/config"
        }
    }


@app.get("/config")
@limiter.limit("100/minute")
async def get_config(request: Request):
    """TradingView widget calls this on init"""
    return {
        "supports_search": True,
        "supports_group_request": False,
        "supported_resolutions_paid": settings.SUPPORTED_RESOLUTIONS_PAID,
        "supported_resolutions_free": settings.SUPPORTED_RESOLUTIONS_FREE,
        "supports_marks": False,
        "supports_time": True,
        "exchanges": [
            {"value": "NASDAQ", "name": "NASDAQ", "desc": "NASDAQ Stock Market"},
            {"value": "NYSE", "name": "NYSE", "desc": "New York Stock Exchange"},
            {"value": "BINANCE", "name": "Binance", "desc": "Binance Crypto"},
        ],
        "symbols_types": [
            {"name": "Stock", "value": "stock"},
            {"name": "Crypto", "value": "crypto"},
        ]
    }


@app.get("/history")
@limiter.limit("60/hour")
async def get_history(
    request: Request,
    symbol: str = Query(..., description="Symbol in EXCHANGE:TICKER format"),
    resolution: str = Query(..., description="Time interval (e.g., 1D, 1m)"),
    from_: int = Query(..., alias="from", description="Unix timestamp start"),
    to: int = Query(..., description="Unix timestamp end"),
    api_key: str = Header(..., alias="X-API-KEY")
):
    """
    Main endpoint: TradingView chart calls this for historical data
    Example: /history?symbol=NASDAQ:AAPL&resolution=1D&from=1704067200&to=1733011200
    """
    try:
        # Validate tier
        tier = get_tier(api_key)

        # Get provider
        provider = get_provider(tier)

        # Tier-specific validation
        if tier == Tier.FREE:
            if resolution != "1D":
                raise HTTPException(
                    status_code=400,
                    detail="Free tier only supports daily (1D) intervals"
                )
            # Limit date range (30 days for free tier)
            if (to - from_) > (30 * 86400):
                raise HTTPException(
                    status_code=400,
                    detail="Free tier limited to 30 days of historical data"
                )

        # Fetch data (with caching)
        cache_key = f"bars:{symbol}:{resolution}:{from_}:{to}"
        cached = cache_manager.get(cache_key)
        if cached:
            return json.loads(cached)

        # Get bars from provider
        data = await provider.get_bars(symbol, resolution, from_, to)

        # Cache the result
        ttl = 300 if tier == Tier.PAID else 3600  # Longer cache for free tier
        cache_manager.setex(cache_key, ttl, json.dumps(data))

        return data

    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@app.get("/symbol_info")
@limiter.limit("100/minute")
async def get_symbol_info(
    request: Request,
    symbol: str = Query(...),
    api_key: str = Header(..., alias="X-API-KEY")
):
    """Provides symbol metadata to TradingView"""
    try:
        tier = get_tier(api_key)
        provider = get_provider(tier)
        return await provider.get_symbol_info(symbol)
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@app.get("/quotes")
@limiter.limit("100/minute")
async def get_quotes(
    request: Request,
    symbols: str = Query(..., description="Comma-separated symbols"),
    api_key: str = Header(..., alias="X-API-KEY")
):
    """Provides current quotes to TradingView"""
    try:
        tier = get_tier(api_key)
        provider = get_provider(tier)
        symbols_list = symbols.split(',')
        return await provider.get_quotes(symbols_list)
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@app.get("/time")
async def get_time():
    """TradingView uses this for time sync"""
    return int(datetime.now().timestamp())


# ===== Utility Endpoints =====

@app.get("/search")
@limiter.limit("60/hour")
async def search_symbols(
    request: Request,
    query: str = Query(..., min_length=2),
    api_key: str = Header(..., alias="X-API-KEY")
):
    """Custom symbol search (required for free tier)"""
    # Mock search - in production, query Yahoo Finance or your DB
    mock_symbols = [
        {"symbol": "NASDAQ:AAPL", "name": "Apple Inc.", "type": "stock"},
        {"symbol": "NASDAQ:MSFT", "name": "Microsoft Corp.", "type": "stock"},
        {"symbol": "NYSE:SPY", "name": "SPDR S&P 500 ETF", "type": "stock"},
        {"symbol": "BINANCE:BTCUSDT", "name": "Bitcoin", "type": "crypto"},
    ]

    return [s for s in mock_symbols if query.upper() in s['symbol']]


@app.get("/tier")
async def get_current_tier(api_key: str = Header(..., alias="X-API-KEY")):
    """Check current tier and limits"""
    tier = get_tier(api_key)
    return {
        "tier": tier,
        "limits": {
            "rate_limit": settings.FREE_TIER_LIMIT if tier == Tier.FREE else settings.PAID_TIER_LIMIT,
            "supported_resolutions": settings.SUPPORTED_RESOLUTIONS_FREE if tier == Tier.FREE else settings.SUPPORTED_RESOLUTIONS_PAID,
            "max_history_days": 30 if tier == Tier.FREE else "unlimited"
        }
    }


if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="0.0.0.0", port=8000)
