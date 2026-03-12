"""
Regime Analysis — does market choppiness vs trend predict trade outcomes?

Uses 1-second SPY data (from IBKR) resampled to 1-minute bars, then
computes rolling regime metrics at each trade's entry time. No lookahead.

Data sources (all in 1_month_data/):
  - spy_1sec_feb*.csv, spy_1sec_mar*.csv  (IBKR 1-sec bars, ET timestamps)
  - spy_1min_30days_20260220.csv           (yfinance 1-min bars, ET timestamps)

Trade data (all in paper_trading_logs/):
  - trades_2026-*.csv   (entry_time is PACIFIC TIME)

Regime metrics (computed on last N 1-min bars before each entry):
  1. Directional Efficiency: |net move| / sum(|bar moves|)
       1.0 = perfectly trending, 0.0 = perfectly choppy
  2. Linear Regression R²: how well close prices fit a straight line
       1.0 = perfect trend, 0.0 = random noise
  3. Choppiness Ratio: sum(bar ranges) / overall range
       high = choppy, low = trending
"""

import csv
from pathlib import Path
from collections import defaultdict

DATA = Path('1_month_data')
LOGS = Path('paper_trading_logs')

# =========================================================================
# Step 1: Build 1-minute OHLC bars for each date, keyed by Pacific time
# =========================================================================
# All source data is ET. Trade entry times are PT. We convert ET -> PT
# by subtracting 3 hours so everything is in one timezone.

day_bars_pt = defaultdict(dict)  # date_str -> { "HH:MM" (PT) -> {o,h,l,c} }

def load_1sec_files():
    """Load 1-sec IBKR CSVs, resample to 1-min, convert to PT."""
    for fpath in sorted(DATA.glob('spy_1sec_*.csv')):
        minute_agg = defaultdict(list)
        with open(fpath) as f:
            for row in csv.DictReader(f):
                dt = row['Datetime']           # "2026-02-24 09:30:00-05:00"
                d  = dt[:10]                    # "2026-02-24"
                h_et = int(dt[11:13])
                m_et = int(dt[14:16])
                h_pt = h_et - 3                 # ET -> PT
                hhmm_pt = f"{h_pt:02d}:{m_et:02d}"
                minute_agg[(d, hhmm_pt)].append({
                    'o': float(row['Open']),
                    'h': float(row['High']),
                    'l': float(row['Low']),
                    'c': float(row['Close']),
                })
        # Aggregate to 1-min OHLC
        for (d, hhmm), ticks in minute_agg.items():
            day_bars_pt[d][hhmm] = {
                'open':  ticks[0]['o'],
                'high':  max(t['h'] for t in ticks),
                'low':   min(t['l'] for t in ticks),
                'close': ticks[-1]['c'],
            }

def load_1min_yfinance():
    """Load yfinance 1-min CSVs, convert to PT."""
    for fname in ['spy_1min_30days_20260220.csv', 'spy_1min_6months.csv']:
        fpath = DATA / fname
        if not fpath.exists():
            continue
        with open(fpath) as f:
            for row in csv.DictReader(f):
                dt = row.get('Datetime', '')
                if not dt:
                    continue
                d = dt[:10]
                h_et = int(dt[11:13])
                m_et = int(dt[14:16])
                h_pt = h_et - 3
                hhmm_pt = f"{h_pt:02d}:{m_et:02d}"
                if d not in day_bars_pt or hhmm_pt not in day_bars_pt[d]:
                    day_bars_pt[d][hhmm_pt] = {
                        'open':  float(row['Open']),
                        'high':  float(row['High']),
                        'low':   float(row['Low']),
                        'close': float(row['Close']),
                    }

# Load everything
print("Loading 1-sec data...")
load_1sec_files()
print("Loading 1-min yfinance data...")
load_1min_yfinance()

