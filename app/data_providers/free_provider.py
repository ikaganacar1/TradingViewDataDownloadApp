import yfinance as yf
import pandas as pd
from datetime import datetime
from typing import Dict, List
from .base import BaseDataProvider

# Exchange suffix mapping: TradingView exchange -> yfinance suffix
EXCHANGE_SUFFIXES = {
    # Turkish Market
    "BIST": ".IS",
    "IST": ".IS",
    # European Markets
    "XETR": ".DE",
    "FRA": ".DE",
    "LSE": ".L",
    "EURONEXT": ".PA",
    "EPA": ".PA",
    "BIT": ".MI",
    "BME": ".MC",
    "SWX": ".SW",
    "AMS": ".AS",
    # Asian Markets
    "TSE": ".T",
    "TYO": ".T",
    "HKEX": ".HK",
    "SSE": ".SS",
    "SZSE": ".SZ",
    "KRX": ".KS",
    "KOSDAQ": ".KQ",
    "NSE": ".NS",
    "BSE": ".BO",
    "ASX": ".AX",
    # Americas
    "TSX": ".TO",
    "BOVESPA": ".SA",
    "BMV": ".MX",
    # US Markets (no suffix needed)
    "NASDAQ": "",
    "NYSE": "",
    "AMEX": "",
    "NYSEARCA": "",
}

# Crypto exchanges
CRYPTO_EXCHANGES = {"BINANCE", "COINBASE", "KRAKEN", "BITSTAMP", "CRYPTO"}


class FreeDataProvider(BaseDataProvider):
    """Free tier: Uses yfinance (15min delayed)"""

    def _convert_symbol(self, symbol: str) -> str:
        """Convert TradingView symbol format to yfinance format"""
        if ':' not in symbol:
            return symbol

        exchange, ticker = symbol.split(':', 1)
        exchange = exchange.upper()

        # Handle crypto symbols (e.g., CRYPTO:BTCUSD -> BTC-USD)
        if exchange in CRYPTO_EXCHANGES:
            # Remove common suffixes and add -USD
            for suffix in ['USDT', 'USD', 'BUSD']:
                if ticker.endswith(suffix):
                    ticker = ticker[:-len(suffix)]
                    break
            return f"{ticker}-USD"

        # Handle stock exchanges
        suffix = EXCHANGE_SUFFIXES.get(exchange, "")
        return ticker + suffix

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

        # Convert TradingView symbol to yfinance format
        ticker = self._convert_symbol(symbol)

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
        ticker = self._convert_symbol(symbol)
        display_ticker = symbol.split(':')[-1] if ':' in symbol else symbol
        exchange = symbol.split(':')[0] if ':' in symbol else ""

        try:
            stock = yf.Ticker(ticker)
            info = stock.info

            # Determine symbol type
            if exchange.upper() in CRYPTO_EXCHANGES:
                symbol_type = "crypto"
                session = "24x7"
            else:
                symbol_type = "stock"
                session = "0900-1600"

            return {
                "name": info.get('longName', symbol),
                "ticker": display_ticker,
                "exchange": exchange,
                "type": symbol_type,
                "pricescale": 100,
                "session": session,
                "timezone": "America/New_York",
                "minmov": 1,
                "minmove2": 0,
                "has_intraday": False,
                "supported_resolutions": ["1D"],
                "currency": info.get('currency', 'USD'),
            }
        except Exception:
            return {
                "name": symbol,
                "ticker": display_ticker,
                "exchange": exchange,
                "error": "Symbol not found"
            }

    async def get_quotes(self, symbols: List[str]) -> Dict:
        result = {}
        for symbol in symbols:
            ticker = self._convert_symbol(symbol)
            try:
                stock = yf.Ticker(ticker)
                info = stock.info
                result[symbol] = {
                    "bid": info.get('bid', 0),
                    "ask": info.get('ask', 0),
                    "last": info.get('currentPrice', info.get('regularMarketPrice', 0)),
                    "volume": info.get('volume', info.get('regularMarketVolume', 0)),
                    "delay": 15,
                    "source": "yfinance"
                }
            except Exception:
                result[symbol] = {"error": "Symbol not found"}

        return result
