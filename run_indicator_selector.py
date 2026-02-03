#!/usr/bin/env python
"""
Run indicator selector on the most recent SPY 1-minute data.
"""

import pandas as pd
import sys
import logging
from datetime import datetime

# Set up logging
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s [%(levelname)s] %(message)s',
    datefmt='%Y-%m-%d %H:%M:%S',
    handlers=[
        logging.FileHandler('/Users/nate/quant/thats_my_quantv1/1_month_data/indicator_selector.log'),
        logging.StreamHandler()
    ]
)
logger = logging.getLogger(__name__)

sys.path.insert(0, '/Users/nate/quant/thats_my_quantv1')
from backtester.indicator_selector import compute_indicators, find_best_indicator_combos

logger.info('='*80)
logger.info('Starting indicator selector analysis')
logger.info('='*80)

logger.info('Loading SPY 1-minute data...')
df = pd.read_csv('/Users/nate/quant/thats_my_quantv1/1_month_data/spy_1min_30days.csv', 
                 index_col=0, parse_dates=True)

# Standardize column names to lowercase
df.columns = df.columns.str.lower()
logger.info(f'✓ Loaded {len(df):,} rows')
logger.info(f'  Date range: {df.index[0]} to {df.index[-1]}')
logger.info(f'  Columns: {list(df.columns)}')

# Compute indicators
logger.info('\nComputing technical indicators...')
df = compute_indicators(df, close_col='close')
logger.info('✓ Indicators computed.')

# List of indicator columns
indicators = [
    'sma_5', 'sma_10', 'sma_20', 'ema_5', 'ema_10', 'ema_20',
    'rsi_14', 'rsi_7', 'mom_5', 'mom_10', 'roc_10',
    'bb_upper', 'bb_lower', 'atr_14', 'obv', 'vwap',
    'high_low_ratio', 'close_open_ratio', 'macd', 'macd_signal', 'macd_hist',
]

logger.info(f'\nTesting {len(indicators)} indicators...')
logger.info('Finding best indicator combinations for predicting 15-minute trends...')
logger.info('Note: This will test many combinations and may take 5-10 minutes...')
logger.info(f'Total combinations to test: {sum(len(list(__import__("itertools").combinations(indicators, i))) for i in range(1, 4))}')

# Find best combos
logger.info('\nStarting cross-validation and model training...')
start_time = datetime.now()

top_combos = find_best_indicator_combos(
    df=df,
    indicators=indicators,
    forward_bars=15,       # 15-minute horizon
    threshold=0.001,       # 0.1% move threshold
    max_combo_size=3,      # Test combos up to size 3
    top_n=10,              # Return top 10
    test_size_folds=5,     # 5-fold time-series CV
)

elapsed_time = (datetime.now() - start_time).total_seconds()
logger.info(f'✓ Analysis complete in {elapsed_time:.1f} seconds ({elapsed_time/60:.1f} minutes)')

logger.info('\n' + '='*80)
logger.info('Top indicator combinations for predicting 15-minute SPY trends:')
logger.info('='*80)
for idx, row in top_combos.iterrows():
    logger.info(f'{idx+1}. {row["combo"]} | F1: {row["f1_score"]:.4f} | Acc: {row["accuracy"]:.4f} | Size: {row["size"]}')

logger.info(f'\n🏆 Best combo: {top_combos.iloc[0]["combo"]}')
logger.info(f'   F1 Score: {top_combos.iloc[0]["f1_score"]:.4f}')
logger.info(f'   Accuracy: {top_combos.iloc[0]["accuracy"]:.4f}')
logger.info(f'   Precision: {top_combos.iloc[0]["precision"]:.4f}')
logger.info(f'   Recall: {top_combos.iloc[0]["recall"]:.4f}')

# Save results
output_file = '/Users/nate/quant/thats_my_quantv1/1_month_data/indicator_selection_results.csv'
top_combos.to_csv(output_file, index=False)
logger.info(f'\n✅ Results saved to {output_file}')
logger.info('='*80)
logger.info('Analysis complete!')
logger.info('='*80)
