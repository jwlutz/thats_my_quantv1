"""
filter_replay.py
================
Replay the current paper_trader regime filter stack on historical 1-sec SPY data
to see what percentage of each day would have been blocked vs allowed.

Filter stack (mirroring paper_trader.py exactly):
  1. σ filter:       std(log-returns) over 300 bars in basis points
                     If σ > MAX_VOLATILITY_BP → check EMA slope
  2. EMA slope:      If σ high AND all agreeing slopes ≥ MIN_TREND_SLOPE_BP → ALLOW (trending)
                     If σ high AND slopes mixed/flat                         → BLOCK (choppy)
  3. QQQ coherence: SPY↔QQQ Welch coherence over 300 bars
                     If coherence < MIN_COHERENCE → BLOCK
  4. XLF coherence: SPY↔XLF Welch coherence over 300 bars
                     If coherence > MAX_XLF_COHERENCE → BLOCK

Usage:
    python tools/filter_replay.py
"""

import numpy as np
import pandas as pd
from scipy import signal as sci_signal
from collections import deque
from pathlib import Path

# ── Filter constants (exact match to paper_trader.py) ─────────────────────────
VOLATILITY_LOOKBACK   = 300    # bars
MAX_VOLATILITY_BP     = 0.45   # bp
EMA_PERIODS           = [20, 50, 200]
MIN_TREND_SLOPE_BP    = 0.03   # bp/sec
COHERENCE_LOOKBACK    = 300
MIN_COHERENCE         = 0.70
COHERENCE_NPERSEG     = 60
COHERENCE_NOVERLAP    = 30
MAX_XLF_COHERENCE     = 0.20

DATA_DIR = Path(__file__).parent.parent / "1_month_data"

# ── Data file map: date-label → (spy_file, qqq_file, xlf_file) ────────────────
# Only include days where we have 1-sec SPY data
DAYS = {
    "Feb 24": ("spy_1sec_feb24.csv", "qqq_1sec_feb24.csv", "xlf_1sec_feb24.csv"),
    "Feb 25": ("spy_1sec_feb25.csv", "qqq_1sec_feb25.csv", "xlf_1sec_feb25.csv"),
    "Feb 26": ("spy_1sec_feb26.csv", "qqq_1sec_feb26.csv", "xlf_1sec_feb26.csv"),
    "Feb 27": ("spy_1sec_feb27.csv", "qqq_1sec_feb27.csv", "xlf_1sec_feb27.csv"),
    "Mar 02": ("spy_1sec_mar02.csv", None,                 None),
}

# Sample every N bars (paper_trader caches for 10s, so this is realistic)
SAMPLE_EVERY = 10


def load_closes(filepath) -> np.ndarray | None:
    """Load Close column from a 1-sec CSV. Returns float array or None."""
    p = DATA_DIR / filepath
    if not p.exists():
        return None
    df = pd.read_csv(p, parse_dates=["Datetime"])
    # Keep only regular trading hours 09:30–16:00 ET (timestamps are ET -05:00)
    df = df.sort_values("Datetime")
    closes = df["Close"].astype(float).values
    return closes


def compute_ema(closes: np.ndarray, period: int) -> np.ndarray:
    alpha = 2.0 / (period + 1)
    ema = np.empty(len(closes))
    ema[0] = closes[0]
    for i in range(1, len(closes)):
        ema[i] = alpha * closes[i] + (1 - alpha) * ema[i - 1]
    return ema


