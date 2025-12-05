import yfinance as yf
import pandas as pd
from datetime import datetime
from typing import Dict, List
from .base import BaseDataProvider

class FreeDataProvider(BaseDataProvider):
    """Free tier: Uses yfinance (15min delayed)"""

    async def get_bars(
        self,
        symbol: str,
        resolution: str,
        from_time: int,
        to_time: int
    ) -> Dict:
        # Free tier only supports daily bars
        if resolution != "1D":
            raise ValueError("Free tier only supports daily (1D) intervals")

        # Extract ticker from "EXCHANGE:TICKER" format
        ticker = symbol.split(':')[-1]

        # Convert timestamps to dates
        start_date = datetime.fromtimestamp(from_time)
        end_date = datetime.fromtimestamp(to_time)

        # Fetch from yfinance
        stock = yf.Ticker(ticker)
        hist = stock.history(
            start=start_date,
            end=end_date,
            interval="1d",
            timeout=10
        )

        if hist.empty:
            return {"s": "no_data"}

        # Format for TradingView
        hist = hist.reset_index()
        hist['timestamp'] = hist['Date'].astype('int64') // 10**9

        return self.format_tradingview_response(hist, symbol)

    async def get_symbol_info(self, symbol: str) -> Dict:
        ticker = symbol.split(':')[-1]

        try:
            stock = yf.Ticker(ticker)
            info = stock.info

            return {
                "name": symbol,
                "ticker": ticker,
                "exchange": symbol.split(':')[0],
                "type": "stock",
                "pricescale": 100,  # 2 decimal places
                "session": "0900-1600",
                "timezone": "America/New_York",
                "minmov": 1,
                "minmove2": 0,
                "has_intraday": False,  # Free tier: no intraday
                "supported_resolutions": ["1D"],
            }
        except Exception:
            return {
                "name": symbol,
                "ticker": ticker,
                "exchange": symbol.split(':')[0],
                "error": "Symbol not found"
            }

    async def get_quotes(self, symbols: List[str]) -> Dict:
        # Free tier: mock quotes with delay
        result = {}
        for symbol in symbols:
            ticker = symbol.split(':')[-1]
            try:
                stock = yf.Ticker(ticker)
                info = stock.info
                result[symbol] = {
                    "bid": info.get('bid', 0),
                    "ask": info.get('ask', 0),
                    "last": info.get('currentPrice', 0),
                    "volume": info.get('volume', 0),
                    "delay": 15,  # 15 minute delay
                    "source": "yfinance"
                }
            except Exception:
                result[symbol] = {"error": "Symbol not found"}

        return result
