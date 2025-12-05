from abc import ABC, abstractmethod
import pandas as pd
from typing import Dict, List

class BaseDataProvider(ABC):
    @abstractmethod
    async def get_bars(
        self,
        symbol: str,
        resolution: str,
        from_time: int,
        to_time: int
    ) -> Dict:
        """Return bars in TradingView format"""
        pass

    @abstractmethod
    async def get_symbol_info(self, symbol: str) -> Dict:
        """Return symbol metadata"""
        pass

    @abstractmethod
    async def get_quotes(self, symbols: List[str]) -> Dict:
        """Return current quotes"""
        pass

    def format_tradingview_response(
        self,
        df: pd.DataFrame,
        symbol: str
    ) -> Dict:
        """Convert DataFrame to TradingView API format"""
        if df.empty:
            return {"s": "no_data"}

        # Normalize column names to lowercase
        df.columns = df.columns.str.lower()

        # Ensure required columns exist
        required_cols = ['timestamp', 'open', 'high', 'low', 'close', 'volume']
        for col in required_cols:
            if col not in df.columns:
                df[col] = 0 if col != 'timestamp' else pd.Timestamp.now().timestamp()

        # Sort by timestamp
        df = df.sort_values('timestamp')

        return {
            "s": "ok",
            "t": df['timestamp'].astype(int).tolist(),
            "o": df['open'].round(2).tolist(),
            "c": df['close'].round(2).tolist(),
            "h": df['high'].round(2).tolist(),
            "l": df['low'].round(2).tolist(),
            "v": df['volume'].astype(int).tolist(),
        }