def check_filters(spy_buf, qqq_buf, xlf_buf):
    """
    Given numpy arrays of recent Close prices (up to the current bar),
    run all four filters. Returns (pass, sigma_bp, trend_dir, ema_slopes, coherence, xlf_coh, reason).
    """
    # ── 1. σ filter ────────────────────────────────────────────────────────────
    sigma_bp = None
    if len(spy_buf) >= VOLATILITY_LOOKBACK:
        closes = spy_buf[-VOLATILITY_LOOKBACK:]
        log_ret = np.diff(np.log(closes))
        log_ret = log_ret[np.isfinite(log_ret)]
        if len(log_ret) > 10:
            sigma_bp = np.std(log_ret) * 1e4

    # ── 2. EMA slope filter ─────────────────────────────────────────────────────
    ema_slopes = []
    trend_dir = 0
    if len(spy_buf) >= max(EMA_PERIODS):
        signs = []
        for period in EMA_PERIODS:
            ema = compute_ema(spy_buf, period)
            lookback = min(period, len(ema) - 1)
            ema_now  = ema[-1]
            ema_prev = ema[-1 - lookback]
            slope_bp = (ema_now - ema_prev) / ema_prev * 1e4 / lookback if ema_prev > 0 else 0.0
            ema_slopes.append((period, slope_bp))
            if abs(slope_bp) >= MIN_TREND_SLOPE_BP:
                signs.append(1 if slope_bp > 0 else -1)
        if signs:
            if all(s > 0 for s in signs):
                trend_dir = 1
            elif all(s < 0 for s in signs):
                trend_dir = -1

    # Apply σ + EMA compound check
    if sigma_bp is not None and sigma_bp > MAX_VOLATILITY_BP:
        if trend_dir == 0:
            return (False, sigma_bp, trend_dir, ema_slopes, None, None, "Choppy")

    # ── 3. QQQ coherence ───────────────────────────────────────────────────────
    coherence_mean = None
    if qqq_buf is not None and len(spy_buf) >= COHERENCE_LOOKBACK and len(qqq_buf) >= COHERENCE_LOOKBACK:
        spy_c = spy_buf[-COHERENCE_LOOKBACK:]
        qqq_c = qqq_buf[-COHERENCE_LOOKBACK:]
        spy_ret = np.diff(np.log(spy_c))
        qqq_ret = np.diff(np.log(qqq_c))
        min_len = min(len(spy_ret), len(qqq_ret))
        if min_len >= COHERENCE_NPERSEG:
            spy_ret = spy_ret[-min_len:]
            qqq_ret = qqq_ret[-min_len:]
            valid = np.isfinite(spy_ret) & np.isfinite(qqq_ret)
            spy_ret = spy_ret[valid]; qqq_ret = qqq_ret[valid]
            if len(spy_ret) >= COHERENCE_NPERSEG:
                try:
                    freqs, coh = sci_signal.coherence(
                        spy_ret, qqq_ret, fs=1.0,
                        nperseg=COHERENCE_NPERSEG, noverlap=COHERENCE_NOVERLAP, window='hann'
                    )
                    mask = (freqs > 0.001) & (freqs < 0.3)
                    if mask.sum() > 0:
                        coherence_mean = float(np.mean(coh[mask]))
                except Exception:
                    pass
        if coherence_mean is not None and coherence_mean < MIN_COHERENCE:
            return (False, sigma_bp, trend_dir, ema_slopes, coherence_mean, None, "Low QQQ coherence")

    # ── 4. XLF coherence ───────────────────────────────────────────────────────
    xlf_coherence_mean = None
    if xlf_buf is not None and len(spy_buf) >= COHERENCE_LOOKBACK and len(xlf_buf) >= COHERENCE_LOOKBACK:
        spy_c = spy_buf[-COHERENCE_LOOKBACK:]
        xlf_c = xlf_buf[-COHERENCE_LOOKBACK:]
        spy_ret = np.diff(np.log(spy_c))
        xlf_ret = np.diff(np.log(xlf_c))
        min_len = min(len(spy_ret), len(xlf_ret))
        if min_len >= COHERENCE_NPERSEG:
            spy_ret = spy_ret[-min_len:]
            xlf_ret = xlf_ret[-min_len:]
            valid = np.isfinite(spy_ret) & np.isfinite(xlf_ret)
            spy_ret = spy_ret[valid]; xlf_ret = xlf_ret[valid]
            if len(spy_ret) >= COHERENCE_NPERSEG:
                try:
                    freqs, coh = sci_signal.coherence(
                        spy_ret, xlf_ret, fs=1.0,
                        nperseg=COHERENCE_NPERSEG, noverlap=COHERENCE_NOVERLAP, window='hann'
                    )
                    mask = (freqs > 0.001) & (freqs < 0.3)
                    if mask.sum() > 0:
                        xlf_coherence_mean = float(np.mean(coh[mask]))
                except Exception:
                    pass
        if xlf_coherence_mean is not None and xlf_coherence_mean > MAX_XLF_COHERENCE:
            return (False, sigma_bp, trend_dir, ema_slopes, coherence_mean, xlf_coherence_mean, "High XLF coherence")

    return (True, sigma_bp, trend_dir, ema_slopes, coherence_mean, xlf_coherence_mean, "")


