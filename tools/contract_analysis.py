#!/usr/bin/env python3
"""Analyze AM vs PM contract characteristics for Mar 11 and Mar 10."""

import pandas as pd
import numpy as np
from pathlib import Path

BASE = Path(__file__).resolve().parent.parent

def analyze_day(trades_path, date_str, trade_date):
    t = pd.read_csv(trades_path)
    if t.empty:
        print(f"  No trades for {date_str}")
        return t

    # Parse time
    def to_hour(ts):
        parts = str(ts).split(':')
        return int(parts[0]) + int(parts[1])/60 + float(parts[2].split('.')[0] if '.' not in parts[2] else parts[2])/3600
    t['hour'] = t['entry_time'].apply(to_hour)

    # DTE
    t['exp_date'] = pd.to_datetime(t['expiration'].astype(str), format='%Y%m%d')
    t['dte'] = (t['exp_date'] - pd.Timestamp(trade_date)).dt.days

    # Moneyness: negative = ITM, positive = OTM
    t['moneyness_pct'] = np.where(
        t['direction'] == 'call',
        (t['strike'] - t['spy_entry']) / t['spy_entry'] * 100,
        (t['spy_entry'] - t['strike']) / t['spy_entry'] * 100
    )

    # Delta as % of mark — key metric for "how much SPY move kills the contract"
    t['abs_delta'] = t['entry_delta'].abs()
    t['delta_per_dollar'] = t['abs_delta'] / t['entry_mark']  # delta points per $1 premium
    # What % of premium is lost per $0.10 SPY adverse move?
    # loss = delta * $0.10 per contract.  As % of mark: delta * 0.10 / mark * 100
    t['pct_loss_per_10c'] = t['abs_delta'] * 0.10 / t['entry_mark'] * 100

    # Spread as % of mark
    t['spread'] = t['entry_ask'] - t['entry_bid']
    t['spread_pct'] = t['spread'] / t['entry_mark'] * 100

    # Gamma * 100 / mark — gamma risk as % of premium
    t['gamma_dollar'] = t['entry_gamma'] * 100  # rough: gamma gives delta change per $1 SPY
    
    return t


