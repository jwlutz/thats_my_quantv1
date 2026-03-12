#!/usr/bin/env python3
"""
Verify that replay_trader.py trade prices match the actual options snapshots.

Snapshots are in PACIFIC time (filename HHMM is PT).
Replay trader logs are in EASTERN time.
PT + 3 hours = ET, so ET - 3 hours = PT.

For trades whose entry or exit falls exactly on a 5-minute mark (in ET),
we can look up the corresponding snapshot (ET - 3h = PT) and compare directly.

For trades between snapshots, we verify the interpolated value is between
the two bracketing snapshots.
"""

import pandas as pd
import os
import glob
from datetime import datetime, timedelta

SNAPSHOT_BASE = "/Users/nate/Options_data/intraday"
DATE = "2026-02-12"
DATE_COMPACT = "20260212"
TRADE_LOG = "/Users/nate/quant/thats_my_quantv1/paper_trading_logs/trades_2026-02-12_replay.csv"

# ── Load trade log ──────────────────────────────────────────────────
trades = pd.read_csv(TRADE_LOG)
print(f"Loaded {len(trades)} trades from replay log\n")

# ── Discover available snapshots for this date ──────────────────────
snapshot_files = sorted(glob.glob(f"{SNAPSHOT_BASE}/*//{DATE}//SPY_options_{DATE_COMPACT}_*.csv"))
snapshot_times_pt = {}  # PT HHMM -> filepath
for f in snapshot_files:
    basename = os.path.basename(f)  # SPY_options_20260212_1005.csv
    hhmm = basename.split("_")[-1].replace(".csv", "")
    snapshot_times_pt[hhmm] = f

print(f"Found {len(snapshot_times_pt)} snapshots for {DATE}")
print(f"  PT range: {min(snapshot_times_pt.keys())} - {max(snapshot_times_pt.keys())}")
print()

def pt_to_et(hhmm_pt):
    """Convert Pacific HHMM string to Eastern HHMM string (+3h)"""
    h = int(hhmm_pt[:2]) + 3
    m = int(hhmm_pt[2:])
    return f"{h:02d}{m:02d}"

def et_to_pt(hhmm_et):
    """Convert Eastern HHMM string to Pacific HHMM string (-3h)"""
    h = int(hhmm_et[:2]) - 3
    m = int(hhmm_et[2:])
    return f"{h:02d}{m:02d}"

def time_to_hhmm(t_str):
    """Convert 'HH:MM:SS' to 'HHMM'"""
    parts = t_str.split(":")
    return f"{parts[0]}{parts[1]}"

def hhmm_to_minutes(hhmm):
    """Convert HHMM to total minutes for comparison"""
    return int(hhmm[:2]) * 60 + int(hhmm[2:])

def find_bracketing_snapshots_et(et_hhmm):
    """Find the two snapshots (before, after) that bracket a given ET time.
    Returns (before_pt_hhmm, after_pt_hhmm) or (exact_pt_hhmm, None) if exact match."""
    pt_hhmm = et_to_pt(et_hhmm)
    pt_minutes = hhmm_to_minutes(pt_hhmm)
    
    available_pt = sorted(snapshot_times_pt.keys())
    
    # Check exact match
    if pt_hhmm in snapshot_times_pt:
        return pt_hhmm, None  # exact match
    
    before = None
    after = None
    for s in available_pt:
        s_min = hhmm_to_minutes(s)
        if s_min <= pt_minutes:
            before = s
        if s_min > pt_minutes and after is None:
            after = s
    
    return before, after

def load_snapshot(pt_hhmm):
    """Load a snapshot CSV and return as DataFrame."""
    filepath = snapshot_times_pt.get(pt_hhmm)
    if filepath is None:
        return None
    return pd.read_csv(filepath)

def find_option_in_snapshot(df, strike, option_type, expiration=None):
    """Find a specific option in a snapshot DataFrame."""
    type_char = 'P' if option_type.lower() == 'put' else 'C'
    mask = (df['strike'] == strike) & (df['type'] == type_char)
    if expiration is not None:
        mask = mask & (df['expiration'] == expiration)
    matches = df[mask]
    if len(matches) == 0:
        return None
    return matches.iloc[0]


# ── Check each trade ────────────────────────────────────────────────
print("=" * 100)
print("TRADE VERIFICATION: Replay prices vs. raw snapshots")
print("=" * 100)

