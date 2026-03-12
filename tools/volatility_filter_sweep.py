#!/usr/bin/env python3
"""
Volatility Filter Sweep — Hard σ Ceiling Backtest
==================================================
Tests how a HARD volatility cap (no EMA override) would have affected
historical P&L across all available paper-trading days.

Data sources:
  Mar 9–10:  signals CSV has volatility_bp directly
  Feb 24–27, Mar 2:  reconstruct rolling 300s σ from 1-sec SPY bars

Outputs per-threshold table: trades_allowed, trades_blocked, net_pnl_allowed,
net_pnl_blocked, win_rate, profit_factor, etc.
"""

import pandas as pd
import numpy as np
from pathlib import Path
from datetime import timedelta
import sys

BASE = Path(__file__).resolve().parent.parent

# ─── Configuration ───────────────────────────────────────────────────────────
VOLATILITY_LOOKBACK = 300   # 5 minutes of 1-sec bars  (matches paper_trader.py)
THRESHOLDS = np.arange(0.35, 0.80, 0.05)  # hard ceiling sweep

# ─── Data Paths ──────────────────────────────────────────────────────────────

# Days where signals CSV has volatility_bp directly
SIGNAL_DAYS = {
    '2026-03-09': {
        'trades': BASE / 'pi_logs/2026-03-09/trades_2026-03-09.csv',
        'signals': BASE / 'pi_logs/2026-03-09/signals_2026-03-09.csv',
    },
    '2026-03-10': {
        'trades': BASE / 'pi_logs/2026-03-10/trades_2026-03-10.csv',
        'signals': BASE / 'pi_logs/2026-03-10/signals_2026-03-10.csv',
    },
}

# Days where we reconstruct volatility from 1-sec bars
RECONSTRUCT_DAYS = {
    '2026-02-24': {
        'trades': BASE / 'paper_trading_logs/trades_2026-02-24.csv',
        'bars':   BASE / '1_month_data/spy_1sec_feb24.csv',
    },
    '2026-02-25': {
        'trades': BASE / 'paper_trading_logs/trades_2026-02-25.csv',
        'bars':   BASE / '1_month_data/spy_1sec_feb25.csv',
    },
    '2026-02-26': {
        'trades': BASE / 'paper_trading_logs/trades_2026-02-26.csv',
        'bars':   BASE / '1_month_data/spy_1sec_feb26.csv',
    },
    '2026-02-27': {
        'trades': BASE / 'paper_trading_logs/trades_2026-02-27.csv',
        'bars':   BASE / '1_month_data/spy_1sec_feb27.csv',
    },
    '2026-03-02': {
        'trades': BASE / 'paper_trading_logs/trades_2026-03-02.csv',
        'bars':   BASE / '1_month_data/spy_1sec_mar02.csv',
    },
}


# ─── Helpers ─────────────────────────────────────────────────────────────────

def compute_rolling_volatility(bars_path: Path) -> pd.Series:
    """
    From 1-sec OHLCV bars, compute rolling 300-second σ in basis points.
    Returns a Series indexed by UTC-naive timestamps (pandas parse_dates
    with offset strings like '09:30:00-05:00' auto-converts to UTC).
    
    Formula (matches paper_trader.py):
        log_ret = diff(log(close)) over last 300 bars
        volatility_bp = std(log_ret) * 1e4
    """
    df = pd.read_csv(bars_path, parse_dates=['Datetime'])
    df = df.sort_values('Datetime').reset_index(drop=True)
    
    closes = df['Close'].values.astype(float)
    times = df['Datetime'].values  # UTC-naive datetime64 (offset already applied)
    
    # Pre-compute log returns
    log_prices = np.log(closes)
    log_ret_all = np.diff(log_prices)  # length N-1
    
    # Rolling std over VOLATILITY_LOOKBACK-1 log returns
    # (300 closes → 299 log returns)
    vol_bp = np.full(len(df), np.nan)
    window = VOLATILITY_LOOKBACK - 1  # 299 log returns for 300 closes
    
    for i in range(window, len(log_ret_all)):
        chunk = log_ret_all[i - window + 1:i + 1]
        finite = chunk[np.isfinite(chunk)]
        if len(finite) > 10:
            vol_bp[i + 1] = np.std(finite) * 1e4
    
    # Build result series — index is UTC-naive
    result = pd.Series(vol_bp, index=pd.DatetimeIndex(times))
    return result