# Convert to sorted bar lists
day_bar_lists = {}
for d in sorted(day_bars_pt.keys()):
    bars = []
    for hhmm in sorted(day_bars_pt[d].keys()):
        b = dict(day_bars_pt[d][hhmm])
        b['time'] = hhmm
        bars.append(b)
    day_bar_lists[d] = bars

# Print data availability for our target dates
print()
print("=" * 80)
print("DATA AVAILABILITY (1-min bars per day, Pacific time)")
print("=" * 80)
target_dates = ['2026-02-19','2026-02-24','2026-02-25','2026-02-26','2026-02-27','2026-03-02']
for d in target_dates:
    bars = day_bar_lists.get(d, [])
    if bars:
        print(f"  {d}: {len(bars):>4} bars  {bars[0]['time']} – {bars[-1]['time']} PT")
    else:
        print(f"  {d}: NO DATA")

# =========================================================================
# Step 2: Regime computation functions
# =========================================================================

def compute_regime(bars, lookback=20):
    """
    Compute regime metrics on the last `lookback` 1-min bars.
    Returns dict with dir_eff, r2, chop — or None.
    """
    window = bars[-lookback:]
    n = len(window)
    if n < 5:
        return None

    closes = [b['close'] for b in window]
    highs  = [b['high']  for b in window]
    lows   = [b['low']   for b in window]

    # 1. Directional efficiency (trend=high, chop=low)
    net_move  = abs(closes[-1] - closes[0])
    bar_moves = sum(abs(closes[i] - closes[i-1]) for i in range(1, n))
    dir_eff   = net_move / bar_moves if bar_moves > 0 else 0.0

    # 2. Linear regression R²
    xs = list(range(n))
    mx = sum(xs) / n
    my = sum(closes) / n
    ssxx = sum((x - mx) ** 2 for x in xs)
    ssxy = sum((x - mx) * (c - my) for x, c in zip(xs, closes))
    ssyy = sum((c - my) ** 2 for c in closes)
    r2   = (ssxy ** 2 / (ssxx * ssyy)) if ssxx * ssyy > 0 else 0.0

    # 3. Choppiness ratio
    total_range = max(highs) - min(lows)
    bar_ranges  = sum(h - l for h, l in zip(highs, lows))
    chop        = bar_ranges / total_range if total_range > 0 else 999.0

    return {'dir_eff': dir_eff, 'r2': r2, 'chop': chop}


def get_bars_before(date_str, entry_hhmm_pt, lookback=20):
    """Return last `lookback` 1-min bars strictly before entry_hhmm_pt."""
    bars = day_bar_lists.get(date_str, [])
    available = [b for b in bars if b['time'] < entry_hhmm_pt]
    return available[-lookback:] if len(available) >= lookback else available


# =========================================================================
# Step 3: Per-trade regime analysis
# =========================================================================

DAYS = [
    ('Feb19', '2026-02-19', 'trades_2026-02-19.csv'),
    ('Feb24', '2026-02-24', 'trades_2026-02-24.csv'),
    ('Feb25', '2026-02-25', 'trades_2026-02-25.csv'),
    ('Feb26', '2026-02-26', 'trades_2026-02-26.csv'),
    ('Feb27', '2026-02-27', 'trades_2026-02-27.csv'),
    ('Mar02', '2026-03-02', 'trades_2026-03-02.csv'),
]

LOOKBACK = 20  # 20-minute rolling window

all_trades = []

print()
print("=" * 95)
print(f"PER-TRADE REGIME at ENTRY (lookback={LOOKBACK} 1-min bars before entry)")
print("=" * 95)
print(f"{'Day':<7} {'Entry':>5} {'DirEff':>7} {'R2':>6} {'Chop':>6} "
      f"{'NetPnL':>9} {'Sig':>5} {'Rgm':<5} Exit")
print("-" * 95)

