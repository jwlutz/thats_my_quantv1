#!/usr/bin/env python
"""
Compute technical indicators on OHLCV data.
Extracted from indicator_selector.py to avoid import issues.
"""

import numpy as np
import pandas as pd
from typing import Tuple

def compute_rsi(series: pd.Series, period: int = 14) -> pd.Series:
    """Relative Strength Index"""
    delta = series.diff()
    gain = (delta.where(delta > 0, 0)).rolling(window=period).mean()
    loss = (-delta.where(delta < 0, 0)).rolling(window=period).mean()
    rs = gain / loss
    return 100 - (100 / (1 + rs))

def compute_bollinger_bands(series: pd.Series, period: int = 20, std: float = 2) -> Tuple[pd.Series, pd.Series]:
    """Bollinger Bands"""
    sma = series.rolling(period).mean()
    rolling_std = series.rolling(period).std()
    upper = sma + (rolling_std * std)
    lower = sma - (rolling_std * std)
    return upper, lower

def compute_atr(high: pd.Series, low: pd.Series, close: pd.Series, period: int = 14) -> pd.Series:
    """Average True Range"""
    tr1 = high - low
    tr2 = abs(high - close.shift())
    tr3 = abs(low - close.shift())
    tr = pd.concat([tr1, tr2, tr3], axis=1).max(axis=1)
    return tr.rolling(period).mean()

def compute_indicators(df: pd.DataFrame, close_col: str = 'close') -> pd.DataFrame:
    """
    Compute 20 technical indicators on 1-minute bars.
    
    Args:
        df: DataFrame with OHLCV columns (open, high, low, close, volume)
        close_col: Name of close price column
    
    Returns:
        DataFrame with added indicator columns
    """
    data = df.copy()
    c = data[close_col]
    h = data['high']
    l = data['low']
    v = data['volume']
    
    # Trend indicators
    data['sma_5'] = c.rolling(5).mean()
    data['sma_10'] = c.rolling(10).mean()
    data['sma_20'] = c.rolling(20).mean()
    data['ema_5'] = c.ewm(span=5, adjust=False).mean()
    data['ema_10'] = c.ewm(span=10, adjust=False).mean()
    data['ema_20'] = c.ewm(span=20, adjust=False).mean()
    
    # Momentum indicators
    data['rsi_14'] = compute_rsi(c, 14)
    data['rsi_7'] = compute_rsi(c, 7)
    data['mom_5'] = c.diff(5)
    data['mom_10'] = c.diff(10)
    data['roc_10'] = c.pct_change(10) * 100
    
    # Volatility indicators
    data['bb_upper'], data['bb_lower'] = compute_bollinger_bands(c, 20, 2)
    data['atr_14'] = compute_atr(h, l, c, 14)
    
    # Volume indicators
    data['obv'] = (v * np.sign(c.diff())).cumsum()
    data['vwap'] = (c * v).cumsum() / v.cumsum()
    
    # Price action
    data['high_low_ratio'] = h / l
    data['close_open_ratio'] = c / data['open']
    
    # MACD
    ema_12 = c.ewm(span=12, adjust=False).mean()
    ema_26 = c.ewm(span=26, adjust=False).mean()
    data['macd'] = ema_12 - ema_26
    data['macd_signal'] = data['macd'].ewm(span=9, adjust=False).mean()
    data['macd_hist'] = data['macd'] - data['macd_signal']
    
    return data

# To calculate actual option returns based on real market prices run:
#   python /Users/nate/quant/thats_my_quantv1/backtest_real_options.py
