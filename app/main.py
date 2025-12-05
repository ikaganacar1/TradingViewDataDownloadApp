from fastapi import FastAPI, HTTPException, Header, Query, Request
from fastapi.middleware.cors import CORSMiddleware
from slowapi import Limiter, _rate_limit_exceeded_handler
from slowapi.util import get_remote_address
from slowapi.errors import RateLimitExceeded
from datetime import datetime
import json
import yfinance as yf
import httpx

from .config import settings, API_KEYS, Tier, Provider
from .data_providers.base import BaseDataProvider
from .data_providers.free_provider import FreeDataProvider
from .data_providers.paid_provider import PaidDataProvider
from .data_providers.alphavantage_provider import AlphaVantageProvider
from .data_providers.twelvedata_provider import TwelveDataProvider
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
alphavantage_provider = None
paid_provider = None
twelvedata_provider = None


if settings.ALPHAVANTAGE_API_KEY:
    alphavantage_provider = AlphaVantageProvider(settings.ALPHAVANTAGE_API_KEY)

if settings.ALPACA_API_KEY and settings.ALPACA_SECRET_KEY:
    paid_provider = PaidDataProvider(
        settings.ALPACA_API_KEY,
        settings.ALPACA_SECRET_KEY
    )

if settings.TWELVEDATA_API_KEY:
    twelvedata_provider = TwelveDataProvider(settings.TWELVEDATA_API_KEY)

def get_tier(api_key: str) -> Tier:
    """Validate API key and return tier"""
    if api_key not in API_KEYS:
        raise HTTPException(status_code=401, detail="Invalid API key")
    return API_KEYS[api_key]["tier"]


def get_provider(tier: Tier, provider: str = None) -> BaseDataProvider:
    """Get appropriate data provider based on tier and provider selection"""
    # If specific provider requested
    if provider:
        provider = provider.lower()
        if provider == Provider.ALPHAVANTAGE:
            if not alphavantage_provider:
                raise HTTPException(
                    status_code=503,
                    detail="Alpha Vantage not configured. Set ALPHAVANTAGE_API_KEY."
                )
            return alphavantage_provider
        elif provider == Provider.TWELVEDATA:
            if not twelvedata_provider:
                raise HTTPException(
                    status_code=503,
                    detail="Twelve Data not configured. Set TWELVEDATA_API_KEY."
                )
            return twelvedata_provider

        elif provider == Provider.ALPACA:
            if not paid_provider:
                raise HTTPException(
                    status_code=503,
                    detail="Alpaca not configured. Set ALPACA_API_KEY."
                )
            return paid_provider
        elif provider == Provider.YFINANCE:
            return free_provider

    # Default based on tier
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
    api_key: str = Header(..., alias="X-API-KEY"),
    provider_name: str = Query(None, alias="provider", description="Data provider: yfinance, alphavantage, alpaca")
):
    """
    Main endpoint: TradingView chart calls this for historical data
    Example: /history?symbol=NASDAQ:AAPL&resolution=1D&from=1704067200&to=1733011200&provider=alphavantage
    """
    try:
        # Validate tier
        tier = get_tier(api_key)

        # Get provider
        data_provider = get_provider(tier, provider_name)

        # Provider-specific validation
        if provider_name and provider_name.lower() == "alphavantage":
            if resolution not in settings.SUPPORTED_RESOLUTIONS_ALPHAVANTAGE:
                raise HTTPException(
                    status_code=400,
                    detail=f"Alpha Vantage supports: {', '.join(settings.SUPPORTED_RESOLUTIONS_ALPHAVANTAGE)}"
                )
        elif not provider_name and tier == Tier.FREE:
            if resolution != "1D":
                raise HTTPException(
                    status_code=400,
                    detail="Free tier (yfinance) only supports daily (1D) intervals. Use provider=alphavantage for intraday."
                )
            # Limit date range (30 days for free tier)
            if (to - from_) > (30 * 86400):
                raise HTTPException(
                    status_code=400,
                    detail="Free tier limited to 30 days of historical data"
                )

        # Fetch data (with caching)
        provider_key = provider_name or "default"
        cache_key = f"bars:{provider_key}:{symbol}:{resolution}:{from_}:{to}"
        cached = cache_manager.get(cache_key)
        if cached:
            return json.loads(cached)

        # Get bars from provider
        data = await data_provider.get_bars(symbol, resolution, from_, to)

        # Cache the result (shorter for alphavantage due to rate limits)
        if provider_name and provider_name.lower() == "alphavantage":
            ttl = 1800  # 30 min cache for Alpha Vantage (limited requests)
        else:
            ttl = 300 if tier == Tier.PAID else 3600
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

# Exchange mapping for display
YFINANCE_TO_TV_EXCHANGE = {
    "NMS": "NASDAQ",
    "NYQ": "NYSE",
    "NGM": "NASDAQ",
    "NCM": "NASDAQ",
    "ASE": "AMEX",
    "PCX": "NYSEARCA",
    "IST": "BIST",
    "TYO": "TSE",
    "JPX": "TSE",
    "HKG": "HKEX",
    "LSE": "LSE",
    "GER": "XETR",
    "FRA": "FRA",
    "PAR": "EURONEXT",
    "AMS": "EURONEXT",
    "MIL": "BIT",
    "MCE": "BME",
    "SHH": "SSE",
    "SHZ": "SZSE",
    "NSI": "NSE",
    "BOM": "BSE",
    "KSC": "KRX",
    "KOE": "KOSDAQ",
    "ASX": "ASX",
    "SAO": "BOVESPA",
    "TOR": "TSX",
    "MEX": "BMV",
    "CCC": "CRYPTO",  # Crypto
}

