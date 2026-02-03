#!/usr/bin/env python3
"""Run a permissive variant of backtest_with_stops for Feb 2.
This wrapper temporarily forces min_price=0.01 when finding ATM options.
"""
import sys
sys.path.insert(0, '/Users/nate/quant/thats_my_quantv1')
import backtest_with_stops as bws

# Monkey-patch find_atm_option to force min_price=0.01
_orig_find = bws.find_atm_option

def _wrapped_find(options_df, current_price, option_type, max_strikes_otm=2, min_price=0.01):
    # Force min_price to a permissive 0.01
    return _orig_find(options_df, current_price, option_type, max_strikes_otm=max_strikes_otm, min_price=0.01)

bws.find_atm_option = _wrapped_find

# Wrap load_options_data_before to print columns for the first few calls for debugging
_orig_load = bws.load_options_data_before
_load_count = {'n': 0}
def _wrapped_load(timestamp, symbol='SPY', max_delay_minutes=10):
    df, s, ts = _orig_load(timestamp, symbol=symbol, max_delay_minutes=max_delay_minutes)
    if _load_count['n'] < 3:
        print(f"DEBUG: load_options_data_before called for {timestamp} -> snapshot {s}, cols={None if df is None else df.columns.tolist()}")
    _load_count['n'] += 1
    return df, s, ts

bws.load_options_data_before = _wrapped_load

# Run backtest (it will print output and save results)
import os
from datetime import time as dt_time

# If we have a 1-second SPY file for 2026-02-02, build a 1-minute bars CSV to use
sec_path = '/Users/nate/SPY_data/1sec/spy_1sec_2026-02-02.csv'
minute_out = '/Users/nate/quant/thats_my_quantv1/1_month_data/spy_1min_feb02.csv'
if os.path.exists(sec_path):
    import pandas as pd
    s = pd.read_csv(sec_path)
    # try detect timestamp/price columns
    if 'timestamp' in s.columns:
        s['timestamp'] = pd.to_datetime(s['timestamp'])
        s.set_index('timestamp', inplace=True)
        price_col = 'price' if 'price' in s.columns else s.columns[0]
    else:
        s.iloc[:,0] = pd.to_datetime(s.iloc[:,0])
        s.set_index(s.columns[0], inplace=True)
        price_col = 'price' if 'price' in s.columns else s.columns[1]

    # build 1-minute OHLC
    ohlc = s[price_col].resample('1min').ohlc()
    ohlc['volume'] = s[price_col].resample('1min').count()
    ohlc.to_csv(minute_out)
    spy_path_to_use = minute_out
else:
    spy_path_to_use = None

bws.backtest_with_stops(
                       spy_data_path=spy_path_to_use,
                       output_path='/Users/nate/quant/thats_my_quantv1/tools/permissive_backtest_feb2.csv',
                       symbol='SPY',
                       profit_target_pct=30.0,  # use 30% as in greeks backtest earlier
                       stop_loss_pct=5.0,
                       max_hold_minutes=15,
                       check_interval_minutes=5,
                       max_delay_minutes=10)
print('\nPermissive backtest finished. Results saved to tools/permissive_backtest_feb2.csv')