for label, date_str, trade_file in DAYS:
    trades = list(csv.DictReader(open(LOGS / trade_file)))
    matched = 0
    for t in trades:
        entry_dt  = t['entry_time']        # "07:32:44" (Pacific)
        entry_hhmm = entry_dt[:5]          # "07:32"

        bars = get_bars_before(date_str, entry_hhmm, lookback=LOOKBACK)
        reg  = compute_regime(bars, lookback=LOOKBACK)
        net  = float(t['net_pnl'])
        sig  = float(t['signal_strength'])

        if reg:
            matched += 1
            regime_tag = 'TREND' if reg['dir_eff'] > 0.30 and reg['r2'] > 0.45 else 'CHOP'
            all_trades.append({
                'label': label,
                'entry': entry_hhmm,
                'dir_eff': reg['dir_eff'],
                'r2': reg['r2'],
                'chop': reg['chop'],
                'net_pnl': net,
                'signal': sig,
                'regime': regime_tag,
                'exit_reason': t['exit_reason'],
            })
            # Only print first few + last few per day to keep output readable
            if matched <= 3 or matched == len(trades):
                print(f"{label:<7} {entry_hhmm:>5} {reg['dir_eff']:>7.3f} {reg['r2']:>6.3f} "
                      f"{reg['chop']:>6.2f} {net:>+9.2f} {sig:>5.3f} {regime_tag:<5} "
                      f"{t['exit_reason'][:32]}")
            elif matched == 4:
                print(f"  ... ({len(trades) - 6} more trades) ...")

    total_in_day = sum(1 for a in all_trades if a['label'] == label)
    if matched == 0:
        print(f"{label:<7}  -- no bars matched (check timezone / data coverage)")
    else:
        trend_n = sum(1 for a in all_trades if a['label'] == label and a['regime'] == 'TREND')
        chop_n  = total_in_day - trend_n
        day_net = sum(a['net_pnl'] for a in all_trades if a['label'] == label)
        print(f"{label:<7}  [{matched}/{len(trades)} matched] "
              f"TREND={trend_n} CHOP={chop_n} Day P&L={day_net:+.2f}")
    print()

# =========================================================================
# Step 4: TREND vs CHOP summary
# =========================================================================

trend_trades = [t for t in all_trades if t['regime'] == 'TREND']
chop_trades  = [t for t in all_trades if t['regime'] == 'CHOP']

def summarize(trades, label):
    if not trades:
        print(f"\n  {label}: 0 trades")
        return
    wins    = [t for t in trades if t['net_pnl'] > 0]
    losses  = [t for t in trades if t['net_pnl'] <= 0]
    total   = sum(t['net_pnl'] for t in trades)
    avg     = total / len(trades)
    wr      = len(wins) / len(trades) * 100
    avg_win = sum(t['net_pnl'] for t in wins) / len(wins) if wins else 0
    avg_los = sum(t['net_pnl'] for t in losses) / len(losses) if losses else 0
    print(f"\n  {label}:")
    print(f"    Trades: {len(trades):3d}  WR: {wr:5.1f}%  Avg: {avg:+8.2f}  "
          f"Total: {total:+9.2f}")
    print(f"    AvgWin: {avg_win:+8.2f}  AvgLoss: {avg_los:+8.2f}  "
          f"ProfitFactor: {abs(sum(t['net_pnl'] for t in wins) / sum(t['net_pnl'] for t in losses)):.2f}" if losses else "")

print()
print("=" * 80)
print("REGIME SUMMARY: TREND vs CHOP")
print(f"Classification: dir_eff > 0.30 AND R^2 > 0.45 => TREND, else CHOP")
print("=" * 80)
summarize(trend_trades, "TREND regime")
summarize(chop_trades,  "CHOP  regime")

# =========================================================================
# Step 5: Bucket analysis
# =========================================================================