@app.get("/search")
@limiter.limit("120/minute")
async def search_symbols(
    request: Request,
    query: str = Query(..., min_length=1),
    type: str = Query(None, description="Filter by type: stock, crypto, etf"),
    exchange: str = Query(None, description="Filter by exchange"),
    limit: int = Query(20, ge=1, le=50),
    api_key: str = Header(..., alias="X-API-KEY")
):
    """
    Search for symbols using Yahoo Finance
    Returns symbols in TradingView format (EXCHANGE:TICKER)
    """
    try:
        # Check cache first
        cache_key = f"search:{query}:{type}:{exchange}:{limit}"
        cached = cache_manager.get(cache_key)
        if cached:
            return json.loads(cached)

        results = []

        # Use Yahoo Finance search API
        async with httpx.AsyncClient() as client:
            response = await client.get(
                "https://query2.finance.yahoo.com/v1/finance/search",
                params={
                    "q": query,
                    "quotesCount": limit,
                    "newsCount": 0,
                    "enableFuzzyQuery": True,
                    "quotesQueryId": "tss_match_phrase_query"
                },
                headers={"User-Agent": "Mozilla/5.0"},
                timeout=10.0
            )

            if response.status_code == 200:
                data = response.json()
                quotes = data.get("quotes", [])

                for quote in quotes:
                    symbol = quote.get("symbol", "")
                    name = quote.get("longname") or quote.get("shortname", "")
                    quote_type = quote.get("quoteType", "").lower()
                    exchange_code = quote.get("exchange", "")

                    # Map quote type
                    if quote_type == "equity":
                        symbol_type = "stock"
                    elif quote_type == "etf":
                        symbol_type = "etf"
                    elif quote_type == "cryptocurrency":
                        symbol_type = "crypto"
                    elif quote_type == "future":
                        symbol_type = "futures"
                    elif quote_type == "index":
                        symbol_type = "index"
                    else:
                        symbol_type = quote_type or "stock"

                    # Filter by type if specified
                    if type and symbol_type != type.lower():
                        continue

                    # Map exchange to TradingView format
                    tv_exchange = YFINANCE_TO_TV_EXCHANGE.get(exchange_code, exchange_code)

                    # Filter by exchange if specified
                    if exchange and tv_exchange.upper() != exchange.upper():
                        continue

                    # Format symbol for TradingView
                    if symbol_type == "crypto":
                        # Crypto: BTC-USD -> CRYPTO:BTCUSD
                        clean_symbol = symbol.replace("-", "")
                        tv_symbol = f"CRYPTO:{clean_symbol}"
                    else:
                        tv_symbol = f"{tv_exchange}:{symbol.split('.')[0]}"

                    results.append({
                        "symbol": tv_symbol,
                        "name": name,
                        "type": symbol_type,
                        "exchange": tv_exchange,
                        "yf_symbol": symbol,  # Original yfinance symbol for reference
                    })

        # Cache results for 5 minutes
        cache_manager.setex(cache_key, 300, json.dumps(results))

        return results

    except Exception as e:
        # Fallback to basic search if Yahoo API fails
        return [{
            "symbol": f"NASDAQ:{query.upper()}",
            "name": query.upper(),
            "type": "stock",
            "exchange": "NASDAQ",
            "error": str(e)
        }]


@app.get("/providers")
async def get_providers():
    """List available data providers and their capabilities"""
    providers = [
        {
            "id": "yfinance",
            "name": "Yahoo Finance",
            "description": "Free, 15-minute delayed data. Daily bars only.",
            "available": True,
            "resolutions": settings.SUPPORTED_RESOLUTIONS_FREE,
            "rate_limit": "Unlimited",
            "markets": ["US Stocks", "International", "Crypto", "ETFs"],
            "delay": "15 min"
        },
        {
            "id": "alphavantage",
            "name": "Alpha Vantage",
            "description": "Free with API key. Intraday support (25 req/day free tier).",
            "available": alphavantage_provider is not None,
            "resolutions": settings.SUPPORTED_RESOLUTIONS_ALPHAVANTAGE,
            "rate_limit": "25/day (free), 75/min (premium)",
            "markets": ["US Stocks", "Forex", "Crypto"],
            "delay": "Real-time"
        },
        {
            "id": "alpaca",
            "name": "Alpaca Markets",
            "description": "Requires Alpaca account. Real-time US market data.",
            "available": paid_provider is not None,
            "resolutions": settings.SUPPORTED_RESOLUTIONS_PAID,
            "rate_limit": "200/min",
            "markets": ["US Stocks", "Crypto"],
            "delay": "Real-time"
        }
    ]
    return {"providers": providers}


@app.get("/tier")
async def get_current_tier(api_key: str = Header(..., alias="X-API-KEY")):
    """Check current tier, limits, and available providers"""
    tier = get_tier(api_key)

    # List available providers
    available_providers = ["yfinance"]
    if alphavantage_provider:
        available_providers.append("alphavantage")
    if paid_provider:
        available_providers.append("alpaca")
    if twelvedata_provider:
        available_providers.append("twelvedata")

    return {
        "tier": tier,
        "limits": {
            "rate_limit": settings.FREE_TIER_LIMIT if tier == Tier.FREE else settings.PAID_TIER_LIMIT,
            "supported_resolutions": settings.SUPPORTED_RESOLUTIONS_FREE if tier == Tier.FREE else settings.SUPPORTED_RESOLUTIONS_PAID,
            "max_history_days": 30 if tier == Tier.FREE else "unlimited"
        },
        "providers": {
            "available": available_providers,
            "default": "yfinance" if tier == Tier.FREE else "alpaca",
            "alphavantage_resolutions": settings.SUPPORTED_RESOLUTIONS_ALPHAVANTAGE if alphavantage_provider else []
        }
    }


if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="0.0.0.0", port=8000)
