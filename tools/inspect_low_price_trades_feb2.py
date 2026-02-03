#!/usr/bin/env python3
"""Inspect low-entry-price trades from the Greeks backtest for Feb 2.
- Reads: 1_month_data/backtest_feb2_greeks.csv
- Filters trades with entry_price < threshold (default $0.50)
- Looks up the snapshot used (at or before entry_time) and extracts the option row matching strike and price
- Outputs: tools/low_price_trades_feb2.csv
"""
import sys
sys.path.insert(0, '/Users/nate/quant/thats_my_quantv1')
import pandas as pd
import numpy as np
from backtest_with_stops import load_options_data_before
from datetime import timezone, timedelta

IN = '/Users/nate/quant/thats_my_quantv1/1_month_data/backtest_feb2_greeks.csv'
OUT = '/Users/nate/quant/thats_my_quantv1/tools/low_price_trades_feb2.csv'
THRESH = 0.50

print('Reading backtest trades from', IN)
df = pd.read_csv(IN, parse_dates=['entry_time','exit_time'])
low = df[df['entry_price'] < THRESH].copy()
print(f'Found {len(low)} trades with entry_price < ${THRESH:.2f}')

rows = []
for idx, t in low.iterrows():
    entry_time = t['entry_time']
    # Localize to EST for snapshot lookup
    entry_ts = pd.Timestamp(entry_time)
    if entry_ts.tzinfo is None:
        # assume EST
        import pytz
        est = pytz.timezone('America/New_York')
        entry_ts = est.localize(entry_ts)

    # Load snapshot at-or-before entry
    opts, snap_str, snap_ts = load_options_data_before(entry_ts, symbol='SPY', max_delay_minutes=10)
    found = False
    details = {}
    if opts is not None:
        # normalize columns
        opts.columns = opts.columns.str.strip().str.lower()
        # try matching by strike and price proximity
        candidates = opts[opts['strike'] == t['strike']]
        if not candidates.empty:
            # match on bid ~= entry_price or close ~= entry_price
            entry_p = t['entry_price']
            # coerce numeric
            candidates['bid'] = pd.to_numeric(candidates['bid'], errors='coerce')
            candidates['close'] = pd.to_numeric(candidates['close'], errors='coerce')
            # find row where bid or close is within small tolerance
            tol = max(0.01, entry_p * 0.2)
            cand = candidates[(candidates['bid'].notna() & (candidates['bid'].between(entry_p - tol, entry_p + tol))) |
                              (candidates['close'].notna() & (candidates['close'].between(entry_p - tol, entry_p + tol)))]
            if cand.empty:
                # fallback: pick nearest by absolute difference to entry_price
                candidates['diff'] = (candidates['bid'].fillna(candidates['close']) - entry_p).abs()
                cand = candidates.sort_values('diff').head(1)
            if not cand.empty:
                r = cand.iloc[0]
                details = {
                    'snapshot_str': snap_str,
                    'snapshot_ts': snap_ts,
                    'opt_symbol': r.get('symbol', np.nan),
                    'opt_date': r.get('date', np.nan),
                    'opt_expiration': r.get('expiration', np.nan),
                    'opt_type': r.get('type', np.nan),
                    'opt_bid': r.get('bid', np.nan),
                    'opt_ask': r.get('ask', np.nan),
                    'opt_close': r.get('close', np.nan),
                    'opt_iv': r.get('implied_volatility', np.nan)
                }
                found = True
    if not found:
        details = {'snapshot_str': snap_str, 'snapshot_ts': snap_ts, 'opt_symbol': np.nan, 'opt_type': np.nan, 'opt_bid': np.nan, 'opt_ask': np.nan, 'opt_close': np.nan, 'opt_iv': np.nan}

    out = {
        'entry_time': t['entry_time'],
        'strike': t['strike'],
        'entry_price': t['entry_price'],
        'entry_spy': t.get('entry_spy', np.nan),
        'exit_time': t['exit_time'],
        'exit_price': t['exit_price'],
        'pnl': t['pnl'],
        'pnl_pct': t['pnl_pct'],
        'exit_reason': t['exit_reason'],
    }
    out.update(details)
    rows.append(out)

outdf = pd.DataFrame(rows)
outdf.to_csv(OUT, index=False)
print('Wrote', len(outdf), 'rows to', OUT)
print('\nSample rows:')
print(outdf.head(20).to_string())
