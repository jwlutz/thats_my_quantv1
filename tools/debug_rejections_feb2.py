#!/usr/bin/env python3
"""Debug why signals didn't result in executed trades for Feb 2, 2026.
Generates signals using the canonical method (macd_signal + atr_14), then
for each signal records why it would be rejected or accepted.

Outputs a CSV: tools/debug_rejections_feb2_results.csv
"""
import sys
sys.path.insert(0, '/Users/nate/quant/thats_my_quantv1')
import pandas as pd
import numpy as np
from datetime import time as dt_time, timedelta
from backtester.indicators import compute_indicators
from backtest_with_stops import load_options_data_before, find_atm_option

OUT_CSV = '/Users/nate/quant/thats_my_quantv1/tools/debug_rejections_feb2_results.csv'

# Load SPY 1-second and prepare minute bars
spy_1sec = pd.read_csv('/Users/nate/SPY_data/1sec/spy_1sec_2026-02-02.csv')
if 'timestamp' in spy_1sec.columns:
    spy_1sec['timestamp'] = pd.to_datetime(spy_1sec['timestamp'])
    spy_1sec.set_index('timestamp', inplace=True)
else:
    spy_1sec.iloc[:,0] = pd.to_datetime(spy_1sec.iloc[:,0])
    spy_1sec.set_index(spy_1sec.columns[0], inplace=True)
spy_1sec['time'] = spy_1sec.index.time
spy_1sec = spy_1sec[(spy_1sec['time'] >= dt_time(10,0)) & (spy_1sec['time'] <= dt_time(15,30))].copy()

spy_1min = spy_1sec['price'].resample('1min').agg({'open':'first','high':'max','low':'min','close':'last','volume':'count'}).dropna()
spy_1min = compute_indicators(spy_1min)

# Generate canonical signals
spy_1min['macd_signal_change'] = spy_1min['macd_signal'].diff()
spy_1min['atr_change'] = spy_1min['atr_14'].diff()
spy_1min['signal'] = 0
spy_1min.loc[(spy_1min['macd_signal_change'] > 0) & (spy_1min['atr_change'] > 0), 'signal'] = 1
spy_1min.loc[(spy_1min['macd_signal_change'] < 0) & (spy_1min['atr_change'] > 0), 'signal'] = -1
signals = spy_1min[spy_1min['signal'] != 0].copy()

rows = []
for entry_signal_time, row in signals.iterrows():
    entry_signal_time_est = pd.Timestamp(entry_signal_time).tz_localize('America/New_York')
    direction = int(row['signal'])
    option_type = 'C' if direction == 1 else 'P'
    underlying_price = row['close']

    # Default reason
    reason = None
    details = {}

    # 1) snapshot at or before
    entry_options, snapshot_str, snapshot_ts = load_options_data_before(entry_signal_time_est, symbol='SPY', max_delay_minutes=10)
    if entry_options is None:
        reason = 'no_snapshot'
        rows.append({'signal_time':entry_signal_time, 'direction':direction, 'underlying':underlying_price, 'reason':reason})
        continue
    # convert snapshot ts to EST naive
    snapshot_ts_est = pd.Timestamp(snapshot_ts).tz_convert('America/New_York').tz_localize(None)

    # 2) find ATM with strict min bid 0.10
    entry_price_010, strike_010, strikes_otm_010 = find_atm_option(entry_options, underlying_price, option_type, max_strikes_otm=2, min_price=0.10)
    # 3) find ATM with relaxed min bid 0.01
    entry_price_001, strike_001, strikes_otm_001 = find_atm_option(entry_options, underlying_price, option_type, max_strikes_otm=2, min_price=0.01)

    details['snapshot_str'] = snapshot_str
    details['snapshot_ts_est'] = snapshot_ts_est
    details['strike_010'] = strike_010
    details['bid_010'] = entry_price_010
    details['strike_001'] = strike_001
    details['bid_001'] = entry_price_001
    details['strikes_otm_010'] = strikes_otm_010
    details['strikes_otm_001'] = strikes_otm_001

    if entry_price_010 is None:
        # rejected at min bid 0.10 - record reason but check other causes too
        reason = 'rejected_by_min_bid_0.10'
    else:
        reason = 'passed_min_bid_0.10'

    # 4) check IV availability on the chosen relaxed (001) option if exists
    iv = None
    chosen_strike = strike_001 if strike_001 is not None else strike_010
    if chosen_strike is not None:
        opt_rows = entry_options[(entry_options['strike'] == chosen_strike) & (entry_options['type'] == option_type)]
        if not opt_rows.empty:
            iv = opt_rows.iloc[0].get('implied_volatility', np.nan)
            details['iv'] = iv
            details['opt_close'] = opt_rows.iloc[0].get('close', np.nan)
            details['opt_bid'] = opt_rows.iloc[0].get('bid', np.nan)
            details['opt_ask'] = opt_rows.iloc[0].get('ask', np.nan)
        else:
            details['iv'] = np.nan
    else:
        details['iv'] = np.nan

    if pd.isna(details['iv']) or (details['iv'] is not None and details['iv'] <= 0):
        reason = 'missing_or_invalid_iv'

    # 5) check if there are future SPY ticks after snapshot to simulate trade
    entry_time = snapshot_ts_est
    future_ticks = spy_1sec[spy_1sec.index > entry_time]
    details['future_ticks'] = len(future_ticks)
    if len(future_ticks) == 0:
        reason = 'no_future_ticks'

    # 6) if passed min bid & has iv & has future ticks then mark as "would_trade"
    if entry_price_010 is not None and (not pd.isna(details['iv'])) and len(future_ticks) > 0:
        reason = 'would_trade'

    record = {
        'signal_time': entry_signal_time,
        'direction': direction,
        'underlying': underlying_price,
        'snapshot_str': details.get('snapshot_str'),
        'snapshot_ts_est': details.get('snapshot_ts_est'),
        'strike_010': details.get('strike_010'),
        'bid_010': details.get('bid_010'),
        'strike_001': details.get('strike_001'),
        'bid_001': details.get('bid_001'),
        'iv': details.get('iv'),
        'future_ticks': details.get('future_ticks'),
        'strikes_otm_010': details.get('strikes_otm_010'),
        'strikes_otm_001': details.get('strikes_otm_001'),
        'reason': reason
    }
    rows.append(record)

# Save results
df = pd.DataFrame(rows)
df.to_csv(OUT_CSV, index=False)
print(f"Wrote {len(df)} rows to {OUT_CSV}")
print('\nSummary by reason:')
print(df['reason'].value_counts())
print('\nSample rows:')
print(df.head(20))
