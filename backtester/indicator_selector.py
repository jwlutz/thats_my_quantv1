import numpy as np
import pandas as pd
from typing import List, Tuple, Dict
from itertools import combinations
from sklearn.ensemble import RandomForestClassifier
from sklearn.model_selection import TimeSeriesSplit
from sklearn.metrics import accuracy_score, precision_score, recall_score, f1_score
import warnings
import logging

warnings.filterwarnings('ignore')
logger = logging.getLogger(__name__)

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

def label_15min_trend(df: pd.DataFrame, forward_bars: int = 15, 
                      threshold: float = 0.001, close_col: str = 'close') -> pd.Series:
    """
    Label each bar based on 15-minute forward move:
      +1 if close rises > threshold in next 15 bars
      -1 if close falls > threshold in next 15 bars
       0 otherwise (neutral/chop)
    
    Args:
        df: DataFrame with close prices
        forward_bars: Number of bars to look ahead (15 for 15 minutes)
        threshold: Minimum % move to classify as trend (default 0.1%)
        close_col: Name of close price column
    
    Returns:
        Series of labels: -1, 0, +1
    """
    c = df[close_col]
    fwd_ret = c.shift(-forward_bars) / c - 1.0
    
    labels = pd.Series(0, index=df.index)
    labels[fwd_ret > threshold] = 1
    labels[fwd_ret < -threshold] = -1
    return labels

def find_best_indicator_combos(
    df: pd.DataFrame,
    indicators: List[str],
    forward_bars: int = 15,
    threshold: float = 0.001,
    max_combo_size: int = 5,
    top_n: int = 10,
    test_size_folds: int = 5,
) -> pd.DataFrame:
    """
    Find top indicator combinations that predict 15-minute trends.
    
    Strategy:
      1. Label each bar with 15-min forward trend (+1, 0, -1)
      2. Train Random Forest on all combos of indicators (1 to max_combo_size)
      3. Use time-series cross-validation to avoid lookahead bias
      4. Rank by F1-score (balanced precision/recall)
    
    Args:
        df: DataFrame with 1-minute bars and pre-computed indicators
        indicators: List of indicator column names to test
        forward_bars: Horizon for trend (15 = 15 minutes)
        threshold: Minimum % move to classify as trend
        max_combo_size: Test combos up to this size (1-5 typical)
        top_n: Return top N combos by score
        test_size_folds: Number of time-series CV folds
    
    Returns:
        DataFrame with columns: [combo, size, accuracy, precision, recall, f1_score]
    """
    # Label trends
    df['trend'] = label_15min_trend(df, forward_bars, threshold)
    
    # Drop rows with NaN indicators or no forward label
    valid = df.dropna(subset=indicators + ['trend'])
    if len(valid) < 100:
        raise ValueError("Not enough valid rows after dropping NaNs.")
    
    X = valid[indicators].values
    y = valid['trend'].values
    
    # Time-series cross-validation
    tscv = TimeSeriesSplit(n_splits=test_size_folds)
    
    results = []
    
    total_combos = sum(len(list(combinations(indicators, i))) for i in range(1, max_combo_size + 1))
    combo_counter = 0
    
    # Test all combos from size 1 to max_combo_size
    for combo_size in range(1, max_combo_size + 1):
        combo_list_for_size = list(combinations(indicators, combo_size))
        logger.info(f'Testing {len(combo_list_for_size)} combinations of size {combo_size}...')
        
        for combo in combo_list_for_size:
            combo_counter += 1
            if combo_counter % 100 == 0:
                logger.info(f'  Progress: {combo_counter}/{total_combos} combinations tested ({100*combo_counter/total_combos:.1f}%)')
            
            combo_list = list(combo)
            combo_idx = [indicators.index(c) for c in combo_list]
            
            # Cross-validation
            accs, precs, recs, f1s = [], [], [], []
            for train_idx, test_idx in tscv.split(X):
                X_train, X_test = X[train_idx][:, combo_idx], X[test_idx][:, combo_idx]
                y_train, y_test = y[train_idx], y[test_idx]
                
                # Filter out neutral labels for binary classification (optional)
                # Or keep 3-class if you want to predict neutral too
                # Here we keep 3-class for full picture
                
                clf = RandomForestClassifier(n_estimators=100, max_depth=5, random_state=42, n_jobs=-1)
                clf.fit(X_train, y_train)
                y_pred = clf.predict(X_test)
                
                accs.append(accuracy_score(y_test, y_pred))
                precs.append(precision_score(y_test, y_pred, average='macro', zero_division=0))
                recs.append(recall_score(y_test, y_pred, average='macro', zero_division=0))
                f1s.append(f1_score(y_test, y_pred, average='macro', zero_division=0))
            
            results.append({
                'combo': combo_list,
                'size': combo_size,
                'accuracy': np.mean(accs),
                'precision': np.mean(precs),
                'recall': np.mean(recs),
                'f1_score': np.mean(f1s),
            })
    
    # Rank by F1-score (balanced metric)
    results_df = pd.DataFrame(results).sort_values('f1_score', ascending=False).reset_index(drop=True)
    return results_df.head(top_n)

def main():
    # Example: load your 1-minute SPY data
    # df = pd.read_csv('spy_1min.csv', parse_dates=['timestamp'])
    # For demo, generate synthetic data
    np.random.seed(42)
    n = 10000
    df = pd.DataFrame({
        'timestamp': pd.date_range('2025-01-01', periods=n, freq='1min'),
        'open': 400 + np.cumsum(np.random.randn(n) * 0.1),
        'high': 400 + np.cumsum(np.random.randn(n) * 0.1) + np.random.rand(n) * 0.5,
        'low': 400 + np.cumsum(np.random.randn(n) * 0.1) - np.random.rand(n) * 0.5,
        'close': 400 + np.cumsum(np.random.randn(n) * 0.1),
        'volume': np.random.randint(1e6, 5e6, n),
    })
    
    # Compute indicators
    df = compute_indicators(df)
    
    # List of indicator columns
    indicators = [
        'sma_5', 'sma_10', 'sma_20', 'ema_5', 'ema_10', 'ema_20',
        'rsi_14', 'rsi_7', 'mom_5', 'mom_10', 'roc_10',
        'bb_upper', 'bb_lower', 'atr_14', 'obv', 'vwap',
        'high_low_ratio', 'close_open_ratio', 'macd', 'macd_signal', 'macd_hist',
    ]
    
    # Find best combos
    top_combos = find_best_indicator_combos(
        df=df,
        indicators=indicators,
        forward_bars=15,       # 15-minute horizon
        threshold=0.001,       # 0.1% move threshold
        max_combo_size=3,      # Test combos up to size 3 (increase for more combos)
        top_n=10,              # Return top 10
        test_size_folds=5,     # 5-fold time-series CV
    )
    
    print("Top indicator combinations for predicting 15-minute trends:\n")
    print(top_combos.to_string(index=False))
    print(f"\nBest combo: {top_combos.iloc[0]['combo']} (F1: {top_combos.iloc[0]['f1_score']:.3f})")


if __name__ == '__main__':
    main()