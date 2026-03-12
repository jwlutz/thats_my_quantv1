"""
filter_pnl_replay.py
====================
For each historical trading day, compute the P&L under three scenarios:

  A. NO FILTERS       — all actual trades count
  B. σ + EMA ONLY     — only trades entered during windows where σ+EMA passes
  C. ALL FILTERS      — σ+EMA + QQQ coherence + XLF coherence (current deployed config)

Uses the actual trade logs (paper_trading_logs/trades_*.csv) and the 1-sec
bar data to simulate the filter state at each trade's entry_time.
"""

import numpy as np
import pandas as pd
from scipy import signal as sci_signal
from pathlib import Path
from datetime import datetime, timedelta

# ── Filter constants (exact match to paper_trader.py) ─────────────────────────
VOLATILITY_LOOKBACK   = 300
MAX_VOLATILITY_BP     = 0.45
EMA_PERIODS           = [20, 50, 200]
MIN_TREND_SLOPE_BP    = 0.03
COHERENCE_LOOKBACK    = 300
MIN_COHERENCE         = 0.70
COHERENCE_NPERSEG     = 60
COHERENCE_NOVERLAP    = 30
MAX_XLF_COHERENCE     = 0.20

BASE     = Path(__file__).parent.parent
DATA_DIR = BASE / "1_month_data"
LOGS_DIR = BASE / "paper_trading_logs"

DAYS = {
    "Feb 24": {
        "spy": "spy_1sec_feb24.csv", "qqq": "qqq_1sec_feb24.csv", "xlf": "xlf_1sec_feb24.csv",
        "trades": "trades_2026-02-24.csv",
    },
    "Feb 25": {
        "spy": "spy_1sec_feb25.csv", "qqq": "qqq_1sec_feb25.csv", "xlf": "xlf_1sec_feb25.csv",
        "trades": "trades_2026-02-25.csv",
    },
    "Feb 26": {
        "spy": "spy_1sec_feb26.csv", "qqq": "qqq_1sec_feb26.csv", "xlf": "xlf_1sec_feb26.csv",
        "trades": "trades_2026-02-26.csv",
    },
    "Feb 27": {
        "spy": "spy_1sec_feb27.csv", "qqq": "qqq_1sec_feb27.csv", "xlf": "xlf_1sec_feb27.csv",
        "trades": "trades_2026-02-27.csv",
    },
    "Mar 02": {
        "spy": "spy_1sec_mar02.csv", "qqq": None, "xlf": None,
        "trades": "trades_2026-03-02.csv",
    },
}


def load_1sec(filename):
    """Load 1-sec OHLCV, return (closes_array, datetime_index) sorted."""
    p = DATA_DIR / filename
    if not p.exists():
        return None, None
    df = pd.read_csv(p, parse_dates=["Datetime"])
    df = df.sort_values("Datetime").reset_index(drop=True)
    return df["Close"].astype(float).values, df["Datetime"]


def compute_ema(closes, period):
    alpha = 2.0 / (period + 1)
    ema = np.empty(len(closes))
    ema[0] = closes[0]
    for i in range(1, len(closes)):
        ema[i] = alpha * closes[i] + (1 - alpha) * ema[i - 1]
    return ema


def check_sigma_ema(spy_buf):
    """Returns (pass, sigma_bp, trend_dir, reason)"""
    sigma_bp = None
    if len(spy_buf) >= VOLATILITY_LOOKBACK:
        closes = spy_buf[-VOLATILITY_LOOKBACK:]
        lr = np.diff(np.log(closes))
        lr = lr[np.isfinite(lr)]
        if len(lr) > 10:
            sigma_bp = np.std(lr) * 1e4

    ema_slopes = []
    trend_dir = 0
    if len(spy_buf) >= max(EMA_PERIODS):
        signs = []
        for period in EMA_PERIODS:
            ema = compute_ema(spy_buf, period)
            lb = min(period, len(ema) - 1)
            slope = (ema[-1] - ema[-1-lb]) / ema[-1-lb] * 1e4 / lb if ema[-1-lb] > 0 else 0
            ema_slopes.append((period, slope))
            if abs(slope) >= MIN_TREND_SLOPE_BP:
                signs.append(1 if slope > 0 else -1)
        if signs:
            if all(s > 0 for s in signs):
                trend_dir = 1
            elif all(s < 0 for s in signs):
                trend_dir = -1

    if sigma_bp is not None and sigma_bp > MAX_VOLATILITY_BP and trend_dir == 0:
        return False, sigma_bp, trend_dir, "Choppy"

    return True, sigma_bp, trend_dir, ""