def print_comparison(t, date_str, cut_hour=10.0):
    n = len(t)
    t['session'] = np.where(t['hour'] < cut_hour, f'Morning (<{int(cut_hour)}AM)', f'Afternoon (>={int(cut_hour)}AM)')

    print(f"\n{'='*85}")
    print(f"  {date_str} — CONTRACT ANALYSIS: MORNING vs AFTERNOON (cut at {int(cut_hour)}:00 PT)")
    print(f"{'='*85}")

    for session in [f'Morning (<{int(cut_hour)}AM)', f'Afternoon (>={int(cut_hour)}AM)']:
        g = t[t['session'] == session]
        if len(g) == 0:
            continue
        gn = len(g)
        wr = (g['net_pnl'] > 0).sum() / gn * 100
        pnl = g['net_pnl'].sum()
        gw = g.loc[g['net_pnl'] > 0, 'net_pnl'].sum()
        gl = abs(g.loc[g['net_pnl'] < 0, 'net_pnl'].sum())
        pf = gw / gl if gl > 0.01 else float('inf')

        print(f"\n  ┌─ {session} ─────────────────────────────────────────────")
        print(f"  │ Trades: {gn}   WR: {wr:.1f}%   P&L: ${pnl:,.2f}   PF: {pf:.2f}")
        print(f"  │")
        print(f"  │ CONTRACT SELECTION:")
        for dte in sorted(g['dte'].unique()):
            sub = g[g['dte'] == dte]
            sub_pnl = sub['net_pnl'].sum()
            sub_wr = (sub['net_pnl'] > 0).sum() / len(sub) * 100
            print(f"  │   DTE {dte}: {len(sub):>3} trades ({len(sub)/gn*100:.0f}%)  "
                  f"P&L ${sub_pnl:>8,.2f}  WR {sub_wr:.1f}%  "
                  f"avg mark ${sub['entry_mark'].mean():.2f}")
        print(f"  │")
        print(f"  │ GREEKS AT ENTRY (averages):")
        print(f"  │   |Delta|:     {g['abs_delta'].mean():.4f}")
        print(f"  │   Gamma:       {g['entry_gamma'].mean():.4f}")
        print(f"  │   IV:          {g['entry_iv'].mean():.3f}")
        print(f"  │   Mark:        ${g['entry_mark'].mean():.2f}")
        print(f"  │")
        print(f"  │ RISK METRICS:")
        print(f"  │   Delta/Mark:  {g['delta_per_dollar'].mean():.3f}  (delta per $1 premium)")
        print(f"  │   %Loss/10¢:   {g['pct_loss_per_10c'].mean():.2f}%  (premium lost per $0.10 SPY move)")
        print(f"  │   Spread %:    {g['spread_pct'].mean():.1f}% of mark")
        print(f"  │   Moneyness:   {g['moneyness_pct'].mean():.2f}% OTM")
        print(f"  │")
        print(f"  │ HOLD & EXIT:")
        print(f"  │   Avg hold:    {g['hold_seconds'].mean():.0f}s  (median {g['hold_seconds'].median():.0f}s)")
        stops = g[g['exit_reason'].str.contains('Stop Loss', na=False)]
        trails = g[g['exit_reason'].str.contains('Trailing', na=False)]
        print(f"  │   Stop outs:   {len(stops)} ({len(stops)/gn*100:.0f}%)  P&L ${stops['net_pnl'].sum():,.2f}")
        print(f"  │   Trail stops: {len(trails)} ({len(trails)/gn*100:.0f}%)  P&L ${trails['net_pnl'].sum():,.2f}")
        print(f"  └────────────────────────────────────────────────────────")

    # ─── DTE-specific AM vs PM comparison ───
    print(f"\n{'─'*85}")
    print(f"  DTE × SESSION CROSS-TAB")
    print(f"{'─'*85}")
    print(f"  {'DTE':<5} {'Session':<22} {'N':>4} {'P&L':>9} {'WR':>6} {'Mark':>6} {'|Δ|':>6} {'Δ/Mk':>6} {'%/10¢':>6} {'γ':>7}")
    for dte in sorted(t['dte'].unique()):
        for session in [f'Morning (<{int(cut_hour)}AM)', f'Afternoon (>={int(cut_hour)}AM)']:
            g = t[(t['dte'] == dte) & (t['session'] == session)]
            if len(g) == 0:
                continue
            wr = (g['net_pnl'] > 0).sum() / len(g) * 100
            print(f"  {dte:<5} {session:<22} {len(g):>4} ${g['net_pnl'].sum():>8,.2f} "
                  f"{wr:>5.1f}% ${g['entry_mark'].mean():>5.2f} "
                  f"{g['abs_delta'].mean():>5.3f} {g['delta_per_dollar'].mean():>5.2f} "
                  f"{g['pct_loss_per_10c'].mean():>5.2f}% {g['entry_gamma'].mean():>7.4f}")

    # ─── Hourly profile ───
    print(f"\n{'─'*85}")
    print(f"  HALF-HOUR PROFILE")
    print(f"{'─'*85}")
    print(f"  {'Time':<8} {'N':>3} {'DTE':>4} {'Mark':>6} {'|Δ|':>6} {'Δ/Mk':>5} {'γ':>7} {'IV':>6} "
          f"{'Spr%':>5} {'WR':>5} {'P&L':>9}")
    
    for h_start_m in range(510, 780, 30):  # 8:30 to 12:30 in 30min steps
        h_start = h_start_m / 60
        h_end = h_start + 0.5
        mask = (t['hour'] >= h_start) & (t['hour'] < h_end)
        g = t[mask]
        if len(g) == 0:
            continue
        wr = (g['net_pnl'] > 0).sum() / len(g) * 100
        label = f"{int(h_start)}:{int((h_start%1)*60):02d}"
        print(f"  {label:<8} {len(g):>3} {g['dte'].mean():>4.1f} "
              f"${g['entry_mark'].mean():>5.2f} {g['abs_delta'].mean():>5.3f} "
              f"{g['delta_per_dollar'].mean():>4.2f} {g['entry_gamma'].mean():>7.4f} "
              f"{g['entry_iv'].mean():>5.3f} {g['spread_pct'].mean():>4.1f}% "
              f"{wr:>4.0f}% ${g['net_pnl'].sum():>8,.2f}")

    return t