issues_found = 0

for idx, trade in trades.iterrows():
    trade_num = idx + 1
    entry_time = trade['entry_time']
    exit_time = trade['exit_time']
    direction = trade['direction']
    strike = trade['strike']
    expiration = trade['expiration']
    entry_mark = trade['entry_mark']
    exit_mark = trade['exit_mark']
    entry_bid = trade['entry_bid']
    entry_ask = trade['entry_ask']
    exit_bid = trade['exit_bid']
    exit_ask = trade['exit_ask']
    hold = trade['hold_seconds']
    exit_reason = trade['exit_reason']
    
    entry_hhmm = time_to_hhmm(entry_time)
    exit_hhmm = time_to_hhmm(exit_time)
    
    print(f"\n{'─' * 100}")
    print(f"Trade #{trade_num}: {direction.upper()} ${strike} exp={expiration}")
    print(f"  Entry: {entry_time} ET | Exit: {exit_time} ET | Hold: {hold}s | {exit_reason}")
    print(f"  Logged entry: bid={entry_bid:.4f} ask={entry_ask:.4f} mark={entry_mark:.4f}")
    print(f"  Logged exit:  bid={exit_bid:.4f} ask={exit_ask:.4f} mark={exit_mark:.4f}")
    
    # ── Verify ENTRY ──
    before_pt, after_pt = find_bracketing_snapshots_et(entry_hhmm)
    
    if before_pt and after_pt is None:
        # Exact snapshot match
        snap = load_snapshot(before_pt)
        opt = find_option_in_snapshot(snap, strike, direction, expiration)
        if opt is not None:
            snap_bid = opt['bid']
            snap_ask = opt['ask']
            snap_mid = (snap_bid + snap_ask) / 2
            print(f"  ENTRY snapshot ({before_pt} PT = {pt_to_et(before_pt)} ET): "
                  f"bid={snap_bid:.4f} ask={snap_ask:.4f} mid={snap_mid:.4f}")
            if abs(entry_mark - snap_mid) > 0.50:
                print(f"  ⚠️  ENTRY MISMATCH: logged mark={entry_mark:.4f} vs snapshot mid={snap_mid:.4f} "
                      f"(diff={entry_mark - snap_mid:+.4f})")
                issues_found += 1
            else:
                print(f"  ✅ ENTRY OK (diff={entry_mark - snap_mid:+.4f})")
        else:
            print(f"  ⚠️  Strike {strike} {direction} exp={expiration} NOT FOUND in snapshot {before_pt} PT")
            issues_found += 1
    elif before_pt and after_pt:
        # Between two snapshots — verify interpolation is reasonable
        snap_before = load_snapshot(before_pt)
        snap_after = load_snapshot(after_pt)
        opt_before = find_option_in_snapshot(snap_before, strike, direction, expiration)
        opt_after = find_option_in_snapshot(snap_after, strike, direction, expiration)
        
        if opt_before is not None and opt_after is not None:
            mid_before = (opt_before['bid'] + opt_before['ask']) / 2
            mid_after = (opt_after['bid'] + opt_after['ask']) / 2
            lo = min(mid_before, mid_after)
            hi = max(mid_before, mid_after)
            # Allow 20% tolerance beyond the bracket for time interpolation
            tolerance = max(0.10, (hi - lo) * 0.20)
            
            print(f"  ENTRY between snapshots:")
            print(f"    Before ({before_pt} PT = {pt_to_et(before_pt)} ET): "
                  f"bid={opt_before['bid']:.4f} ask={opt_before['ask']:.4f} mid={mid_before:.4f}")
            print(f"    After  ({after_pt} PT = {pt_to_et(after_pt)} ET): "
                  f"bid={opt_after['bid']:.4f} ask={opt_after['ask']:.4f} mid={mid_after:.4f}")
            
            if entry_mark < lo - tolerance or entry_mark > hi + tolerance:
                print(f"  ⚠️  ENTRY INTERPOLATION SUSPECT: mark={entry_mark:.4f} vs range "
                      f"[{lo:.4f}, {hi:.4f}] (tolerance ±{tolerance:.4f})")
                issues_found += 1
            else:
                print(f"  ✅ ENTRY interpolation reasonable (mark={entry_mark:.4f} in [{lo:.4f}, {hi:.4f}]±{tolerance:.4f})")
        elif opt_before is not None:
            mid_before = (opt_before['bid'] + opt_before['ask']) / 2
            print(f"  ENTRY: only before snapshot available ({before_pt} PT): mid={mid_before:.4f}")
            print(f"    Logged mark={entry_mark:.4f} (diff={entry_mark - mid_before:+.4f})")
        else:
            print(f"  ⚠️  Could not find option in bracketing snapshots")
            issues_found += 1
    else:
        print(f"  ⚠️  No bracketing snapshots found for entry at {entry_time} ET (PT={et_to_pt(entry_hhmm)})")
    
    # ── Verify EXIT ──
    before_pt, after_pt = find_bracketing_snapshots_et(exit_hhmm)
    
    if before_pt and after_pt is None:
        # Exact snapshot match
        snap = load_snapshot(before_pt)
        opt = find_option_in_snapshot(snap, strike, direction, expiration)
        if opt is not None:
            snap_bid = opt['bid']
            snap_ask = opt['ask']
            snap_mid = (snap_bid + snap_ask) / 2
            print(f"  EXIT  snapshot ({before_pt} PT = {pt_to_et(before_pt)} ET): "
                  f"bid={snap_bid:.4f} ask={snap_ask:.4f} mid={snap_mid:.4f}")
            if abs(exit_mark - snap_mid) > 0.50:
                print(f"  ⚠️  EXIT MISMATCH: logged mark={exit_mark:.4f} vs snapshot mid={snap_mid:.4f} "
                      f"(diff={exit_mark - snap_mid:+.4f})")
                issues_found += 1
            else:
                print(f"  ✅ EXIT OK (diff={exit_mark - snap_mid:+.4f})")
        else:
            print(f"  ⚠️  Strike {strike} {direction} exp={expiration} NOT FOUND in exit snapshot {before_pt} PT")
            issues_found += 1
    elif before_pt and after_pt:
        snap_before = load_snapshot(before_pt)
        snap_after = load_snapshot(after_pt)
        opt_before = find_option_in_snapshot(snap_before, strike, direction, expiration)
        opt_after = find_option_in_snapshot(snap_after, strike, direction, expiration)
        
        if opt_before is not None and opt_after is not None:
            mid_before = (opt_before['bid'] + opt_before['ask']) / 2
            mid_after = (opt_after['bid'] + opt_after['ask']) / 2
            lo = min(mid_before, mid_after)
            hi = max(mid_before, mid_after)
            tolerance = max(0.10, (hi - lo) * 0.20)
            
            print(f"  EXIT  between snapshots:")
            print(f"    Before ({before_pt} PT = {pt_to_et(before_pt)} ET): "
                  f"bid={opt_before['bid']:.4f} ask={opt_before['ask']:.4f} mid={mid_before:.4f}")
            print(f"    After  ({after_pt} PT = {pt_to_et(after_pt)} ET): "
                  f"bid={opt_after['bid']:.4f} ask={opt_after['ask']:.4f} mid={mid_after:.4f}")
            
            if exit_mark < lo - tolerance or exit_mark > hi + tolerance:
                print(f"  ⚠️  EXIT INTERPOLATION SUSPECT: mark={exit_mark:.4f} vs range "
                      f"[{lo:.4f}, {hi:.4f}] (tolerance ±{tolerance:.4f})")
                issues_found += 1
            else:
                print(f"  ✅ EXIT interpolation reasonable (mark={exit_mark:.4f} in [{lo:.4f}, {hi:.4f}]±{tolerance:.4f})")
        elif opt_before is not None:
            mid_before = (opt_before['bid'] + opt_before['ask']) / 2
            print(f"  EXIT: only before snapshot available ({before_pt} PT): mid={mid_before:.4f}")
            print(f"    Logged mark={exit_mark:.4f} (diff={exit_mark - mid_before:+.4f})")
        else:
            print(f"  ⚠️  Could not find option in bracketing exit snapshots")
            issues_found += 1
    else:
        print(f"  ⚠️  No bracketing snapshots found for exit at {exit_time} ET (PT={et_to_pt(exit_hhmm)})")

print(f"\n{'=' * 100}")
print(f"SUMMARY: {issues_found} potential issues found across {len(trades)} trades")
print(f"{'=' * 100}")