def check_coherence(spy_buf, other_buf, nperseg, noverlap):
    """Returns mean coherence or None."""
    if other_buf is None or len(spy_buf) < COHERENCE_LOOKBACK or len(other_buf) < COHERENCE_LOOKBACK:
        return None
    s = spy_buf[-COHERENCE_LOOKBACK:]
    o = other_buf[-COHERENCE_LOOKBACK:]
    sr = np.diff(np.log(s))
    orr = np.diff(np.log(o))
    ml = min(len(sr), len(orr))
    if ml < nperseg:
        return None
    sr = sr[-ml:]; orr = orr[-ml:]
    v = np.isfinite(sr) & np.isfinite(orr)
    sr = sr[v]; orr = orr[v]
    if len(sr) < nperseg:
        return None
    try:
        f, c = sci_signal.coherence(sr, orr, fs=1.0, nperseg=nperseg, noverlap=noverlap, window='hann')
        mask = (f > 0.001) & (f < 0.3)
        return float(np.mean(c[mask])) if mask.sum() > 0 else None
    except Exception:
        return None


def replay_day(label, cfg):
    spy, spy_dt = load_1sec(cfg["spy"])
    if spy is None:
        return None
    qqq, qqq_dt = load_1sec(cfg["qqq"]) if cfg["qqq"] else (None, None)
    xlf, xlf_dt = load_1sec(cfg["xlf"]) if cfg["xlf"] else (None, None)

    trades_path = LOGS_DIR / cfg["trades"]
    if not trades_path.exists():
        print(f"  ⚠ No trade log: {trades_path.name}")
        return None
    trades = pd.read_csv(trades_path)
    if len(trades) == 0:
        return None

    # Parse trade entry times → convert PT to ET offset (add 3 hours)
    # Trade times are HH:MM:SS in PT. SPY data is ET (-05:00).
    # PT = ET - 3h, so entry 07:08:19 PT = 10:08:19 ET
    date_str = spy_dt.iloc[0].strftime("%Y-%m-%d")  # e.g. 2026-02-24

    results = {"no_filter": [], "sigma_ema": [], "all_filters": []}

    for _, trade in trades.iterrows():
        entry_pt = trade["entry_time"]
        net_pnl  = trade["net_pnl"]

        # Always count for no-filter scenario
        results["no_filter"].append(net_pnl)

        # Convert PT time to ET datetime for lookup in 1-sec data
        try:
            pt_time = datetime.strptime(f"{date_str} {entry_pt}", "%Y-%m-%d %H:%M:%S")
        except ValueError:
            # Try without seconds
            try:
                pt_time = datetime.strptime(f"{date_str} {entry_pt}", "%Y-%m-%d %H:%M")
            except ValueError:
                results["sigma_ema"].append(net_pnl)
                results["all_filters"].append(net_pnl)
                continue

        et_time = pt_time + timedelta(hours=3)

        # Find closest bar index in spy_dt
        # spy_dt has tz info, et_time doesn't — compare by time of day
        et_seconds = et_time.hour * 3600 + et_time.minute * 60 + et_time.second
        bar_seconds = spy_dt.dt.hour * 3600 + spy_dt.dt.minute * 60 + spy_dt.dt.second
        diffs = np.abs(bar_seconds.values - et_seconds)
        idx = int(np.argmin(diffs))

        if idx < max(EMA_PERIODS):
            # Not enough data yet — count as allowed (filters wouldn't have data)
            results["sigma_ema"].append(net_pnl)
            results["all_filters"].append(net_pnl)
            continue

        spy_buf = spy[:idx+1]

        # Check σ + EMA
        sigma_pass, sigma_bp, trend_dir, reason = check_sigma_ema(spy_buf)
        if sigma_pass:
            results["sigma_ema"].append(net_pnl)
        # else: blocked by σ+EMA

        # Check all filters
        if not sigma_pass:
            continue  # blocked by σ+EMA, don't count for all_filters either

        # QQQ coherence
        qqq_buf = qqq[:idx+1] if qqq is not None else None
        qqq_coh = check_coherence(spy_buf, qqq_buf, COHERENCE_NPERSEG, COHERENCE_NOVERLAP)
        if qqq_coh is not None and qqq_coh < MIN_COHERENCE:
            continue  # blocked by QQQ coherence

        # XLF coherence
        xlf_buf = xlf[:idx+1] if xlf is not None else None
        xlf_coh = check_coherence(spy_buf, xlf_buf, COHERENCE_NPERSEG, COHERENCE_NOVERLAP)
        if xlf_coh is not None and xlf_coh > MAX_XLF_COHERENCE:
            continue  # blocked by XLF coherence

        results["all_filters"].append(net_pnl)

    return results


