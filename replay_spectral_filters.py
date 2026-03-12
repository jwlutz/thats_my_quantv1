"""
Spectral Filter Replay
======================
Replay historical trades against actual 1-sec SPY/QQQ/XLF data to determine
which trades would have been blocked by the 3 spectral filters:
  1. Volatility: σ of SPY log-returns > MAX_VOLATILITY_BP (0.50 bp)
  2. QQQ Coherence: SPY↔QQQ mean coherence < MIN_COHERENCE (0.83)
  3. XLF Coherence: SPY↔XLF mean coherence > MAX_XLF_COHERENCE (0.15)

Uses the exact same computation logic as paper_trader.py _compute_spectral_filters().
"""

import pandas as pd
import numpy as np
from scipy import signal as sci_signal
from datetime import datetime, timedelta
import os
import sys

# ── Filter constants (exactly match paper_trader.py) ──
VOLATILITY_LOOKBACK = 300   # 5 minutes of 1-sec bars
MAX_VOLATILITY_BP = 0.50    # basis points per second

COHERENCE_LOOKBACK = 300    # 5 minutes of 1-sec bars
MIN_COHERENCE = 0.83        # Skip if mean coherence below this
COHERENCE_NPERSEG = 60      # 1-min Welch segments
COHERENCE_NOVERLAP = 30     # 50% overlap
MAX_XLF_COHERENCE = 0.15    # Skip if SPY↔XLF mean coherence above this

# ── Data paths ──
DATA_DIR = os.path.join(os.path.dirname(__file__), '1_month_data')
TRADES_DIR = os.path.join(os.path.dirname(__file__), 'paper_trading_logs')

# ── Day configurations ──
# Only include days where we have all 3 tickers of 1-sec data + trade CSV
DAYS = [
    {
        'date': '2026-02-24',
        'spy': 'spy_1sec_feb24.csv',
        'qqq': 'qqq_1sec_feb24.csv',
        'xlf': 'xlf_1sec_feb24.csv',
        'trades': 'trades_2026-02-24.csv',
    },
    {
        'date': '2026-02-25',
        'spy': 'spy_1sec_feb25.csv',
        'qqq': 'qqq_1sec_feb25.csv',
        'xlf': 'xlf_1sec_feb25.csv',
        'trades': 'trades_2026-02-25.csv',
    },
    {
        'date': '2026-02-26',
        'spy': 'spy_1sec_feb26.csv',
        'qqq': 'qqq_1sec_feb26.csv',
        'xlf': 'xlf_1sec_feb26.csv',
        'trades': 'trades_2026-02-26.csv',
    },
    {
        'date': '2026-02-27',
        'spy': 'spy_1sec_feb27.csv',
        'qqq': 'qqq_1sec_feb27.csv',
        'xlf': 'xlf_1sec_feb27.csv',
        'trades': 'trades_2026-02-27.csv',
    },
]


def load_1sec_data(filename):
    """Load 1-sec CSV into a DataFrame indexed by second-of-day (Eastern)."""
    path = os.path.join(DATA_DIR, filename)
    df = pd.read_csv(path, parse_dates=['Datetime'])
    df['Datetime'] = pd.to_datetime(df['Datetime'], utc=True)
    df['Datetime_ET'] = df['Datetime'].dt.tz_convert('US/Eastern')
    # Seconds since midnight ET for fast lookup
    df['sec_of_day'] = (df['Datetime_ET'].dt.hour * 3600 +
                        df['Datetime_ET'].dt.minute * 60 +
                        df['Datetime_ET'].dt.second)
    df = df.sort_values('sec_of_day').reset_index(drop=True)
    return df


def load_trades(filename):
    """Load trade CSV. entry_time is in Pacific Time HH:MM:SS."""
    path = os.path.join(TRADES_DIR, filename)
    df = pd.read_csv(path)
    return df


