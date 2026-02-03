#!/usr/bin/env python3
"""List ATM option prices for SPY snapshots on 2026-02-02."""
import pandas as pd
from pathlib import Path
from datetime import time as dt_time

options_dir = Path('/Users/nate/Options_data/intraday')
spy_file = '/Users/nate/SPY_data/1sec/spy_1sec_2026-02-02.csv'

spy = pd.read_csv(spy_file)
if 'timestamp' in spy.columns:
    spy['timestamp'] = pd.to_datetime(spy['timestamp'])
    spy.set_index('timestamp', inplace=True)
else:
    spy.iloc[:,0] = pd.to_datetime(spy.iloc[:,0])
    spy.set_index(spy.columns[0], inplace=True)

# Filter trading hours
spy['time'] = spy.index.time
spy = spy[(spy['time'] >= dt_time(10,0)) & (spy['time'] <= dt_time(15,30))].copy()

snapshots = []
for d in sorted(options_dir.glob('*/2026-02-02')):
    time_str = d.parent.name
    f = d / f'SPY_options_20260202_{time_str}.csv'
    if not f.exists():
        continue
    df = pd.read_csv(f)
    # snapshot time in PST
    snapshot_pst = pd.to_datetime(f'2026-02-02 {time_str[:2]}:{time_str[2:]}:00')
    snapshot_est = (snapshot_pst + pd.Timedelta(hours=3)).floor('min')
    snapshots.append((snapshot_pst, snapshot_est, df))

print(f"Found {len(snapshots)} snapshots for Feb 2")

rows = []
count_bid_below_10c = 0
for snapshot_pst, snapshot_est, df in snapshots:
    # underlying: last SPY price at or before snapshot_est
    spy_before = spy[spy.index <= snapshot_est]
    if spy_before.empty:
        underlying = None
    else:
        underlying = spy_before.iloc[-1]['price']
    # choose ATM call
    calls = df[df['type'] == 'C'].copy()
    if calls.empty or underlying is None:
        rows.append((snapshot_pst, snapshot_est, underlying, None))
        continue
    calls['strike_diff'] = abs(calls['strike'] - underlying)
    calls = calls.sort_values('strike_diff')
    atm = calls.iloc[0]
    bid = atm.get('bid', 0)
    ask = atm.get('ask', 0)
    close = atm.get('close', 0)
    iv = atm.get('implied_volatility', None)
    rows.append((snapshot_pst, snapshot_est, underlying, atm['strike'], bid, ask, close, iv))
    if pd.notna(bid) and bid < 0.10:
        count_bid_below_10c += 1

# Print table header
print('\nSnapshot (PST)  Snapshot (EST)  Underlying  ATM_strike  bid   ask   close   iv')
for r in rows:
    if len(r) == 4:
        print(f"{r[0]}  {r[1]}  {r[2]}  NO_ATM_DATA")
    else:
        pst, est, underlying, strike, bid, ask, close, iv = r
        print(f"{pst}  {est}  {underlying:.2f}  {strike:.1f}  {bid:.3f}  {ask:.3f}  {close:.3f}  {iv}")

print(f"\nSnapshots with ATM bid < $0.10: {count_bid_below_10c} / {len(rows)}")