def summarize(pnl_list):
    if not pnl_list:
        return 0, 0, 0.0, "$0"
    total = sum(pnl_list)
    wins = sum(1 for p in pnl_list if p > 0)
    wr = 100 * wins / len(pnl_list) if pnl_list else 0
    return len(pnl_list), wins, wr, f"${total:+,.0f}"


if __name__ == "__main__":
    print("\n" + "="*100)
    print("  P&L REPLAY — No Filters vs σ+EMA Only vs All Filters")
    print(f"  Filters: σ>{MAX_VOLATILITY_BP}bp+flat→block | QQQ coh<{MIN_COHERENCE}→block | XLF coh>{MAX_XLF_COHERENCE}→block")
    print("="*100)

    cumulative = {"no_filter": [], "sigma_ema": [], "all_filters": []}

    header = (
        f"{'Day':<10} "
        f"│{'NO FILTER':^27}│ "
        f"{'σ + EMA ONLY':^27}│ "
        f"{'ALL FILTERS':^27}│"
    )
    subhead = (
        f"{'':10} "
        f"│{'Trades':>5} {'WR':>6} {'Net P&L':>12}   │ "
        f"{'Trades':>5} {'WR':>6} {'Net P&L':>12}   │ "
        f"{'Trades':>5} {'WR':>6} {'Net P&L':>12}   │"
    )
    print(header)
    print(subhead)
    print("-"*100)

    for label, cfg in DAYS.items():
        print(f"  Processing {label}...", end="", flush=True)
        r = replay_day(label, cfg)
        if r is None:
            print(" SKIPPED")
            continue

        for k in cumulative:
            cumulative[k].extend(r[k])

        nf_n, nf_w, nf_wr, nf_pnl = summarize(r["no_filter"])
        se_n, se_w, se_wr, se_pnl = summarize(r["sigma_ema"])
        af_n, af_w, af_wr, af_pnl = summarize(r["all_filters"])

        print(f"\r{label:<10} "
              f"│{nf_n:>5} {nf_wr:>5.1f}% {nf_pnl:>12}   │ "
              f"{se_n:>5} {se_wr:>5.1f}% {se_pnl:>12}   │ "
              f"{af_n:>5} {af_wr:>5.1f}% {af_pnl:>12}   │")

    print("="*100)
    # Cumulative
    nf_n, nf_w, nf_wr, nf_pnl = summarize(cumulative["no_filter"])
    se_n, se_w, se_wr, se_pnl = summarize(cumulative["sigma_ema"])
    af_n, af_w, af_wr, af_pnl = summarize(cumulative["all_filters"])
    print(f"{'TOTAL':<10} "
          f"│{nf_n:>5} {nf_wr:>5.1f}% {nf_pnl:>12}   │ "
          f"{se_n:>5} {se_wr:>5.1f}% {se_pnl:>12}   │ "
          f"{af_n:>5} {af_wr:>5.1f}% {af_pnl:>12}   │")
    print("="*100)

    print("\n  Note: Mar 02 has no QQQ/XLF data → coherence filters can't block → σ+EMA = All Filters")
    print("  Trades 'blocked' = entry_time falls in a window where that filter would have rejected.\n")