def entry_time_to_et_seconds(entry_time_str, date_str):
    """
    Convert Pacific Time HH:MM:SS entry_time to seconds-since-midnight Eastern.
    PT → ET = +3 hours.
    """
    parts = entry_time_str.strip().split(':')
    h, m = int(parts[0]), int(parts[1])
    s = float(parts[2])
    # Convert PT → ET (add 3 hours)
    h_et = h + 3
    return h_et * 3600 + m * 60 + int(s)


def compute_volatility(spy_closes):
    """Compute volatility in basis points from close array."""
    arr = np.array(spy_closes, dtype=float)
    log_ret = np.diff(np.log(arr))
    log_ret = log_ret[np.isfinite(log_ret)]
    if len(log_ret) > 10:
        return np.std(log_ret) * 1e4
    return None


def compute_coherence(closes_a, closes_b):
    """
    Compute mean coherence between two close arrays using Welch method.
    Exactly replicates paper_trader.py logic.
    """
    arr_a = np.array(closes_a, dtype=float)
    arr_b = np.array(closes_b, dtype=float)

    ret_a = np.diff(np.log(arr_a))
    ret_b = np.diff(np.log(arr_b))

    min_len = min(len(ret_a), len(ret_b))
    if min_len < COHERENCE_NPERSEG:
        return None

    ret_a = ret_a[-min_len:]
    ret_b = ret_b[-min_len:]

    valid = np.isfinite(ret_a) & np.isfinite(ret_b)
    ret_a = ret_a[valid]
    ret_b = ret_b[valid]

    if len(ret_a) < COHERENCE_NPERSEG:
        return None

    try:
        freqs, coh = sci_signal.coherence(
            ret_a, ret_b, fs=1.0,
            nperseg=COHERENCE_NPERSEG,
            noverlap=COHERENCE_NOVERLAP,
            window='hann'
        )
        mask = (freqs > 0.001) & (freqs < 0.3)
        if mask.sum() > 0:
            return float(np.mean(coh[mask]))
    except Exception:
        pass
    return None


def get_closes_before(df, target_sec, lookback):
    """
    Get the last `lookback` 1-sec close prices ending at `target_sec`.
    Uses sec_of_day index for fast slicing.
    """
    mask = df['sec_of_day'] <= target_sec
    subset = df[mask].tail(lookback)
    if len(subset) < lookback:
        return None
    return subset['Close'].values


def compute_filters_at_time(spy_df, qqq_df, xlf_df, entry_sec):
    """
    Compute all 3 spectral filter values at a given entry time.
    Returns dict with volatility_bp, qqq_coherence, xlf_coherence, and filter decisions.
    """
    result = {
        'volatility_bp': None,
        'qqq_coherence': None,
        'xlf_coherence': None,
        'blocked_by_volatility': False,
        'blocked_by_qqq_coherence': False,
        'blocked_by_xlf_coherence': False,
        'blocked': False,
        'block_reason': '',
    }

    # 1. Volatility
    spy_closes = get_closes_before(spy_df, entry_sec, VOLATILITY_LOOKBACK)
    if spy_closes is not None:
        vol = compute_volatility(spy_closes)
        result['volatility_bp'] = vol
        if vol is not None and vol > MAX_VOLATILITY_BP:
            result['blocked_by_volatility'] = True
            result['blocked'] = True
            result['block_reason'] = f'High σ={vol:.2f}bp'

    # 2. QQQ coherence
    spy_closes_coh = get_closes_before(spy_df, entry_sec, COHERENCE_LOOKBACK)
    qqq_closes = get_closes_before(qqq_df, entry_sec, COHERENCE_LOOKBACK)
    if spy_closes_coh is not None and qqq_closes is not None:
        coh = compute_coherence(spy_closes_coh, qqq_closes)
        result['qqq_coherence'] = coh
        if coh is not None and coh < MIN_COHERENCE:
            result['blocked_by_qqq_coherence'] = True
            result['blocked'] = True
            if result['block_reason']:
                result['block_reason'] += ' + '
            result['block_reason'] += f'Low QQQ coh={coh:.3f}'

    # 3. XLF coherence
    spy_closes_xlf = get_closes_before(spy_df, entry_sec, COHERENCE_LOOKBACK)
    xlf_closes = get_closes_before(xlf_df, entry_sec, COHERENCE_LOOKBACK)
    if spy_closes_xlf is not None and xlf_closes is not None:
        coh_xlf = compute_coherence(spy_closes_xlf, xlf_closes)
        result['xlf_coherence'] = coh_xlf
        if coh_xlf is not None and coh_xlf > MAX_XLF_COHERENCE:
            result['blocked_by_xlf_coherence'] = True
            result['blocked'] = True
            if result['block_reason']:
                result['block_reason'] += ' + '
            result['block_reason'] += f'High XLF coh={coh_xlf:.3f}'

    return result


