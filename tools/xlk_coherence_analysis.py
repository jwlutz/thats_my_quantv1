"""
XLK Coherence Analysis
======================
Compute SPY↔XLK Welch coherence on Feb 24-27 1-sec data and cross-reference
with paper trading P&L to determine if XLK coherence is a useful filter
(analogous to the XLF coherence filter we already use).

XLK = Technology Select Sector SPDR — represents ~30% of S&P 500 weight.
Hypothesis: when SPY↔XLK coherence is high, tech is dominating broad market
movement and momentum signals may be more reliable (or vice versa).

Usage:
    python tools/xlk_coherence_analysis.py
"""

import numpy as np
import pandas as pd
from scipy import signal as sci_signal
from pathlib import Path
import sys

# ── Coherence computation parameters (match paper_trader.py) ─────────────────
COHERENCE_LOOKBACK = 300   # 5 minutes of 1-sec bars
COHERENCE_NPERSEG  = 60    # 1-min Welch segments
COHERENCE_NOVERLAP = 30    # 50% overlap
FREQ_LOW  = 0.001          # Hz — exclude DC
FREQ_HIGH = 0.30           # Hz — exclude high-freq noise

# Sampling (match paper_trader 10s cache)
SAMPLE_EVERY = 10

# ── Paths ─────────────────────────────────────────────────────────────────────
DATA_DIR   = Path(__file__).parent.parent / "1_month_data"
TRADES_DIR = Path(__file__).parent.parent / "paper_trading_logs"

DAYS = {
    "Feb 24": {"date": "2026-02-24", "spy": "spy_1sec_feb24.csv", "xlk": "xlk_1sec_feb24.csv",
               "qqq": "qqq_1sec_feb24.csv", "xlf": "xlf_1sec_feb24.csv",
               "trades": "trades_2026-02-24.csv"},
    "Feb 25": {"date": "2026-02-25", "spy": "spy_1sec_feb25.csv", "xlk": "xlk_1sec_feb25.csv",
               "qqq": "qqq_1sec_feb25.csv", "xlf": "xlf_1sec_feb25.csv",
               "trades": "trades_2026-02-25.csv"},
    "Feb 26": {"date": "2026-02-26", "spy": "spy_1sec_feb26.csv", "xlk": "xlk_1sec_feb26.csv",
               "qqq": "qqq_1sec_feb26.csv", "xlf": "xlf_1sec_feb26.csv",
               "trades": "trades_2026-02-26.csv"},
    "Feb 27": {"date": "2026-02-27", "spy": "spy_1sec_feb27.csv", "xlk": "xlk_1sec_feb27.csv",
               "qqq": "qqq_1sec_feb27.csv", "xlf": "xlf_1sec_feb27.csv",
               "trades": "trades_2026-02-27.csv"},
}


def load_closes(filename) -> np.ndarray | None:
    """Load Close prices from a 1-sec CSV."""
    p = DATA_DIR / filename
    if not p.exists():
        return None
    df = pd.read_csv(p, parse_dates=["Datetime"])
    df = df.sort_values("Datetime")
    return df["Close"].astype(float).values


def load_closes_with_times(filename):
    """Load Close prices + timestamps from a 1-sec CSV."""
    p = DATA_DIR / filename
    if not p.exists():
        return None, None
    df = pd.read_csv(p, parse_dates=["Datetime"])
    df = df.sort_values("Datetime").reset_index(drop=True)
    times = pd.to_datetime(df["Datetime"])
    if times.dt.tz is None:
        times = times.dt.tz_localize("US/Eastern")
    else:
        times = times.dt.tz_convert("US/Eastern")
    # Store as naive Eastern timestamps (strip tz to avoid UTC conversion via .values)
    times_naive = times.dt.tz_localize(None)
    return df["Close"].astype(float).values, times_naive.values


