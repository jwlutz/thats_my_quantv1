#!/usr/bin/env python3
"""
Analyze impact of QQQ coherence filter on Mar 10 trades.

Cross-references trade entry times with signal-level QQQ coherence values
to determine which trades would have been blocked at various thresholds.
"""

import csv
import sys
from datetime import datetime, timedelta
from collections import defaultdict

TRADES_FILE = "pi_logs/2026-03-10/trades_2026-03-10.csv"
SIGNALS_FILE = "pi_logs/2026-03-10/signals_2026-03-10.csv"

# Old QQQ coherence threshold that was in place
QQQ_THRESHOLD = 0.70  # MIN_COHERENCE was 0.70 — blocked when coherence < 0.70

def load_trades(path):
    with open(path) as f:
        return list(csv.DictReader(f))

def load_signals(path):
    with open(path) as f:
        return list(csv.DictReader(f))

def find_coherence_at_trade(trade_entry_time, signals):
    """
    Find the QQQ and XLF coherence value closest to trade entry time.
    Signals are logged every second; trade times should match closely.
    """
    # Parse trade entry time (format: HH:MM:SS)
    entry_str = trade_entry_time.strip()
    
    best_signal = None
    best_delta = float('inf')
    
    for sig in signals:
        sig_time = sig['time'].strip()
        # Only compare HH:MM:SS
        if len(sig_time) >= 8:
            sig_time = sig_time[:8]
        if len(entry_str) >= 8:
            entry_cmp = entry_str[:8]
        else:
            entry_cmp = entry_str
            
        try:
            t1 = datetime.strptime(entry_cmp, "%H:%M:%S")
            t2 = datetime.strptime(sig_time, "%H:%M:%S")
            delta = abs((t1 - t2).total_seconds())
            if delta < best_delta:
                best_delta = delta
                best_signal = sig
        except:
            continue
    
    if best_signal and best_delta <= 5:  # within 5 seconds
        return {
            'qqq_coherence': float(best_signal.get('coherence', 0)),
            'xlf_coherence': float(best_signal.get('xlf_coherence', 0)),
            'signal_time': best_signal['time'],
            'action': best_signal.get('action', ''),
            'reason': best_signal.get('reason', ''),
            'volatility_bp': float(best_signal.get('volatility_bp', 0)),
            'ema_trend': best_signal.get('ema_trend', ''),
            'match_delta': best_delta,
        }
    return None