def analyze_day(day_config):
    """Analyze one day: load data, compute filters for each trade, return results."""
    date = day_config['date']
    print(f"\n{'='*70}")
    print(f"  {date}")
    print(f"{'='*70}")

    # Load 1-sec data
    spy_df = load_1sec_data(day_config['spy'])
    qqq_df = load_1sec_data(day_config['qqq'])
    xlf_df = load_1sec_data(day_config['xlf'])

    print(f"  SPY: {len(spy_df):,} bars  |  QQQ: {len(qqq_df):,} bars  |  XLF: {len(xlf_df):,} bars")

    # Load trades
    trades_df = load_trades(day_config['trades'])
    n_trades = len(trades_df)
    print(f"  Trades: {n_trades}")

    # Compute filters for each trade entry
    results = []
    for i, trade in trades_df.iterrows():
        entry_sec = entry_time_to_et_seconds(trade['entry_time'], date)
        filters = compute_filters_at_time(spy_df, qqq_df, xlf_df, entry_sec)
        filters['trade_idx'] = i
        filters['entry_time'] = trade['entry_time']
        filters['direction'] = trade['direction']
        filters['net_pnl'] = trade.get('net_pnl', trade.get('pnl', 0))
        filters['pnl_pct'] = trade.get('pnl_pct', 0)
        filters['exit_reason'] = trade.get('exit_reason', '')
        filters['date'] = date
        results.append(filters)

    return results