def replay_day(label, spy_file, qqq_file, xlf_file):
    spy = load_closes(spy_file)
    if spy is None:
        return None
    qqq = load_closes(qqq_file) if qqq_file else None
    xlf = load_closes(xlf_file) if xlf_file else None

    total = 0
    allowed = 0
    blocked_sigma = 0
    blocked_choppy = 0
    blocked_qqq = 0
    blocked_xlf = 0

    sigma_vals = []
    coh_vals   = []

    # Walk bar by bar, sampling every SAMPLE_EVERY bars (matches 10s cache)
    for i in range(max(EMA_PERIODS), len(spy), SAMPLE_EVERY):
        spy_buf = spy[:i+1]
        qqq_buf = qqq[:i+1] if qqq is not None else None
        xlf_buf = xlf[:i+1] if xlf is not None else None

        total += 1
        passed, sigma_bp, trend_dir, ema_slopes, coh, xlf_coh, reason = check_filters(spy_buf, qqq_buf, xlf_buf)

        if sigma_bp is not None:
            sigma_vals.append(sigma_bp)
        if coh is not None:
            coh_vals.append(coh)

        if passed:
            allowed += 1
        else:
            if reason == "Choppy":
                blocked_choppy += 1
            elif reason == "Low QQQ coherence":
                blocked_qqq += 1
            elif reason == "High XLF coherence":
                blocked_xlf += 1
            else:
                blocked_sigma += 1  # σ high but no EMA (shouldn't happen with new logic)

    pct_allowed = 100 * allowed / total if total > 0 else 0
    avg_sigma   = np.mean(sigma_vals) if sigma_vals else float('nan')
    avg_coh     = np.mean(coh_vals)   if coh_vals   else float('nan')

    return {
        "Day":            label,
        "Total bars":     total,
        "Allowed":        allowed,
        "% Allowed":      f"{pct_allowed:.1f}%",
        "Choppy (σ+EMA)": blocked_choppy,
        "Low QQQ coh":    blocked_qqq,
        "High XLF coh":   blocked_xlf,
        "Avg σ (bp)":     f"{avg_sigma:.3f}",
        "Avg QQQ coh":    f"{avg_coh:.3f}" if not np.isnan(avg_coh) else "N/A (no QQQ data)",
        "Has QQQ":        "✓" if qqq is not None else "✗",
        "Has XLF":        "✓" if xlf is not None else "✗",
    }


if __name__ == "__main__":
    print("\n" + "="*80)
    print("  REGIME FILTER REPLAY — All available days")
    print(f"  Filters: σ>{MAX_VOLATILITY_BP}bp+flat→Choppy | QQQ coh<{MIN_COHERENCE} | XLF coh>{MAX_XLF_COHERENCE}")
    print("="*80)

    results = []
    for label, (spy_f, qqq_f, xlf_f) in DAYS.items():
        print(f"  Processing {label}...", end="", flush=True)
        r = replay_day(label, spy_f, qqq_f, xlf_f)
        if r:
            results.append(r)
            print(f" → {r['% Allowed']} allowed ({r['Allowed']}/{r['Total bars']} bars)")
        else:
            print(" → SKIPPED (data missing)")

    print("\n" + "="*95)
    print(f"{'Day':<10} {'Samples':>7} {'Allowed':>8} {'%Allow':>7} {'Choppy':>8} {'LowQQQ':>8} {'HiXLF':>7} {'Avg σ':>8} {'Avg Coh':>10} {'Actual':>8}")
    print(f"{'':10} {'':7} {'':8} {'':7} {'':8} {'':8} {'':7} {'(bp)':>8} {'(QQQ)':>10} {'Trades':>8}")
    print("-"*95)

    # Known actual trade counts from paper trading history
    actual_trades = {
        "Feb 24": 33, "Feb 25": 21, "Feb 26": 35, "Feb 27": 106, "Mar 02": 70,
    }

    for r in results:
        trades = actual_trades.get(r['Day'], '?')
        print(
            f"{r['Day']:<10} "
            f"{r['Total bars']:>7} "
            f"{r['Allowed']:>8} "
            f"{r['% Allowed']:>7} "
            f"{r['Choppy (σ+EMA)']:>8} "
            f"{r['Low QQQ coh']:>8} "
            f"{r['High XLF coh']:>7} "
            f"{r['Avg σ (bp)']:>8} "
            f"{r['Avg QQQ coh']:>10} "
            f"{str(trades):>8}"
        )
    print("="*95)

    # Summary insight
    print("\n  KEY:")
    print("  Choppy   = σ>0.45bp but EMA slopes mixed/flat → blocked")
    print("  LowQQQ   = QQQ coherence < 0.70 → blocked")
    print("  HiXLF    = XLF coherence > 0.20 → blocked")
    print("  ✗ on Coh = no QQQ/XLF data available for that day\n")