def match_trades_to_volatility_from_signals(trades_path: Path,
                                             signals_path: Path,
                                             date_str: str) -> pd.DataFrame:
    """
    For Mar 9-10: match each trade's entry_time to the closest signal
    to get volatility_bp. Both use Pacific time HH:MM:SS format.
    """
    trades = pd.read_csv(trades_path)
    signals = pd.read_csv(signals_path)
    
    if 'volatility_bp' not in signals.columns:
        print(f"  WARNING: {signals_path.name} has no volatility_bp column!")
        return pd.DataFrame()
    
    # Parse times (both are Pacific HH:MM:SS)
    signals['ts'] = pd.to_datetime(date_str + ' ' + signals['time'].astype(str))
    
    # Only keep ENTRY signals (those that fired a trade)
    # Actually, signals log ALL ticks. We match by nearest time.
    sig_times = signals['ts'].values
    sig_vol = signals['volatility_bp'].values.astype(float)
    
    # For each trade, find nearest signal within ±5 sec of entry_time
    vols = []
    for _, row in trades.iterrows():
        entry_str = row['entry_time']
        entry_ts = pd.Timestamp(date_str + ' ' + str(entry_str))
        
        diffs = np.abs((sig_times - np.datetime64(entry_ts)) / np.timedelta64(1, 's'))
        idx = np.argmin(diffs)
        min_diff = diffs[idx]
        
        if min_diff <= 5.0:
            vols.append(sig_vol[idx])
        else:
            # Try ±10 sec
            if min_diff <= 10.0:
                vols.append(sig_vol[idx])
            else:
                vols.append(np.nan)
    
    trades['volatility_bp'] = vols
    trades['date'] = date_str
    return trades


def match_trades_to_volatility_from_bars(trades_path: Path,
                                          bars_path: Path,
                                          date_str: str) -> pd.DataFrame:
    """
    For Feb 24-27, Mar 2: reconstruct rolling σ from 1-sec bars,
    then match each trade's entry_time to the σ at that moment.
    
    Trade times are Pacific (HH:MM:SS).
    Bar times, after parse_dates on offset strings, become UTC-naive.
    Pacific → UTC = +8h (PST) or +7h (PDT).
    Feb/Mar 2026 is PST, so +8h.
    """
    trades = pd.read_csv(trades_path)
    
    if trades.empty:
        return pd.DataFrame()
    
    print(f"  Computing rolling 300s σ from {bars_path.name}...")
    vol_series = compute_rolling_volatility(bars_path)
    
    vol_vals = vol_series.values
    vol_timestamps = vol_series.index.values  # UTC-naive datetime64
    
    # Trade entry times are Pacific: "07:08:19" → UTC = +8h (PST in Feb/Mar)
    vols = []
    for _, row in trades.iterrows():
        entry_str = str(row['entry_time'])
        # Parse as Pacific, convert to UTC (+8h for PST)
        pt = pd.Timestamp(date_str + ' ' + entry_str)
        utc = pt + timedelta(hours=8)  # Pacific Standard Time → UTC
        
        # Find nearest bar
        diffs = np.abs((vol_timestamps - np.datetime64(utc)) / np.timedelta64(1, 's'))
        idx = np.argmin(diffs)
        min_diff = diffs[idx]
        
        if min_diff <= 5.0:
            vols.append(vol_vals[idx])
        else:
            vols.append(np.nan)
    
    trades['volatility_bp'] = vols
    trades['date'] = date_str
    return trades


