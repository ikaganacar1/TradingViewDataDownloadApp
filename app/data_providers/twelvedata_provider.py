import httpx
import pandas as pd
from datetime import datetime
from typing import Dict, List
from .base import BaseDataProvider

class TwelveDataProvider(BaseDataProvider):
    """Free tier with intraday data using Twelve Data (800 requests/day free)"""

    def __init__(self, api_key: str):
        self.api_key = api_key
        self.base_url = "https://api.twelvedata.com"

    async def get_bars(
        self,
        symbol: str,
        resolution: str,
        from_time: int,
        to_time: int
    ) -> Dict:
        # 1. Convert Resolution to Twelve Data format
        # TV: 1m, 5m, 1h, 1D, 1W
        # 12Data: 1min, 5min, 1h, 1day, 1week
        interval_map = {
            "1m": "1min", "5m": "5min", "15m": "15min", "30m": "30min",
            "1h": "1h", "2h": "2h", "4h": "4h",
            "1D": "1day", "1W": "1week", "1M": "1month"
        }
        interval = interval_map.get(resolution, "1day")

        # 2. Prepare Symbol (Strip Exchange)
        # Twelve Data uses "AAPL", "BTC/USD", not "NASDAQ:AAPL"
        ticker = symbol.split(':')[-1] if ':' in symbol else symbol

        # 3. Request Data
        async with httpx.AsyncClient() as client:
            params = {
                "symbol": ticker,
                "interval": interval,
                "apikey": self.api_key,
                "outputsize": 5000,
                # Format timestamps to "YYYY-MM-DD HH:MM:SS" if needed, 
                # but 12Data supports implicit ranges via outputsize mostly. 
                # Strict range filtering is safer done in Pandas below.
            }
            
            try:
                response = await client.get(f"{self.base_url}/time_series", params=params, timeout=10.0)
                data = response.json()
            except Exception as e:
                return {"s": "error", "errmsg": str(e)}

            if data.get("status") == "error":
                return {"s": "error", "errmsg": data.get("message", "Unknown error")}

            if "values" not in data:
                return {"s": "no_data"}

            # 4. Process Data
            df = pd.DataFrame(data["values"])
            
            # 12Data returns most recent first, we need chronological
            df = df.iloc[::-1]

            # Parse columns
            df["timestamp"] = pd.to_datetime(df["datetime"]).astype('int64') // 10**9
            df["open"] = df["open"].astype(float)
            df["high"] = df["high"].astype(float)
            df["low"] = df["low"].astype(float)
            df["close"] = df["close"].astype(float)
            df["volume"] = df["volume"].astype(int)

            # Filter by requested time range
            df = df[(df["timestamp"] >= from_time) & (df["timestamp"] <= to_time)]

            return self.format_tradingview_response(df, symbol)

    async def get_symbol_info(self, symbol: str) -> Dict:
        ticker = symbol.split(':')[-1] if ':' in symbol else symbol
        return {
            "name": ticker,
            "ticker": ticker,
            "exchange": symbol.split(':')[0] if ':' in symbol else "NYSE",
            "type": "stock",
            "pricescale": 100,
            "session": "0930-1600",
            "timezone": "America/New_York",
            "minmov": 1,
            "minmove2": 0,
            "has_intraday": True,
            "supported_resolutions": ["1m", "5m", "15m", "1h", "4h", "1D", "1W", "1M"],
            "currency": "USD",
        }

    async def get_quotes(self, symbols: List[str]) -> Dict:
        # Handles batch quotes
        tickers = [s.split(':')[-1] for s in symbols]
        ticker_str = ",".join(tickers)
        
        result = {}
        async with httpx.AsyncClient() as client:
            try:
                response = await client.get(
                    f"{self.base_url}/quote",
                    params={"symbol": ticker_str, "apikey": self.api_key}
                )
                data = response.json()
                
                # Normalize response (it changes structure if 1 vs many symbols)
                quotes_data = data if "symbol" not in data else {data["symbol"]: data}
                
                for sym in symbols:
                    ticker = sym.split(':')[-1]
                    if ticker in quotes_data:
                        q = quotes_data[ticker]
                        result[sym] = {
                            "bid": 0, 
                            "ask": 0,
                            "last": float(q.get("close", 0) or q.get("previous_close", 0)),
                            "volume": int(q.get("volume", 0) or 0),
                            "change": float(q.get("change", 0) or 0),
                            "change_percent": q.get("percent_change", 0),
                            "delay": 0,
                            "source": "twelvedata"
                        }
                    else:
                        result[sym] = {"error": "Symbol not found"}
            except Exception:
                pass
                
        return result