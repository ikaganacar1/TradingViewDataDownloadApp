import httpx
import pandas as pd
from datetime import datetime
from typing import Dict, List
from .base import BaseDataProvider

# Alpha Vantage interval mapping
INTERVAL_MAP = {
    "1m": "1min",
    "5m": "5min",
    "15m": "15min",
    "30m": "30min",
    "1h": "60min",
    "1D": "daily",
    "1W": "weekly",
    "1M": "monthly"
}


class AlphaVantageProvider(BaseDataProvider):
    """Free tier with intraday data using Alpha Vantage (25 requests/day free)"""

    def __init__(self, api_key: str):
        self.api_key = api_key
        self.base_url = "https://www.alphavantage.co/query"

    async def get_bars(
        self,
        symbol: str,
        resolution: str,
        from_time: int,
        to_time: int
    ) -> Dict:
        # Convert TradingView symbol to plain ticker
        ticker = symbol.split(':')[-1] if ':' in symbol else symbol

        # Map resolution to Alpha Vantage format
        av_interval = INTERVAL_MAP.get(resolution)
        if not av_interval:
            raise ValueError(f"Unsupported resolution: {resolution}")

        async with httpx.AsyncClient() as client:
            if av_interval in ["1min", "5min", "15min", "30min", "60min"]:
                # Intraday endpoint
                params = {
                    "function": "TIME_SERIES_INTRADAY",
                    "symbol": ticker,
                    "interval": av_interval,
                    "outputsize": "full",
                    "apikey": self.api_key
                }
                time_series_key = f"Time Series ({av_interval})"
            elif av_interval == "daily":
                params = {
                    "function": "TIME_SERIES_DAILY",
                    "symbol": ticker,
                    "outputsize": "full",
                    "apikey": self.api_key
                }
                time_series_key = "Time Series (Daily)"
            elif av_interval == "weekly":
                params = {
                    "function": "TIME_SERIES_WEEKLY",
                    "symbol": ticker,
                    "apikey": self.api_key
                }
                time_series_key = "Weekly Time Series"
            else:  # monthly
                params = {
                    "function": "TIME_SERIES_MONTHLY",
                    "symbol": ticker,
                    "apikey": self.api_key
                }
                time_series_key = "Monthly Time Series"

            response = await client.get(self.base_url, params=params, timeout=30.0)
            data = response.json()

            # Check for errors
            if "Error Message" in data:
                return {"s": "error", "errmsg": data["Error Message"]}
            if "Note" in data:
                # Rate limit exceeded
                return {"s": "error", "errmsg": "API rate limit exceeded. Try again later."}
            if time_series_key not in data:
                return {"s": "no_data"}

            # Parse time series data
            time_series = data[time_series_key]
            rows = []

            for date_str, values in time_series.items():
                # Parse timestamp
                if " " in date_str:  # Intraday format: "2024-01-15 16:00:00"
                    ts = int(datetime.strptime(date_str, "%Y-%m-%d %H:%M:%S").timestamp())
                else:  # Daily format: "2024-01-15"
                    ts = int(datetime.strptime(date_str, "%Y-%m-%d").timestamp())

                # Filter by time range
                if from_time <= ts <= to_time:
                    rows.append({
                        "timestamp": ts,
                        "open": float(values["1. open"]),
                        "high": float(values["2. high"]),
                        "low": float(values["3. low"]),
                        "close": float(values["4. close"]),
                        "volume": int(values["5. volume"])
                    })

            if not rows:
                return {"s": "no_data"}

            df = pd.DataFrame(rows)
            return self.format_tradingview_response(df, symbol)

    async def get_symbol_info(self, symbol: str) -> Dict:
        ticker = symbol.split(':')[-1] if ':' in symbol else symbol
        exchange = symbol.split(':')[0] if ':' in symbol else ""

        async with httpx.AsyncClient() as client:
            params = {
                "function": "OVERVIEW",
                "symbol": ticker,
                "apikey": self.api_key
            }
            response = await client.get(self.base_url, params=params, timeout=10.0)
            data = response.json()

            if not data or "Symbol" not in data:
                return {
                    "name": symbol,
                    "ticker": ticker,
                    "exchange": exchange,
                    "error": "Symbol not found"
                }

            return {
                "name": data.get("Name", symbol),
                "ticker": ticker,
                "exchange": data.get("Exchange", exchange),
                "type": "stock",
                "pricescale": 100,
                "session": "0930-1600",
                "timezone": "America/New_York",
                "minmov": 1,
                "minmove2": 0,
                "has_intraday": True,
                "supported_resolutions": ["1m", "5m", "15m", "30m", "1h", "1D", "1W", "1M"],
                "currency": data.get("Currency", "USD"),
                "sector": data.get("Sector", ""),
                "industry": data.get("Industry", ""),
            }

    async def get_quotes(self, symbols: List[str]) -> Dict:
        result = {}
        async with httpx.AsyncClient() as client:
            for symbol in symbols:
                ticker = symbol.split(':')[-1] if ':' in symbol else symbol
                try:
                    params = {
                        "function": "GLOBAL_QUOTE",
                        "symbol": ticker,
                        "apikey": self.api_key
                    }
                    response = await client.get(self.base_url, params=params, timeout=10.0)
                    data = response.json()

                    quote = data.get("Global Quote", {})
                    if quote:
                        result[symbol] = {
                            "bid": 0,  # Alpha Vantage doesn't provide bid/ask
                            "ask": 0,
                            "last": float(quote.get("05. price", 0)),
                            "volume": int(quote.get("06. volume", 0)),
                            "change": float(quote.get("09. change", 0)),
                            "change_percent": quote.get("10. change percent", "0%"),
                            "delay": 0,
                            "source": "alphavantage"
                        }
                    else:
                        result[symbol] = {"error": "Symbol not found"}
                except Exception:
                    result[symbol] = {"error": "Failed to fetch quote"}

        return result