def compute_coherence(spy_buf, other_buf):
    """
    Compute mean Welch coherence between SPY and another ticker
    over the trailing COHERENCE_LOOKBACK bars.
    Returns float or None if insufficient data.
    """
    if other_buf is None:
        return None
    if len(spy_buf) < COHERENCE_LOOKBACK or len(other_buf) < COHERENCE_LOOKBACK:
        return None

    spy_c   = spy_buf[-COHERENCE_LOOKBACK:]
    other_c = other_buf[-COHERENCE_LOOKBACK:]

    spy_ret   = np.diff(np.log(spy_c))
    other_ret = np.diff(np.log(other_c))
    min_len = min(len(spy_ret), len(other_ret))
    if min_len < COHERENCE_NPERSEG:
        return None

    spy_ret   = spy_ret[-min_len:]
    other_ret = other_ret[-min_len:]

    valid = np.isfinite(spy_ret) & np.isfinite(other_ret)
    spy_ret   = spy_ret[valid]
    other_ret = other_ret[valid]

    if len(spy_ret) < COHERENCE_NPERSEG:
        return None

    try:
        freqs, coh = sci_signal.coherence(
            spy_ret, other_ret, fs=1.0,
            nperseg=COHERENCE_NPERSEG, noverlap=COHERENCE_NOVERLAP, window='hann'
        )
        mask = (freqs > FREQ_LOW) & (freqs < FREQ_HIGH)
        if mask.sum() > 0:
            return float(np.mean(coh[mask]))
    except Exception:
        pass
    return None


def load_trades(trades_file, date_str):
    """Load trade CSV with entry_time and pnl columns.
    
    date_str: e.g. '2026-02-24' — needed because entry_time may be time-only.
    """
    p = TRADES_DIR / trades_file
    if not p.exists():
        print(f"    ⚠ No trades file: {p}")
        return None
    df = pd.read_csv(p)

    # Use net_pnl if available, else pnl
    if 'net_pnl' in df.columns:
        df['pnl'] = pd.to_numeric(df['net_pnl'], errors='coerce')
    elif 'pnl' in df.columns:
        df['pnl'] = pd.to_numeric(df['pnl'], errors='coerce')
    else:
        print(f"    ⚠ No pnl/net_pnl column in {trades_file}")
        return None

    if 'entry_time' not in df.columns:
        print(f"    ⚠ No entry_time column in {trades_file}: {list(df.columns)}")
        return None

    # entry_time may be time-only (e.g. "07:08:19") — prepend date
    # Pi logs in Pacific time, so localize as Pacific then convert to Eastern
    raw = df['entry_time'].astype(str)
    if not raw.iloc[0].startswith('20'):
        # Time only — prepend date
        raw = date_str + ' ' + raw
    df['entry_time'] = pd.to_datetime(raw)
    if df['entry_time'].dt.tz is None:
        # Paper trader on Pi runs in Pacific time
        df['entry_time'] = df['entry_time'].dt.tz_localize('America/Los_Angeles')
    df['entry_time'] = df['entry_time'].dt.tz_convert('US/Eastern')

    return df


def compute_intraday_coherence(day_label, files):
    """
    Walk through the day bar-by-bar, computing SPY↔XLK, SPY↔QQQ, and SPY↔XLF
    coherence at each sample point.
    """
    spy, spy_times = load_closes_with_times(files["spy"])
    xlk = load_closes(files["xlk"])
    qqq = load_closes(files["qqq"])
    xlf = load_closes(files["xlf"])

    if spy is None:
        return None

    records = []
    for i in range(COHERENCE_LOOKBACK, len(spy), SAMPLE_EVERY):
        spy_buf = spy[:i+1]
        xlk_buf = xlk[:i+1] if xlk is not None else None
        qqq_buf = qqq[:i+1] if qqq is not None else None
        xlf_buf = xlf[:i+1] if xlf is not None else None

        xlk_coh = compute_coherence(spy_buf, xlk_buf)
        qqq_coh = compute_coherence(spy_buf, qqq_buf)
        xlf_coh = compute_coherence(spy_buf, xlf_buf)

        records.append({
            'bar_idx': i,
            'time': spy_times[i] if spy_times is not None else None,
            'xlk_coh': xlk_coh,
            'qqq_coh': qqq_coh,
            'xlf_coh': xlf_coh,
        })

    return pd.DataFrame(records)