def print_summary(all_results):
    """Print overall and per-filter impact summary."""
    df = pd.DataFrame(all_results)

    total_trades = len(df)
    total_pnl = df['net_pnl'].sum()
    total_wins = (df['net_pnl'] > 0).sum()
    total_wr = total_wins / total_trades * 100 if total_trades > 0 else 0

    blocked = df[df['blocked'] == True]
    passed = df[df['blocked'] == False]

    blocked_trades = len(blocked)
    blocked_pnl = blocked['net_pnl'].sum()
    blocked_wins = (blocked['net_pnl'] > 0).sum()
    blocked_wr = blocked_wins / blocked_trades * 100 if blocked_trades > 0 else 0

    passed_trades = len(passed)
    passed_pnl = passed['net_pnl'].sum()
    passed_wins = (passed['net_pnl'] > 0).sum()
    passed_wr = passed_wins / passed_trades * 100 if passed_trades > 0 else 0

    print(f"\n{'='*70}")
    print(f"  OVERALL SUMMARY — What If Spectral Filters Were Active?")
    print(f"{'='*70}")
    print(f"  Filter thresholds:")
    print(f"    Volatility:    σ ≤ {MAX_VOLATILITY_BP} bp")
    print(f"    QQQ Coherence: coh ≥ {MIN_COHERENCE}")
    print(f"    XLF Coherence: coh ≤ {MAX_XLF_COHERENCE}")
    print()
    print(f"  {'Category':<28} {'Trades':>7} {'Win Rate':>9} {'Net P&L':>12} {'Avg P&L':>10}")
    print(f"  {'-'*66}")
    print(f"  {'ACTUAL (all trades)':<28} {total_trades:>7} {total_wr:>8.1f}% ${total_pnl:>10,.2f}  ${total_pnl/total_trades:>8,.2f}" if total_trades > 0 else "")
    print(f"  {'WOULD HAVE BLOCKED':<28} {blocked_trades:>7} {blocked_wr:>8.1f}% ${blocked_pnl:>10,.2f}  ${blocked_pnl/blocked_trades:>8,.2f}" if blocked_trades > 0 else f"  {'WOULD HAVE BLOCKED':<28} {0:>7}")
    print(f"  {'WOULD HAVE TAKEN':<28} {passed_trades:>7} {passed_wr:>8.1f}% ${passed_pnl:>10,.2f}  ${passed_pnl/passed_trades:>8,.2f}" if passed_trades > 0 else f"  {'WOULD HAVE TAKEN':<28} {0:>7}")
    print()

    improvement = passed_pnl - total_pnl
    print(f"  P&L IMPACT: ${improvement:>+,.2f} (blocked trades were worth ${blocked_pnl:>+,.2f})")
    if total_pnl < 0 and passed_pnl > total_pnl:
        print(f"  → Filters would have SAVED ${abs(blocked_pnl):,.2f} by avoiding bad trades")
    elif passed_pnl > total_pnl:
        print(f"  → Filters would have improved returns by removing ${abs(blocked_pnl):,.2f} in losses")

    # ── Per-filter breakdown ──
    print(f"\n  {'─'*66}")
    print(f"  PER-FILTER BREAKDOWN (trades blocked by each filter):")
    print(f"  {'─'*66}")

    for filt_name, filt_col in [('Volatility (σ > 0.50bp)', 'blocked_by_volatility'),
                                 ('QQQ Coherence (< 0.83)', 'blocked_by_qqq_coherence'),
                                 ('XLF Coherence (> 0.15)', 'blocked_by_xlf_coherence')]:
        subset = df[df[filt_col] == True]
        n = len(subset)
        pnl = subset['net_pnl'].sum()
        wr = (subset['net_pnl'] > 0).sum() / n * 100 if n > 0 else 0
        print(f"  {filt_name:<32}  {n:>3} trades  WR {wr:>5.1f}%  P&L ${pnl:>+10,.2f}")

    # ── Overlap analysis ──
    n_vol_only = len(df[df['blocked_by_volatility'] & ~df['blocked_by_qqq_coherence'] & ~df['blocked_by_xlf_coherence']])
    n_qqq_only = len(df[~df['blocked_by_volatility'] & df['blocked_by_qqq_coherence'] & ~df['blocked_by_xlf_coherence']])
    n_xlf_only = len(df[~df['blocked_by_volatility'] & ~df['blocked_by_qqq_coherence'] & df['blocked_by_xlf_coherence']])
    n_multi = blocked_trades - n_vol_only - n_qqq_only - n_xlf_only
    print(f"\n  Filter overlap: {n_vol_only} vol-only, {n_qqq_only} QQQ-only, {n_xlf_only} XLF-only, {n_multi} multi-filter")

    # ── Per-day breakdown ──
    print(f"\n  {'─'*66}")
    print(f"  PER-DAY BREAKDOWN:")
    print(f"  {'─'*66}")
    print(f"  {'Date':<14} {'Total':>6} {'Blocked':>8} {'Taken':>6} {'Actual P&L':>12} {'Filtered P&L':>13} {'Δ P&L':>12}")
    print(f"  {'-'*72}")

    for date in sorted(df['date'].unique()):
        day = df[df['date'] == date]
        day_blocked = day[day['blocked'] == True]
        day_passed = day[day['blocked'] == False]
        actual = day['net_pnl'].sum()
        filtered = day_passed['net_pnl'].sum()
        delta = filtered - actual
        print(f"  {date:<14} {len(day):>6} {len(day_blocked):>8} {len(day_passed):>6} ${actual:>10,.2f}  ${filtered:>11,.2f}  ${delta:>+10,.2f}")

    # ── Show blocked trades details ──
    if blocked_trades > 0:
        print(f"\n  {'─'*66}")
        print(f"  BLOCKED TRADES DETAIL (worst first):")
        print(f"  {'─'*66}")
        blocked_sorted = blocked.sort_values('net_pnl')
        print(f"  {'Date':<12} {'Time':>8} {'Dir':>5} {'P&L':>10} {'σ bp':>7} {'QQQ':>6} {'XLF':>6}  Block Reason")
        print(f"  {'-'*80}")
        for _, row in blocked_sorted.iterrows():
            vol_str = f"{row['volatility_bp']:.2f}" if row['volatility_bp'] is not None else "N/A"
            qqq_str = f"{row['qqq_coherence']:.3f}" if row['qqq_coherence'] is not None else "N/A"
            xlf_str = f"{row['xlf_coherence']:.3f}" if row['xlf_coherence'] is not None else "N/A"
            print(f"  {row['date']:<12} {row['entry_time']:>8} {row['direction']:>5} ${row['net_pnl']:>+8,.2f}  {vol_str:>6} {qqq_str:>6} {xlf_str:>6}  {row['block_reason']}")

    # ── Show passed losers (trades filters missed) ──
    if passed_trades > 0:
        losers = passed[passed['net_pnl'] < -100].sort_values('net_pnl')
        if len(losers) > 0:
            print(f"\n  {'─'*66}")
            print(f"  BIGGEST LOSSES THAT PASSED FILTERS (> $100 loss):")
            print(f"  {'─'*66}")
            print(f"  {'Date':<12} {'Time':>8} {'Dir':>5} {'P&L':>10} {'σ bp':>7} {'QQQ':>6} {'XLF':>6}  Exit Reason")
            print(f"  {'-'*80}")
            for _, row in losers.head(15).iterrows():
                vol_str = f"{row['volatility_bp']:.2f}" if row['volatility_bp'] is not None else "N/A"
                qqq_str = f"{row['qqq_coherence']:.3f}" if row['qqq_coherence'] is not None else "N/A"
                xlf_str = f"{row['xlf_coherence']:.3f}" if row['xlf_coherence'] is not None else "N/A"
                print(f"  {row['date']:<12} {row['entry_time']:>8} {row['direction']:>5} ${row['net_pnl']:>+8,.2f}  {vol_str:>6} {qqq_str:>6} {xlf_str:>6}  {row['exit_reason']}")

    return df


def main():
    print("=" * 70)
    print("  SPECTRAL FILTER REPLAY")
    print("  Recomputing filters on historical 1-sec data at each trade entry")
    print("=" * 70)

    all_results = []
    for day_config in DAYS:
        # Verify all files exist
        missing = []
        for key in ['spy', 'qqq', 'xlf']:
            if not os.path.exists(os.path.join(DATA_DIR, day_config[key])):
                missing.append(f"{key}: {day_config[key]}")
        if not os.path.exists(os.path.join(TRADES_DIR, day_config['trades'])):
            missing.append(f"trades: {day_config['trades']}")

        if missing:
            print(f"\n  SKIPPING {day_config['date']} — missing files: {', '.join(missing)}")
            continue

        day_results = analyze_day(day_config)
        all_results.extend(day_results)

    if all_results:
        df = print_summary(all_results)

        # Save detailed results
        out_path = os.path.join(os.path.dirname(__file__), 'spectral_results',
                                'filter_replay_results.csv')
        os.makedirs(os.path.dirname(out_path), exist_ok=True)
        df.to_csv(out_path, index=False)
        print(f"\n  Detailed results saved to: {out_path}")
    else:
        print("\n  No data to analyze!")


if __name__ == '__main__':
    main()
