from alpaca.data import StockHistoricalDataClient
from alpaca.data.requests import StockBarsRequest, StockLatestQuoteRequest
from alpaca.data.timeframe import TimeFrame, TimeFrameUnit
from typing import Dict, List
from datetime import datetime
from .base import BaseDataProvider

class PaidDataProvider(BaseDataProvider):
    """Paid tier: Uses Alpaca/Polygon for real-time data"""

    def __init__(self, api_key: str, secret_key: str):
        self.client = StockHistoricalDataClient(api_key, secret_key)

    def _convert_resolution(self, resolution: str) -> TimeFrame:
        """Convert TradingView resolution to Alpaca TimeFrame"""
        resolution_map = {
            "1m": TimeFrame.Minute,
            "5m": TimeFrame(5, TimeFrameUnit.Minute),
            "15m": TimeFrame(15, TimeFrameUnit.Minute),
            "1h": TimeFrame.Hour,
            "4h": TimeFrame(4, TimeFrameUnit.Hour),
            "1D": TimeFrame.Day,
            "1W": TimeFrame.Week,
            "1M": TimeFrame.Month
        }
        return resolution_map.get(resolution, TimeFrame.Day)

    async def get_bars(
        self,
        symbol: str,
        resolution: str,
        from_time: int,
        to_time: int
    ) -> Dict:
        ticker = symbol.split(':')[-1]

        request = StockBarsRequest(
            symbol_or_symbols=[ticker],
            timeframe=self._convert_resolution(resolution),
            start=datetime.fromtimestamp(from_time),
            end=datetime.fromtimestamp(to_time)
        )

        bars = self.client.get_stock_bars(request)

        if not bars.data:
            return {"s": "no_data"}

        # Convert to DataFrame
        df = bars.df.reset_index()
        df['timestamp'] = df['timestamp'].astype('int64') // 10**9

        return self.format_tradingview_response(df, symbol)

    async def get_symbol_info(self, symbol: str) -> Dict:
        ticker = symbol.split(':')[-1]

        return {
            "name": symbol,
            "ticker": ticker,
            "exchange": symbol.split(':')[0],
            "type": "stock",
            "pricescale": 100,
            "session": "0930-1600,1730-2000",  # Extended hours
            "timezone": "America/New_York",
            "minmov": 1,
            "minmove2": 0,
            "has_intraday": True,
            "has_daily": True,
            "has_weekly_and_monthly": True,
            "supported_resolutions": ["1m", "5m", "15m", "1h", "4h", "1D", "1W", "1M"],
        }

    async def get_quotes(self, symbols: List[str]) -> Dict:
        # Alpaca real-time quotes
        tickers = [s.split(':')[-1] for s in symbols]

        request = StockLatestQuoteRequest(symbol_or_symbols=tickers)
        quotes = self.client.get_stock_latest_quote(request)

        result = {}
        for symbol in symbols:
            ticker = symbol.split(':')[-1]
            if ticker in quotes:
                quote = quotes[ticker]
                result[symbol] = {
                    "bid": quote.bid_price,
                    "ask": quote.ask_price,
                    "bid_size": quote.bid_size,
                    "ask_size": quote.ask_size,
                    "delay": 0,  # Real-time
                    "source": "alpaca"
                }
            else:
                result[symbol] = {"error": "Symbol not found"}

        return result