def main():
    trades = load_trades(TRADES_FILE)
    signals = load_signals(SIGNALS_FILE)
    
    print(f"Loaded {len(trades)} trades, {len(signals)} signals")
    print("=" * 80)
    
    # ---- First: Today's actual results (no QQQ filter) ----
    total_pnl = sum(float(t['net_pnl']) for t in trades)
    wins = [t for t in trades if float(t['net_pnl']) > 0]
    losses = [t for t in trades if float(t['net_pnl']) <= 0]
    
    print(f"\n📊 ACTUAL RESULTS (no QQQ coherence filter)")
    print(f"   Trades: {len(trades)} | W/L: {len(wins)}/{len(losses)} | WR: {len(wins)/len(trades)*100:.1f}%")
    print(f"   Net P&L: ${total_pnl:+,.2f}")
    if losses:
        pf = abs(sum(float(t['net_pnl']) for t in wins) / sum(float(t['net_pnl']) for t in losses))
        print(f"   Profit Factor: {pf:.2f}")
    
    # ---- Match each trade to its coherence value ----
    trade_coherences = []
    unmatched = 0
    
    for t in trades:
        coh = find_coherence_at_trade(t['entry_time'], signals)
        if coh:
            trade_coherences.append({
                'trade': t,
                'qqq_coh': coh['qqq_coherence'],
                'xlf_coh': coh['xlf_coherence'],
                'vol_bp': coh['volatility_bp'],
                'ema_trend': coh['ema_trend'],
            })
        else:
            unmatched += 1
            # Still include with NaN coherence so we don't lose trades
            trade_coherences.append({
                'trade': t,
                'qqq_coh': None,
                'xlf_coh': None,
                'vol_bp': None,
                'ema_trend': None,
            })
    
    print(f"\n   Matched {len(trade_coherences) - unmatched}/{len(trades)} trades to signal coherence values")
    if unmatched:
        print(f"   ⚠️  {unmatched} trades could not be matched to signals")
    
    # ---- QQQ coherence distribution across trades ----
    matched_cohs = [tc['qqq_coh'] for tc in trade_coherences if tc['qqq_coh'] is not None]
    if matched_cohs:
        print(f"\n📈 QQQ COHERENCE DISTRIBUTION (at trade entry times)")
        print(f"   Mean: {sum(matched_cohs)/len(matched_cohs):.3f}")
        print(f"   Min:  {min(matched_cohs):.3f}")
        print(f"   Max:  {max(matched_cohs):.3f}")
        
        # Histogram
        buckets = defaultdict(int)
        for c in matched_cohs:
            bucket = round(c * 10) / 10  # round to nearest 0.1
            buckets[bucket] += 1
        
        print(f"\n   Histogram (coherence at trade entry):")
        for b in sorted(buckets.keys()):
            bar = "█" * buckets[b]
            print(f"   {b:.1f}: {bar} ({buckets[b]})")
    
    # ---- Sweep QQQ thresholds ----
    print(f"\n{'=' * 80}")
    print(f"🔍 QQQ COHERENCE THRESHOLD SWEEP")
    print(f"   (Old filter: block trades when QQQ coherence < threshold)")
    print(f"{'=' * 80}")
    
    thresholds = [0.0, 0.30, 0.40, 0.50, 0.60, 0.70, 0.80, 0.90]
    
    print(f"\n   {'Threshold':>10s} | {'Trades':>7s} | {'Blocked':>8s} | {'W/L':>8s} | {'WR':>7s} | {'Net P&L':>10s} | {'PF':>6s}")
    print(f"   {'-'*10}-+-{'-'*7}-+-{'-'*8}-+-{'-'*8}-+-{'-'*7}-+-{'-'*10}-+-{'-'*6}")
    
    for thresh in thresholds:
        # Trades that PASS the filter (coherence >= threshold)
        passing = []
        blocked = []
        for tc in trade_coherences:
            if tc['qqq_coh'] is None:
                passing.append(tc)  # can't evaluate, keep it
            elif tc['qqq_coh'] >= thresh:
                passing.append(tc)
            else:
                blocked.append(tc)
        
        pass_pnl = sum(float(tc['trade']['net_pnl']) for tc in passing)
        block_pnl = sum(float(tc['trade']['net_pnl']) for tc in blocked)
        pass_wins = [tc for tc in passing if float(tc['trade']['net_pnl']) > 0]
        pass_losses = [tc for tc in passing if float(tc['trade']['net_pnl']) <= 0]
        wr = len(pass_wins) / len(passing) * 100 if passing else 0
        
        if pass_losses:
            gross_w = sum(float(tc['trade']['net_pnl']) for tc in pass_wins)
            gross_l = abs(sum(float(tc['trade']['net_pnl']) for tc in pass_losses))
            pf = gross_w / gross_l if gross_l else float('inf')
        else:
            pf = float('inf')
        
        pf_str = f"{pf:.2f}" if pf < 100 else "∞"
        marker = " ◄ OLD" if thresh == 0.70 else (" ◄ NOW" if thresh == 0.0 else "")
        
        print(f"   {'≥' + f'{thresh:.2f}':>10s} | {len(passing):>7d} | {len(blocked):>8d} | "
              f"{len(pass_wins)}W/{len(pass_losses)}L | {wr:>6.1f}% | ${pass_pnl:>+9,.2f} | {pf_str:>6s}{marker}")
    
    # ---- Show blocked trades at the 0.70 threshold ----
    print(f"\n{'=' * 80}")
    print(f"📋 TRADES THAT WOULD HAVE BEEN BLOCKED AT QQQ ≥ 0.70")
    print(f"{'=' * 80}")
    
    blocked_70 = [tc for tc in trade_coherences 
                  if tc['qqq_coh'] is not None and tc['qqq_coh'] < 0.70]
    passed_70 = [tc for tc in trade_coherences 
                 if tc['qqq_coh'] is None or tc['qqq_coh'] >= 0.70]
    
    blocked_pnl = sum(float(tc['trade']['net_pnl']) for tc in blocked_70)
    blocked_wins = sum(1 for tc in blocked_70 if float(tc['trade']['net_pnl']) > 0)
    blocked_losses = sum(1 for tc in blocked_70 if float(tc['trade']['net_pnl']) <= 0)
    
    print(f"\n   Would block {len(blocked_70)} of {len(trades)} trades ({len(blocked_70)/len(trades)*100:.0f}%)")
    print(f"   Blocked P&L: ${blocked_pnl:+,.2f} (W/L: {blocked_wins}/{blocked_losses})")
    print(f"   → If positive, blocking them HURTS. If negative, blocking them HELPS.\n")
    
    for i, tc in enumerate(blocked_70, 1):
        t = tc['trade']
        pnl = float(t['net_pnl'])
        mark = "W" if pnl > 0 else "L"
        print(f"   #{i:2d} [{mark}] {t['entry_time'][:8]} {t['direction']:4s} ${t['strike']} "
              f"x{t['contracts']} | ${pnl:+8.2f} | QQQ coh={tc['qqq_coh']:.3f} | {t['exit_reason']}")
    
    # ---- Final comparison ----
    print(f"\n{'=' * 80}")
    print(f"📊 FINAL COMPARISON: TODAY WITH vs WITHOUT QQQ FILTER")
    print(f"{'=' * 80}")
    
    actual_pnl = total_pnl
    filtered_pnl = sum(float(tc['trade']['net_pnl']) for tc in passed_70)
    filtered_wins = sum(1 for tc in passed_70 if float(tc['trade']['net_pnl']) > 0)
    filtered_losses = sum(1 for tc in passed_70 if float(tc['trade']['net_pnl']) <= 0)
    filtered_wr = filtered_wins / len(passed_70) * 100 if passed_70 else 0
    
    print(f"\n   {'':20s} | {'No QQQ Filter':>15s} | {'QQQ ≥ 0.70':>15s} | {'Difference':>12s}")
    print(f"   {'':20s} | {'(ACTUAL TODAY)':>15s} | {'(HYPOTHETICAL)':>15s} |")
    print(f"   {'-'*20}-+-{'-'*15}-+-{'-'*15}-+-{'-'*12}")
    print(f"   {'Trades':20s} | {len(trades):>15d} | {len(passed_70):>15d} | {len(passed_70)-len(trades):>+12d}")
    print(f"   {'Win Rate':20s} | {len(wins)/len(trades)*100:>14.1f}% | {filtered_wr:>14.1f}% | {filtered_wr - len(wins)/len(trades)*100:>+11.1f}%")
    print(f"   {'Net P&L':20s} | ${actual_pnl:>+14,.2f} | ${filtered_pnl:>+14,.2f} | ${filtered_pnl - actual_pnl:>+11,.2f}")
    
    if blocked_pnl > 0:
        print(f"\n   ⚠️  QQQ filter would have REMOVED ${blocked_pnl:+,.2f} of profitable trades")
        print(f"   → Keeping QQQ filter OFF was the right call today")
    elif blocked_pnl < 0:
        print(f"\n   ℹ️  QQQ filter would have AVOIDED ${abs(blocked_pnl):,.2f} in losses")
        print(f"   → QQQ filter would have helped today")
    else:
        print(f"\n   → QQQ filter would have made no difference to P&L")


if __name__ == "__main__":
    main()