# ─── Run for Mar 11 ───
print("\n" + "█" * 85)
print("█  MARCH 11, 2026 — FIRST DAY WITH σ ≤ 0.40 FILTER")
print("█" * 85)
t11 = analyze_day(BASE / 'pi_logs/2026-03-11/trades_2026-03-11.csv', '2026-03-11', '2026-03-11')
if not t11.empty:
    print_comparison(t11, 'Mar 11')

# ─── Run for Mar 10 ───
print("\n\n" + "█" * 85)
print("█  MARCH 10, 2026 — COMPARISON DAY (σ ≤ 0.45 FILTER)")
print("█" * 85)
t10 = analyze_day(BASE / 'pi_logs/2026-03-10/trades_2026-03-10.csv', '2026-03-10', '2026-03-10')
if not t10.empty:
    print_comparison(t10, 'Mar 10')

# ─── Cross-day 0DTE analysis ───
print("\n\n" + "=" * 85)
print("  0DTE SPECIFIC: MAR 10 vs MAR 11")
print("=" * 85)

for label, t_df, dstr in [('Mar 10', t10, '2026-03-10'), ('Mar 11', t11, '2026-03-11')]:
    if t_df.empty:
        continue
    zero = t_df[t_df['dte'] == 0]
    nonzero = t_df[t_df['dte'] > 0]
    print(f"\n  {label}:")
    if len(zero) > 0:
        zwr = (zero['net_pnl'] > 0).sum() / len(zero) * 100
        print(f"    0DTE:  {len(zero):>3} trades  P&L ${zero['net_pnl'].sum():>8,.2f}  WR {zwr:.1f}%  "
              f"avg mark ${zero['entry_mark'].mean():.2f}  |Δ| {zero['abs_delta'].mean():.3f}  "
              f"Δ/Mk {zero['delta_per_dollar'].mean():.2f}  γ {zero['entry_gamma'].mean():.4f}")
    if len(nonzero) > 0:
        nwr = (nonzero['net_pnl'] > 0).sum() / len(nonzero) * 100
        print(f"    1+DTE: {len(nonzero):>3} trades  P&L ${nonzero['net_pnl'].sum():>8,.2f}  WR {nwr:.1f}%  "
              f"avg mark ${nonzero['entry_mark'].mean():.2f}  |Δ| {nonzero['abs_delta'].mean():.3f}  "
              f"Δ/Mk {nonzero['delta_per_dollar'].mean():.2f}  γ {nonzero['entry_gamma'].mean():.4f}")

    # 0DTE AM vs PM
    if len(zero) > 0:
        zero_am = zero[zero['hour'] < 10]
        zero_pm = zero[zero['hour'] >= 10]
        if len(zero_am) > 0:
            zaw = (zero_am['net_pnl'] > 0).sum() / len(zero_am) * 100
            print(f"    0DTE AM: {len(zero_am):>3} trades  P&L ${zero_am['net_pnl'].sum():>8,.2f}  WR {zaw:.1f}%  "
                  f"Δ/Mk {zero_am['delta_per_dollar'].mean():.2f}")
        if len(zero_pm) > 0:
            zpw = (zero_pm['net_pnl'] > 0).sum() / len(zero_pm) * 100
            print(f"    0DTE PM: {len(zero_pm):>3} trades  P&L ${zero_pm['net_pnl'].sum():>8,.2f}  WR {zpw:.1f}%  "
                  f"Δ/Mk {zero_pm['delta_per_dollar'].mean():.2f}")
