#!/usr/bin/env python3
"""Debug script: reproduce signal generation and inspect per-signal entry snapshot matching
"""
import sys
sys.path.insert(0, '/Users/nate/quant/thats_my_quantv1')
import pandas as pd
from pathlib import Path
from datetime import time as dt_time, timedelta
from backtester.indicators import compute_indicators

print('Loading SPY 1-sec...')
spy_1sec = pd.read_csv('/Users/nate/SPY_data/1sec/spy_1sec_2026-02-02.csv')
# ensure timestamp column name
if 'timestamp' in spy_1sec.columns:
    spy_1sec['timestamp'] = pd.to_datetime(spy_1sec['timestamp'])
    spy_1sec.set_index('timestamp', inplace=True)
elif 'time' in spy_1sec.columns:
    spy_1sec['timestamp'] = pd.to_datetime(spy_1sec['time'])
    spy_1sec.set_index('timestamp', inplace=True)
else:
    # fallback: use first column as datetime
    spy_1sec.iloc[:,0] = pd.to_datetime(spy_1sec.iloc[:,0])
    spy_1sec.set_index(spy_1sec.columns[0], inplace=True)

spy_1sec['time'] = spy_1sec.index.time
spy_1sec['in_trading_hours'] = (spy_1sec['time'] >= dt_time(10,0)) & (spy_1sec['time'] <= dt_time(15,30))
spy_1sec = spy_1sec[spy_1sec['in_trading_hours']].copy()
print(f"Ticks in trading hours: {len(spy_1sec)}")

# resample to 1-minute close for indicators
spy_1min = spy_1sec['price'].resample('1min').agg({'open':'first','high':'max','low':'min','close':'last','volume':'count'})
spy_1min = spy_1min.dropna()
print(f"Minute bars: {len(spy_1min)}")

# compute indicators
spy_1min = compute_indicators(spy_1min)
print('Indicator columns:', [c for c in spy_1min.columns if 'macd' in c or 'atr' in c or 'rsi' in c][:20])

# Load options snapshots for Feb 2
options_dir = Path('/Users/nate/Options_data/intraday')
all_snapshots = []
for d in sorted(options_dir.glob('*/2026-02-02')):
    time_str = d.parent.name
    f = d / f'SPY_options_20260202_{time_str}.csv'
    if f.exists():
        df = pd.read_csv(f)
        # snapshot_time in PST
        snapshot_time = pd.to_datetime(f'2026-02-02 {time_str[:2]}:{time_str[2:]}:00')
        df['snapshot_time'] = snapshot_time
        df['snapshot_dir'] = str(d)
        df['snapshot_name'] = f.name
        all_snapshots.append(df)

options_df = pd.concat(all_snapshots, ignore_index=True) if all_snapshots else pd.DataFrame()
print(f"Loaded options rows: {len(options_df)}, snapshots: {len(all_snapshots)}")

# Generate signals same as backtest: iterate snapshot times and use minute bars
snapshot_times = sorted(options_df['snapshot_time'].unique())
signals = []
for t in snapshot_times:
    # convert snapshot time (PST) to EST naive minute
    # in backtest, they localized PST then convert to NY; for debug we'll assume mapping minute->minute
    minute_time = pd.Timestamp(t)  # PST naive timestamp
    # find nearest minute in our spy_1min by matching hour/minute after converting PST->EST
    # Simplify: assume PST snapshot corresponds to EST = PST + 3 hours
    minute_time_est = (pd.Timestamp(t) + pd.Timedelta(hours=3)).floor('min')
    if minute_time_est not in spy_1min.index:
        # nearest
        idx = spy_1min.index.get_indexer([minute_time_est], method='nearest')[0]
        if idx == -1:
            continue
        minute_time_est = spy_1min.index[idx]
    row = spy_1min.loc[minute_time_est]
    if pd.isna(row['macd']) or pd.isna(row['atr_14']):
        continue
    # compute macd and atr change (using previous)
    prev_idx = spy_1min.index.get_loc(minute_time_est) - 1
    if prev_idx < 0:
        continue
    prev_row = spy_1min.iloc[prev_idx]
    macd_change = row['macd'] - prev_row['macd']
    atr_change = row['atr_14'] - prev_row['atr_14']
    if macd_change > 0 and atr_change > 0:
        signals.append({'time': minute_time_est, 'spy_price': row['close'], 'macd': row['macd'], 'atr': row['atr_14']})

print(f"Generated signals: {len(signals)}")

# For each signal, show how many entry snapshots within 10 minutes and ATM availability
print('\nPer-signal diagnostics:')
for s in signals:
    st = s['time']
    # convert back to PST naive for options lookup: EST -> PST = -3 hours
    st_pst = (pd.Timestamp(st) - pd.Timedelta(hours=3)).floor('min')
    window_end = st_pst + pd.Timedelta(minutes=10)
    candidate = options_df[(pd.to_datetime(options_df['snapshot_time']) >= st_pst) & (pd.to_datetime(options_df['snapshot_time']) <= window_end)]
    snapshot_count = candidate['snapshot_time'].nunique()
    # check ATM availability using closest snapshot (if any)
    atm_info = 'no_snap'
    if not candidate.empty:
        first_snap = candidate['snapshot_time'].min()
        snap_opts = candidate[candidate['snapshot_time'] == first_snap]
        # find closest strike to SPY price
        # need underlying price from spy_1sec at entry time
        spy_price = s['spy_price']
        calls = snap_opts[snap_opts['type'] == 'C'].copy()
        if not calls.empty:
            calls['strike_diff'] = abs(calls['strike'] - spy_price)
            calls = calls.sort_values('strike_diff')
            atm = calls.iloc[0]
            close = atm.get('close', float('nan'))
            iv = atm.get('implied_volatility', float('nan'))
            bid = atm.get('bid', 0)
            ask = atm.get('ask', 0)
            price_valid = (close > 0) or (bid > 0 and ask > 0)
            atm_info = f"snapshots={snapshot_count}, atm_strike={atm['strike']}, close={close}, iv={iv}, price_valid={price_valid}"
        else:
            atm_info = f"snapshots={snapshot_count}, no_calls"
    print(f"signal_time={st} | pst_lookup={st_pst} | {atm_info}")

print('\nDone debug.')