def print_buckets(field, title, buckets):
    print(f"\n{'=' * 70}")
    print(title)
    print(f"{'=' * 70}")
    print(f"  {'Bucket':<14} {'N':>5} {'WR':>6} {'Avg P&L':>9} {'Total':>10}")
    print(f"  {'-' * 48}")
    for lo, hi in buckets:
        group = [t for t in all_trades if lo <= t[field] < hi]
        if not group:
            continue
        wins  = sum(1 for t in group if t['net_pnl'] > 0)
        total = sum(t['net_pnl'] for t in group)
        avg   = total / len(group)
        wr    = wins / len(group) * 100
        print(f"  {lo:.2f} - {hi:.2f}   {len(group):>5} {wr:>5.1f}% {avg:>+9.2f} {total:>+10.2f}")

print_buckets('dir_eff', 'DIRECTIONAL EFFICIENCY BUCKETS',
              [(0.0, 0.05), (0.05, 0.10), (0.10, 0.20), (0.20, 0.30),
               (0.30, 0.45), (0.45, 0.60), (0.60, 1.01)])

print_buckets('r2', 'R-SQUARED BUCKETS',
              [(0.0, 0.05), (0.05, 0.10), (0.10, 0.20), (0.20, 0.40),
               (0.40, 0.60), (0.60, 0.80), (0.80, 1.01)])

print_buckets('chop', 'CHOPPINESS BUCKETS (lower = more trending)',
              [(0.0, 5.0), (5.0, 8.0), (8.0, 12.0), (12.0, 16.0),
               (16.0, 20.0), (20.0, 30.0), (30.0, 999.0)])

# =========================================================================
# Step 6: Pearson correlations
# =========================================================================

def pearson(xs, ys):
    n = len(xs)
    if n < 3:
        return 0
    mx, my = sum(xs)/n, sum(ys)/n
    num = sum((x-mx)*(y-my) for x, y in zip(xs, ys))
    den = (sum((x-mx)**2 for x in xs) * sum((y-my)**2 for y in ys)) ** 0.5
    return num / den if den > 0 else 0

if all_trades:
    pnls     = [t['net_pnl'] for t in all_trades]
    dir_effs = [t['dir_eff'] for t in all_trades]
    r2s      = [t['r2']      for t in all_trades]
    chops    = [t['chop']    for t in all_trades]
    signals  = [t['signal']  for t in all_trades]

    print(f"\n{'=' * 70}")
    print("PEARSON CORRELATIONS vs NET P&L")
    print(f"{'=' * 70}")
    print(f"  dir_eff  vs net_pnl : r = {pearson(dir_effs, pnls):+.4f}")
    print(f"  R^2      vs net_pnl : r = {pearson(r2s, pnls):+.4f}")
    print(f"  chop     vs net_pnl : r = {pearson(chops, pnls):+.4f}")
    print(f"  signal   vs net_pnl : r = {pearson(signals, pnls):+.4f}  (baseline for comparison)")

    # Also test with different lookbacks
    print(f"\n{'=' * 70}")
    print("SENSITIVITY: DIR_EFF CORRELATION AT DIFFERENT LOOKBACK WINDOWS")
    print(f"{'=' * 70}")
    for lb in [5, 10, 15, 20, 30, 40, 60]:
        lb_trades = []
        for label, date_str, trade_file in DAYS:
            trades = list(csv.DictReader(open(LOGS / trade_file)))
            for t in trades:
                entry_hhmm = t['entry_time'][:5]
                bars = get_bars_before(date_str, entry_hhmm, lookback=lb)
                reg = compute_regime(bars, lookback=lb)
                if reg:
                    lb_trades.append((reg['dir_eff'], float(t['net_pnl'])))
        if len(lb_trades) >= 10:
            xs, ys = zip(*lb_trades)
            r = pearson(list(xs), list(ys))
            n_trend = sum(1 for x, _ in lb_trades if x > 0.30)
            print(f"  lookback={lb:2d}min: r={r:+.4f}  (n={len(lb_trades)}, "
                  f"trend(>0.30)={n_trend})")

print(f"\nTotal trades analyzed: {len(all_trades)}")