def match_trades_to_coherence(trades_df, coh_df):
    """
    For each trade, find the closest coherence sample at entry time
    and attach the XLK/QQQ/XLF coherence values.
    """
    if trades_df is None or coh_df is None or len(coh_df) == 0:
        return None

    coh_df = coh_df.dropna(subset=['time']).copy()
    coh_times = pd.to_datetime(coh_df['time'])  # already naive Eastern from load_closes_with_times

    results = []
    for _, trade in trades_df.iterrows():
        entry = trade['entry_time']
        # Convert tz-aware Eastern to naive Eastern for comparison
        if hasattr(entry, 'tzinfo') and entry.tzinfo is not None:
            entry_naive = entry.tz_convert('US/Eastern').tz_localize(None)
        else:
            entry_naive = entry
        # Find nearest coherence sample
        diffs = (coh_times - entry_naive).abs()
        diffs_seconds = diffs.dt.total_seconds()
        idx = diffs_seconds.argmin()
        if diffs_seconds.iloc[idx] < 30:  # within 30 seconds
            row = coh_df.iloc[idx]
            results.append({
                'entry_time': entry,
                'pnl': trade['pnl'],
                'xlk_coh': row['xlk_coh'],
                'qqq_coh': row['qqq_coh'],
                'xlf_coh': row['xlf_coh'],
            })

    return pd.DataFrame(results) if results else None


def threshold_sweep(all_trades_df, coh_col, direction, thresholds):
    """
    Sweep thresholds on a coherence column.
    direction: 'above' means KEEP trades where coh >= threshold (want HIGH)
               'below' means KEEP trades where coh <= threshold (want LOW)
    """
    results = []
    for t in thresholds:
        if direction == 'above':
            mask = all_trades_df[coh_col] >= t
        else:
            mask = all_trades_df[coh_col] <= t
        kept = all_trades_df[mask]
        n = len(kept)
        if n == 0:
            continue
        wins = (kept['pnl'] > 0).sum()
        wr = wins / n
        total_pnl = kept['pnl'].sum()
        avg_pnl = kept['pnl'].mean()
        results.append({
            'threshold': t,
            'trades': n,
            'wins': wins,
            'win_rate': wr,
            'total_pnl': total_pnl,
            'avg_pnl': avg_pnl,
        })
    return pd.DataFrame(results)