def sweep_threshold(all_trades: pd.DataFrame, threshold: float) -> dict:
    """Apply a hard σ ceiling and compute stats for trades that pass."""
    # Trades with σ ≤ threshold are ALLOWED; σ > threshold are BLOCKED
    has_vol = all_trades.dropna(subset=['volatility_bp'])
    
    allowed = has_vol[has_vol['volatility_bp'] <= threshold]
    blocked = has_vol[has_vol['volatility_bp'] > threshold]
    
    total = len(has_vol)
    n_allowed = len(allowed)
    n_blocked = len(blocked)
    
    pnl_allowed = allowed['net_pnl'].sum() if n_allowed > 0 else 0.0
    pnl_blocked = blocked['net_pnl'].sum() if n_blocked > 0 else 0.0
    
    wins_allowed = (allowed['net_pnl'] > 0).sum() if n_allowed > 0 else 0
    wr_allowed = wins_allowed / n_allowed * 100 if n_allowed > 0 else 0.0
    
    gross_wins = allowed.loc[allowed['net_pnl'] > 0, 'net_pnl'].sum() if n_allowed > 0 else 0.0
    gross_losses = abs(allowed.loc[allowed['net_pnl'] < 0, 'net_pnl'].sum()) if n_allowed > 0 else 0.001
    pf = gross_wins / gross_losses if gross_losses > 0.001 else float('inf')
    
    avg_win = allowed.loc[allowed['net_pnl'] > 0, 'net_pnl'].mean() if wins_allowed > 0 else 0.0
    losses_allowed = n_allowed - wins_allowed
    avg_loss = allowed.loc[allowed['net_pnl'] < 0, 'net_pnl'].mean() if losses_allowed > 0 else 0.0
    
    return {
        'threshold': threshold,
        'total_with_vol': total,
        'allowed': n_allowed,
        'blocked': n_blocked,
        'pct_blocked': n_blocked / total * 100 if total > 0 else 0,
        'pnl_allowed': pnl_allowed,
        'pnl_blocked': pnl_blocked,
        'pnl_no_filter': pnl_allowed + pnl_blocked,
        'pnl_improvement': -pnl_blocked,  # money saved by blocking
        'win_rate': wr_allowed,
        'profit_factor': pf,
        'avg_win': avg_win,
        'avg_loss': avg_loss,
    }


def sweep_threshold_per_day(all_trades: pd.DataFrame, threshold: float) -> list:
    """Same as sweep_threshold but per day."""
    results = []
    for date, group in all_trades.groupby('date'):
        r = sweep_threshold(group, threshold)
        r['date'] = date
        results.append(r)
    return results


# ─── Main ────────────────────────────────────────────────────────────────────