def main():
    print("\n" + "=" * 90)
    print("  SPY↔XLK COHERENCE ANALYSIS — Feb 24–27, 2026")
    print("  Using Welch coherence (same params as paper_trader XLF filter)")
    print("=" * 90)

    # ── Step 1: Compute intraday coherence for all days ──────────────────────
    all_coh_frames = []
    all_trade_frames = []

    for day_label, files in DAYS.items():
        print(f"\n  [{day_label}] Computing coherence...")
        coh_df = compute_intraday_coherence(day_label, files)
        if coh_df is None:
            print(f"    ⚠ Skipped — missing SPY data")
            continue

        coh_df['day'] = day_label
        all_coh_frames.append(coh_df)

        # Summary stats for the day
        xlk_vals = coh_df['xlk_coh'].dropna()
        qqq_vals = coh_df['qqq_coh'].dropna()
        xlf_vals = coh_df['xlf_coh'].dropna()

        print(f"    Samples: {len(coh_df)}")
        if len(xlk_vals) > 0:
            print(f"    SPY↔XLK: mean={xlk_vals.mean():.3f}  std={xlk_vals.std():.3f}  "
                  f"min={xlk_vals.min():.3f}  max={xlk_vals.max():.3f}")
        if len(qqq_vals) > 0:
            print(f"    SPY↔QQQ: mean={qqq_vals.mean():.3f}  std={qqq_vals.std():.3f}  "
                  f"min={qqq_vals.min():.3f}  max={qqq_vals.max():.3f}")
        if len(xlf_vals) > 0:
            print(f"    SPY↔XLF: mean={xlf_vals.mean():.3f}  std={xlf_vals.std():.3f}  "
                  f"min={xlf_vals.min():.3f}  max={xlf_vals.max():.3f}")

        # Match trades
        trades_df = load_trades(files["trades"], files["date"])
        if trades_df is not None:
            matched = match_trades_to_coherence(trades_df, coh_df)
            if matched is not None and len(matched) > 0:
                matched['day'] = day_label
                all_trade_frames.append(matched)
                print(f"    Trades matched: {len(matched)} / {len(trades_df)}")

    # ── Step 2: Aggregate coherence statistics ───────────────────────────────
    if all_coh_frames:
        all_coh = pd.concat(all_coh_frames, ignore_index=True)
        print("\n" + "=" * 90)
        print("  AGGREGATE COHERENCE STATISTICS (all days)")
        print("=" * 90)
        for pair, col in [("SPY↔XLK", "xlk_coh"), ("SPY↔QQQ", "qqq_coh"), ("SPY↔XLF", "xlf_coh")]:
            vals = all_coh[col].dropna()
            if len(vals) > 0:
                pctiles = np.percentile(vals, [10, 25, 50, 75, 90])
                print(f"\n  {pair}: n={len(vals)}")
                print(f"    mean={vals.mean():.4f}  std={vals.std():.4f}")
                print(f"    P10={pctiles[0]:.4f}  P25={pctiles[1]:.4f}  P50={pctiles[2]:.4f}  "
                      f"P75={pctiles[3]:.4f}  P90={pctiles[4]:.4f}")

    # ── Step 3: Correlation between coherence pairs ──────────────────────────
    if all_coh_frames:
        print("\n" + "-" * 60)
        print("  CORRELATION BETWEEN COHERENCE PAIRS")
        print("-" * 60)
        valid = all_coh.dropna(subset=["xlk_coh", "qqq_coh", "xlf_coh"])
        if len(valid) > 10:
            corr = valid[["xlk_coh", "qqq_coh", "xlf_coh"]].corr()
            print(f"\n    XLK↔QQQ correlation: {corr.loc['xlk_coh', 'qqq_coh']:.3f}")
            print(f"    XLK↔XLF correlation: {corr.loc['xlk_coh', 'xlf_coh']:.3f}")
            print(f"    QQQ↔XLF correlation: {corr.loc['qqq_coh', 'xlf_coh']:.3f}")
            print(f"\n    (High XLK↔QQQ = redundant; low = independent signal)")

    # ── Step 4: Trade-level P&L analysis by coherence buckets ────────────────
    if not all_trade_frames:
        print("\n  ⚠ No trades matched — skipping P&L analysis")
        return

    all_trades = pd.concat(all_trade_frames, ignore_index=True)
    print(f"\n{'=' * 90}")
    print(f"  TRADE P&L vs COHERENCE — {len(all_trades)} trades across Feb 24–27")
    print(f"{'=' * 90}")

    # Baseline
    total_pnl = all_trades['pnl'].sum()
    wr = (all_trades['pnl'] > 0).mean()
    print(f"\n  Baseline (no filter): {len(all_trades)} trades, WR={wr:.1%}, P&L=${total_pnl:,.0f}")

    # ── XLK coherence: threshold sweep ─────────────────────────────────────
    # Test both directions: maybe high XLK coherence is good? Or bad?
    xlk_trades = all_trades.dropna(subset=['xlk_coh'])
    if len(xlk_trades) > 0:
        print(f"\n  {'─' * 60}")
        print(f"  SPY↔XLK COHERENCE THRESHOLD SWEEP")
        print(f"  {'─' * 60}")

        # HIGH XLK = keep (like QQQ — want markets correlated)
        thresholds = np.arange(0.0, 1.01, 0.05)
        print(f"\n  A) Keep trades where XLK coh ≥ threshold (want HIGH):")
        print(f"     {'Thresh':>7} {'Trades':>7} {'WR':>7} {'Total P&L':>11} {'Avg P&L':>9}")
        sweep_high = threshold_sweep(xlk_trades, 'xlk_coh', 'above', thresholds)
        for _, r in sweep_high.iterrows():
            marker = " ◄" if r['total_pnl'] > total_pnl * 0.9 and r['win_rate'] > wr + 0.02 else ""
            print(f"     {r['threshold']:>7.2f} {r['trades']:>7.0f} {r['win_rate']:>6.1%} "
                  f"${r['total_pnl']:>10,.0f} ${r['avg_pnl']:>8,.0f}{marker}")

        # LOW XLK = keep (like XLF — want decoupled)
        print(f"\n  B) Keep trades where XLK coh ≤ threshold (want LOW):")
        print(f"     {'Thresh':>7} {'Trades':>7} {'WR':>7} {'Total P&L':>11} {'Avg P&L':>9}")
        sweep_low = threshold_sweep(xlk_trades, 'xlk_coh', 'below', thresholds)
        for _, r in sweep_low.iterrows():
            marker = " ◄" if r['total_pnl'] > total_pnl * 0.9 and r['win_rate'] > wr + 0.02 else ""
            print(f"     {r['threshold']:>7.2f} {r['trades']:>7.0f} {r['win_rate']:>6.1%} "
                  f"${r['total_pnl']:>10,.0f} ${r['avg_pnl']:>8,.0f}{marker}")

    # ── Compare: XLK vs XLF vs QQQ predictive power ─────────────────────────
    print(f"\n  {'─' * 60}")
    print(f"  COMPARISON: XLK vs XLF vs QQQ FILTER VALUE")
    print(f"  {'─' * 60}")

    for pair, col, direction, thresholds_short in [
        ("SPY↔XLK (keep HIGH)", "xlk_coh", "above", [0.30, 0.40, 0.50, 0.60, 0.70]),
        ("SPY↔XLK (keep LOW)",  "xlk_coh", "below", [0.30, 0.40, 0.50, 0.60, 0.70]),
        ("SPY↔QQQ (keep HIGH)", "qqq_coh", "above", [0.30, 0.40, 0.50, 0.60, 0.70]),
        ("SPY↔XLF (keep LOW)",  "xlf_coh", "below", [0.10, 0.15, 0.20, 0.25, 0.30]),
    ]:
        valid = all_trades.dropna(subset=[col])
        if len(valid) == 0:
            continue
        print(f"\n  {pair}: (n={len(valid)} trades with data)")
        sweep = threshold_sweep(valid, col, direction, thresholds_short)
        for _, r in sweep.iterrows():
            print(f"    {direction} {r['threshold']:.2f}: "
                  f"{r['trades']:>4.0f} trades, WR={r['win_rate']:.1%}, "
                  f"P&L=${r['total_pnl']:>8,.0f}, avg=${r['avg_pnl']:>6,.0f}")

    # ── Combination filters ──────────────────────────────────────────────────
    print(f"\n  {'─' * 60}")
    print(f"  COMBINATION FILTERS: XLF + XLK")
    print(f"  {'─' * 60}")

    valid = all_trades.dropna(subset=['xlk_coh', 'xlf_coh'])
    if len(valid) > 0:
        combos = [
            ("XLF≤0.20 only",          (valid['xlf_coh'] <= 0.20)),
            ("XLK≥0.40 only",          (valid['xlk_coh'] >= 0.40)),
            ("XLK≥0.50 only",          (valid['xlk_coh'] >= 0.50)),
            ("XLF≤0.20 + XLK≥0.40",   (valid['xlf_coh'] <= 0.20) & (valid['xlk_coh'] >= 0.40)),
            ("XLF≤0.20 + XLK≥0.50",   (valid['xlf_coh'] <= 0.20) & (valid['xlk_coh'] >= 0.50)),
            ("XLF≤0.20 + XLK≤0.40",   (valid['xlf_coh'] <= 0.20) & (valid['xlk_coh'] <= 0.40)),
            ("XLF≤0.20 + XLK≤0.50",   (valid['xlf_coh'] <= 0.20) & (valid['xlk_coh'] <= 0.50)),
        ]
        print(f"\n  Baseline: {len(valid)} trades, WR={(valid['pnl']>0).mean():.1%}, "
              f"P&L=${valid['pnl'].sum():,.0f}")
        print(f"\n  {'Filter':<30} {'Trades':>7} {'WR':>7} {'Total P&L':>11} {'Avg P&L':>9}")
        print(f"  {'─'*30} {'─'*7} {'─'*7} {'─'*11} {'─'*9}")
        for label, mask in combos:
            kept = valid[mask]
            if len(kept) == 0:
                print(f"  {label:<30} {'0':>7} {'N/A':>7} {'$0':>11} {'$0':>9}")
                continue
            n = len(kept)
            w = (kept['pnl'] > 0).mean()
            tp = kept['pnl'].sum()
            ap = kept['pnl'].mean()
            print(f"  {label:<30} {n:>7} {w:>6.1%} ${tp:>10,.0f} ${ap:>8,.0f}")

    print("\n" + "=" * 90)
    print("  DONE")
    print("=" * 90 + "\n")


if __name__ == "__main__":
    main()