def main():
    all_frames = []
    
    # --- Days with signals CSV (Mar 9-10) ---
    for date_str, paths in sorted(SIGNAL_DAYS.items()):
        print(f"\n{'='*60}")
        print(f"Processing {date_str} (signals CSV has volatility_bp)")
        print(f"{'='*60}")
        
        if not paths['trades'].exists():
            print(f"  SKIP: {paths['trades']} not found")
            continue
        if not paths['signals'].exists():
            print(f"  SKIP: {paths['signals']} not found")
            continue
        
        df = match_trades_to_volatility_from_signals(
            paths['trades'], paths['signals'], date_str)
        
        if not df.empty:
            matched = df['volatility_bp'].notna().sum()
            print(f"  Trades: {len(df)}, matched vol: {matched}")
            if matched > 0:
                print(f"  Vol range: {df['volatility_bp'].min():.3f} – {df['volatility_bp'].max():.3f} bp")
            all_frames.append(df)
    
    # --- Days with 1-sec bars (Feb 24-27, Mar 2) ---
    for date_str, paths in sorted(RECONSTRUCT_DAYS.items()):
        print(f"\n{'='*60}")
        print(f"Processing {date_str} (reconstructing σ from 1-sec bars)")
        print(f"{'='*60}")
        
        if not paths['trades'].exists():
            print(f"  SKIP: {paths['trades']} not found")
            continue
        if not paths['bars'].exists():
            print(f"  SKIP: {paths['bars']} not found")
            continue
        
        df = match_trades_to_volatility_from_bars(
            paths['trades'], paths['bars'], date_str)
        
        if not df.empty:
            matched = df['volatility_bp'].notna().sum()
            print(f"  Trades: {len(df)}, matched vol: {matched}")
            if matched > 0:
                print(f"  Vol range: {df['volatility_bp'].min():.3f} – {df['volatility_bp'].max():.3f} bp")
            all_frames.append(df)
    
    if not all_frames:
        print("\nNo data found!")
        return
    
    # Combine all trades
    # Need to align columns — different schemas between old/new trades CSVs
    # Common essential columns: entry_time, net_pnl, date, volatility_bp, direction
    combined_rows = []
    for df in all_frames:
        for _, row in df.iterrows():
            combined_rows.append({
                'date': row['date'],
                'entry_time': row['entry_time'],
                'direction': row.get('direction', ''),
                'net_pnl': float(row['net_pnl']),
                'gross_pnl': float(row.get('gross_pnl', row['net_pnl'])),
                'hold_seconds': float(row.get('hold_seconds', 0)),
                'volatility_bp': row['volatility_bp'],
                'exit_reason': row.get('exit_reason', ''),
            })
    
    all_trades = pd.DataFrame(combined_rows)
    
    has_vol = all_trades.dropna(subset=['volatility_bp'])
    no_vol = all_trades[all_trades['volatility_bp'].isna()]
    
    print(f"\n{'='*60}")
    print(f"COMBINED DATASET")
    print(f"{'='*60}")
    print(f"Total trades: {len(all_trades)}")
    print(f"With volatility data: {len(has_vol)}")
    print(f"Missing volatility: {len(no_vol)}")
    print(f"Date range: {all_trades['date'].min()} – {all_trades['date'].max()}")
    print(f"Total net P&L (all): ${all_trades['net_pnl'].sum():,.2f}")
    print(f"Total net P&L (with vol): ${has_vol['net_pnl'].sum():,.2f}")
    
    # --- Volatility distribution ---
    print(f"\n{'─'*60}")
    print("VOLATILITY DISTRIBUTION (all trades with vol data)")
    print(f"{'─'*60}")
    vols = has_vol['volatility_bp']
    for pct in [10, 25, 50, 75, 90, 95]:
        print(f"  P{pct:2d}: {vols.quantile(pct/100):.3f} bp")
    print(f"  Mean: {vols.mean():.3f} bp")
    print(f"  Std:  {vols.std():.3f} bp")
    
    # --- Per-day summary (no filter) ---
    print(f"\n{'─'*60}")
    print("PER-DAY SUMMARY (no filter)")
    print(f"{'─'*60}")
    print(f"{'Date':<12} {'Trades':>6} {'WR':>6} {'Net P&L':>10} {'Med σ':>7} {'Mean σ':>7}")
    for date, grp in has_vol.groupby('date'):
        n = len(grp)
        wr = (grp['net_pnl'] > 0).sum() / n * 100
        pnl = grp['net_pnl'].sum()
        med_v = grp['volatility_bp'].median()
        mean_v = grp['volatility_bp'].mean()
        print(f"{date:<12} {n:>6} {wr:>5.1f}% ${pnl:>9,.2f} {med_v:>6.3f} {mean_v:>6.3f}")
    
    # --- Threshold sweep (aggregate) ---
    print(f"\n{'='*60}")
    print("HARD σ CEILING SWEEP (aggregate across all days)")
    print(f"{'='*60}")
    header = (f"{'σ cap':>6} {'Allow':>5} {'Block':>5} {'%Blk':>5} "
              f"{'P&L Allow':>10} {'P&L Block':>10} {'Saved':>8} "
              f"{'WR':>6} {'PF':>6}")
    print(header)
    print('─' * len(header))
    
    results = []
    for t in THRESHOLDS:
        r = sweep_threshold(has_vol, t)
        results.append(r)
        pf_str = f"{r['profit_factor']:.2f}" if r['profit_factor'] < 100 else "∞"
        print(f"{r['threshold']:>5.2f}  {r['allowed']:>5} {r['blocked']:>5} "
              f"{r['pct_blocked']:>4.0f}% "
              f"${r['pnl_allowed']:>9,.2f} ${r['pnl_blocked']:>9,.2f} "
              f"${r['pnl_improvement']:>7,.2f} "
              f"{r['win_rate']:>5.1f}% {pf_str:>6}")
    
    # Show no-filter baseline
    baseline = sweep_threshold(has_vol, 999.0)
    print(f"{'none':>6} {baseline['allowed']:>5} {baseline['blocked']:>5} "
          f"{baseline['pct_blocked']:>4.0f}% "
          f"${baseline['pnl_allowed']:>9,.2f} ${baseline['pnl_blocked']:>9,.2f} "
          f"${baseline['pnl_improvement']:>7,.2f} "
          f"{baseline['win_rate']:>5.1f}% "
          f"{baseline['profit_factor']:.2f}")
    
    # --- Per-day breakdown at key thresholds ---
    key_thresholds = [0.45, 0.50, 0.55, 0.60, 0.65]
    for t in key_thresholds:
        print(f"\n{'─'*60}")
        print(f"PER-DAY BREAKDOWN at σ ≤ {t:.2f} bp")
        print(f"{'─'*60}")
        print(f"{'Date':<12} {'Allow':>5} {'Block':>5} {'P&L Allow':>10} {'P&L Block':>10} "
              f"{'WR':>6} {'PF':>6}")
        
        day_results = sweep_threshold_per_day(has_vol, t)
        for dr in sorted(day_results, key=lambda x: x['date']):
            pf_str = f"{dr['profit_factor']:.2f}" if dr['profit_factor'] < 100 else "∞"
            print(f"{dr['date']:<12} {dr['allowed']:>5} {dr['blocked']:>5} "
                  f"${dr['pnl_allowed']:>9,.2f} ${dr['pnl_blocked']:>9,.2f} "
                  f"{dr['win_rate']:>5.1f}% {pf_str:>6}")
    
    # --- Time-of-day × volatility analysis ---
    print(f"\n{'='*60}")
    print("TIME-OF-DAY × VOLATILITY (using 0.55 bp as reference)")
    print(f"{'='*60}")
    
    # Parse entry times to hours (Pacific)
    has_vol = has_vol.copy()
    def parse_hour(t):
        try:
            parts = str(t).split(':')
            return int(parts[0]) + int(parts[1]) / 60.0
        except:
            return np.nan
    
    has_vol['hour'] = has_vol['entry_time'].apply(parse_hour)
    has_vol['morning'] = has_vol['hour'] < 9.5  # before 9:30 AM PT
    has_vol['high_vol'] = has_vol['volatility_bp'] > 0.55
    
    for period, mask in [('Morning (<9:30 PT)', has_vol['morning']),
                          ('Afternoon (≥9:30 PT)', ~has_vol['morning'])]:
        sub = has_vol[mask]
        if sub.empty:
            continue
        low = sub[~sub['high_vol']]
        high = sub[sub['high_vol']]
        
        print(f"\n  {period}:")
        print(f"    Low σ (≤0.55):  {len(low):>3} trades, "
              f"${low['net_pnl'].sum():>8,.2f}, "
              f"WR {(low['net_pnl']>0).sum()/max(1,len(low))*100:.1f}%")
        print(f"    High σ (>0.55): {len(high):>3} trades, "
              f"${high['net_pnl'].sum():>8,.2f}, "
              f"WR {(high['net_pnl']>0).sum()/max(1,len(high))*100:.1f}%")
    
    # --- Find optimal threshold ---
    print(f"\n{'='*60}")
    print("OPTIMAL THRESHOLD")
    print(f"{'='*60}")
    
    best = max(results, key=lambda r: r['pnl_allowed'])
    print(f"Best P&L:       σ ≤ {best['threshold']:.2f} bp → ${best['pnl_allowed']:,.2f} "
          f"({best['allowed']} trades, {best['win_rate']:.1f}% WR)")
    
    best_pf = max([r for r in results if r['allowed'] >= 20],
                  key=lambda r: r['profit_factor'], default=None)
    if best_pf:
        print(f"Best PF:        σ ≤ {best_pf['threshold']:.2f} bp → PF {best_pf['profit_factor']:.2f} "
              f"({best_pf['allowed']} trades, ${best_pf['pnl_allowed']:,.2f})")
    
    # Best risk-adjusted (highest P&L per trade)
    for r in results:
        r['pnl_per_trade'] = r['pnl_allowed'] / max(1, r['allowed'])
    best_ppt = max([r for r in results if r['allowed'] >= 20],
                   key=lambda r: r['pnl_per_trade'], default=None)
    if best_ppt:
        print(f"Best $/trade:   σ ≤ {best_ppt['threshold']:.2f} bp → ${best_ppt['pnl_per_trade']:.2f}/trade "
              f"({best_ppt['allowed']} trades, ${best_ppt['pnl_allowed']:,.2f})")
    
    print(f"\nBaseline (no filter): ${baseline['pnl_allowed']:,.2f} "
          f"({baseline['allowed']} trades, {baseline['win_rate']:.1f}% WR, "
          f"PF {baseline['profit_factor']:.2f})")


if __name__ == '__main__':
    main()
