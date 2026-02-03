#!/usr/bin/env python3
"""
COMPARISON: Old backtest vs Greeks-based interpolation

This replicates the EXACT logic from backtest_with_stops.py but adds Greeks-based
interpolation to check P&L at EVERY MINUTE instead of only at 5-minute snapshots.

The goal: See if we're missing stop losses that hit between snapshots.
"""

import sys
sys.path.insert(0, '/Users/nate/quant/thats_my_quantv1')

import pandas as pd
import numpy as np
from pathlib import Path
from datetime import datetime, timedelta, timezone
from backtester.indicators import compute_indicators
from backtester.black_scholes import calculate_greeks, interpolate_option_price_with_greeks
from scipy.optimize import brentq

print("="*80)
print("GREEKS-BASED INTERPOLATION COMPARISON - Jan 23, 2026")
print("="*80)
print("\nThis uses:")
print("  • SAME signals as old backtest (MACD change + ATR change)")
print("  • SAME entry logic (5-min snapshots, max 10min delay)")
print("  • SAME profit target: +30%")
print("  • SAME stop loss: -5%")
print("  • DIFFERENT: Check P&L every MINUTE using Greeks interpolation")
print("            (vs old: check only at 5-min snapshots)")
print("="*80)

# ============================================================================
# 1. Load SPY 1-minute data
# ============================================================================
print("\n1. Loading SPY 1-minute data...")
spy_1min = pd.read_csv('/Users/nate/quant/thats_my_quantv1/1_month_data/spy_1min_jan23.csv',
                       index_col=0, parse_dates=True)
spy_1min.columns = spy_1min.columns.str.lower()
spy_1min = spy_1min.loc['2026-01-23']

# Filter to 10:00-15:30 (same as old backtest)
from datetime import time as dt_time
spy_1min['time'] = spy_1min.index.time
spy_1min['in_trading_hours'] = (spy_1min['time'] >= dt_time(10, 0)) & (spy_1min['time'] <= dt_time(15, 30))
spy_1min = spy_1min[spy_1min['in_trading_hours']].copy()

print(f"   Loaded {len(spy_1min)} bars (10:00-15:30 EST)")

# ============================================================================
# 2. Load and process options snapshots (ONLY during trading hours 7:00-12:30 PST)
# ============================================================================
print("\n2. Loading options snapshots (7:00-12:30 PST only)...")
options_dir = Path('/Users/nate/Options_data/intraday')
snapshots_list = []

jan23_dirs = sorted(options_dir.glob('*/2026-01-23'))

for dir_path in jan23_dirs:
    time_str = dir_path.parent.name
    spy_file = dir_path / 'options_SPY_2026-01-23.csv'
    
    if spy_file.exists():
        # Parse snapshot time in PST (options data collection timezone)
        hour = int(time_str[:2])
        minute = int(time_str[2:])
        
        # Only load snapshots during trading hours (7:00-12:30 PST = 10:00-15:30 EST)
        from datetime import time as dt_time
        snapshot_time_obj = dt_time(hour, minute)
        if not (snapshot_time_obj >= dt_time(7, 0) and snapshot_time_obj <= dt_time(12, 30)):
            continue
        
        # Store as EST for consistency with SPY data
        snapshot_time = pd.to_datetime(f'2026-01-23 {time_str[:2]}:{time_str[2:]}:00')
        snapshot_time = snapshot_time.tz_localize('America/Los_Angeles').tz_convert('America/New_York')
        
        df = pd.read_csv(spy_file)
        df['snapshot_time'] = snapshot_time
        snapshots_list.append(df)

options_snapshots = pd.concat(snapshots_list, ignore_index=True)
print(f"   Loaded {len(snapshots_list)} snapshots during trading hours (7:00-12:30 PST)")

# ============================================================================
# 3. Calculate IV and Greeks
# ============================================================================
print("\n3. Calculating implied volatility and Greeks...")

def implied_volatility_from_price(option_price, S, K, T, r, option_type='C'):
    """Calculate implied volatility from option price."""
    from backtester.black_scholes import black_scholes_price
    
    if T <= 0 or option_price <= 0:
        return None
    
    intrinsic = max(0, S - K) if option_type == 'C' else max(0, K - S)
    if option_price < intrinsic * 0.99:
        return None
    
    try:
        def objective(sigma):
            if sigma <= 0:
                return 1e10
            bs_price = black_scholes_price(S, K, T, r, sigma, option_type)
            return bs_price - option_price
        
        iv = brentq(objective, 0.01, 5.0, maxiter=100)
        return iv
    except:
        return None

risk_free_rate = 0.045
options_with_greeks = []

for idx, row in options_snapshots.iterrows():
    snapshot_time = row['snapshot_time']
    
    # Get underlying price
    if snapshot_time in spy_1min.index:
        underlying = spy_1min.loc[snapshot_time, 'close']
    else:
        nearest_idx = spy_1min.index.get_indexer([snapshot_time], method='nearest')[0]
        if nearest_idx >= 0:
            underlying = spy_1min.iloc[nearest_idx]['close']
        else:
            continue
    
    # Time to expiration (options expire at 4pm ET = 16:00)
    expiration_date = pd.to_datetime(row['expiration']).date()
    expiration = pd.to_datetime(f"{expiration_date} 16:00:00").tz_localize('America/New_York')
    T = (expiration - snapshot_time).total_seconds() / (365 * 24 * 3600)
    
    if T <= 0:
        continue
    
    # Use bid for entry (more conservative)
    price = row['bid'] if pd.notna(row['bid']) and row['bid'] > 0 else row['close']
    
    # Calculate IV
    iv = implied_volatility_from_price(
        option_price=price,
        S=underlying,
        K=row['strike'],
        T=T,
        r=risk_free_rate,
        option_type=row['type']
    )
    
    if iv is None or iv <= 0:
        continue
    
    # Calculate Greeks
    try:
        greeks = calculate_greeks(
            S=underlying,
            K=row['strike'],
            T=T,
            r=risk_free_rate,
            sigma=iv,
            option_type=row['type']
        )
        
        row_with_greeks = row.copy()
        row_with_greeks['underlying_price'] = underlying
        row_with_greeks['implied_volatility'] = iv
        row_with_greeks['delta'] = greeks['delta']
        row_with_greeks['gamma'] = greeks['gamma']
        row_with_greeks['theta'] = greeks['theta']
        row_with_greeks['vega'] = greeks['vega']
        row_with_greeks['price_for_greeks'] = price  # Save which price we used
        
        options_with_greeks.append(row_with_greeks)
    except:
        continue
    
    if (idx + 1) % 5000 == 0:
        print(f"   Processed {idx + 1}/{len(options_snapshots)}...", end='\r')

options_df = pd.DataFrame(options_with_greeks)
print(f"\n   Calculated Greeks for {len(options_df)} options")

# ============================================================================
# 4. Compute indicators and generate signals
# ============================================================================
print("\n4. Computing indicators...")
spy_with_indicators = compute_indicators(spy_1min, close_col='close')
spy_with_indicators = spy_with_indicators.dropna(subset=['atr_14', 'macd_signal'])

print("\n5. Generating signals (SAME AS OLD BACKTEST)...")
spy_with_indicators['macd_signal_change'] = spy_with_indicators['macd_signal'].diff()
spy_with_indicators['atr_change'] = spy_with_indicators['atr_14'].diff()

spy_with_indicators['signal'] = 0
spy_with_indicators.loc[
    (spy_with_indicators['macd_signal_change'] > 0) & (spy_with_indicators['atr_change'] > 0), 
    'signal'
] = 1  # Calls
spy_with_indicators.loc[
    (spy_with_indicators['macd_signal_change'] < 0) & (spy_with_indicators['atr_change'] > 0), 
    'signal'
] = -1  # Puts

signals = spy_with_indicators[spy_with_indicators['signal'] != 0].copy()
print(f"   Generated {len(signals)} signals ({(signals['signal'] == 1).sum()} calls, {(signals['signal'] == -1).sum()} puts)")

# ============================================================================
# 5. Helper functions
# ============================================================================

def find_entry_option(snapshot_time, underlying_price, option_type, debug=False):
    """Find ATM option at entry snapshot (same logic as old backtest)."""
    # Get options from this snapshot
    opts = options_df[
        (options_df['snapshot_time'] == snapshot_time) &
        (options_df['type'] == option_type)
    ].copy()
    
    if debug:
        print(f"\n   DEBUG: {len(opts)} options found for {option_type} at {snapshot_time}")
    
    if len(opts) == 0:
        return None
    
    # Filter to 0-DTE (same day expiration)
    opts['expiration'] = pd.to_datetime(opts['expiration'])
    opts = opts[opts['expiration'].dt.date == snapshot_time.date()]
    
    if debug:
        print(f"   DEBUG: {len(opts)} after 0-DTE filter (expiration on {snapshot_time.date()})")
    
    if len(opts) == 0:
        return None
    
    # Find ATM
    opts['strike_diff'] = abs(opts['strike'] - underlying_price)
    opts = opts.sort_values('strike_diff')
    
    if debug:
        print(f"   DEBUG: Underlying price: ${underlying_price:.2f}")
        print(f"   DEBUG: Closest strikes: {opts['strike'].head(5).tolist()}")
        print(f"   DEBUG: Prices: {opts['price_for_greeks'].head(5).tolist()}")
    
    # Check if within 2 strikes OTM
    strikes_sorted = sorted(opts['strike'].unique())
    if len(strikes_sorted) < 2:
        strike_interval = 1.0
    else:
        strike_interval = abs(strikes_sorted[1] - strikes_sorted[0])
    
    if debug:
        print(f"   DEBUG: Strike interval: ${strike_interval:.2f}")
    
    for _, option in opts.iterrows():
        strikes_otm = abs(option['strike'] - underlying_price) / strike_interval
        if debug and _ < 5:
            print(f"   DEBUG:   Strike ${option['strike']:.2f}: {strikes_otm:.2f} strikes away, price: ${option['price_for_greeks']:.2f}")
        if strikes_otm <= 2 and option['price_for_greeks'] >= 0.10:
            if debug:
                print(f"   DEBUG: ✓ Selected strike ${option['strike']:.2f}")
            return option
    
    if debug:
        print(f"   DEBUG: ✗ No options passed criteria (within 2 strikes OTM and price >= $0.10)")
    
    return None

def get_interpolated_price(option_contract, current_time, current_underlying):
    """Get option price at current time using Greeks interpolation."""
    snapshot_time = option_contract['snapshot_time']
    
    # If at snapshot, return snapshot price
    if current_time == snapshot_time:
        return option_contract['price_for_greeks']
    
    # Interpolate using Greeks
    time_elapsed_days = (current_time - snapshot_time).total_seconds() / (24 * 3600)
    
    greeks = {
        'delta': option_contract['delta'],
        'gamma': option_contract['gamma'],
        'theta': option_contract['theta'],
        'vega': option_contract['vega']
    }
    
    interpolated_price = interpolate_option_price_with_greeks(
        initial_price=option_contract['price_for_greeks'],
        initial_underlying=option_contract['underlying_price'],
        current_underlying=current_underlying,
        time_elapsed_days=time_elapsed_days,
        greeks=greeks
    )
    
    return interpolated_price

def find_snapshot_before(timestamp, max_delay_minutes=10):
    """Find most recent snapshot before timestamp (same as old backtest)."""
    snapshot_times = sorted(options_df['snapshot_time'].unique())
    valid_snapshots = [t for t in snapshot_times if t <= timestamp]
    
    if not valid_snapshots:
        return None
    
    most_recent = max(valid_snapshots)
    delay_minutes = (timestamp - most_recent).total_seconds() / 60
    
    if delay_minutes > max_delay_minutes:
        return None
    
    return most_recent

# ============================================================================
# 6. Run backtest with minute-by-minute Greeks interpolation
# ============================================================================
print("\n6. Running backtest with minute-by-minute Greeks checks...")

PROFIT_TARGET = 0.30  # 30%
STOP_LOSS = 0.05      # 5%

trades = []
rejected_no_entry_data = 0
rejected_no_entry_option = 0
debug_first_5 = True
debug_count = 0

for idx, row in signals.iterrows():
    entry_signal_time = idx
    underlying_entry = row['close']
    
    # Find entry snapshot (max 10 min delay, same as old backtest)
    entry_snapshot_time = find_snapshot_before(entry_signal_time, max_delay_minutes=10)
    
    if entry_snapshot_time is None:
        rejected_no_entry_data += 1
        continue
    
    # Get underlying price at entry snapshot
    if entry_snapshot_time in spy_1min.index:
        underlying_at_snapshot = spy_1min.loc[entry_snapshot_time, 'close']
    else:
        nearest_idx = spy_1min.index.get_indexer([entry_snapshot_time], method='nearest')[0]
        underlying_at_snapshot = spy_1min.iloc[nearest_idx]['close']
    
    # Find entry option
    option_type = 'C' if row['signal'] == 1 else 'P'
    direction = 'CALL' if row['signal'] == 1 else 'PUT'
    
    should_debug = debug_first_5 and debug_count < 5
    if should_debug:
        print(f"\n=== DEBUG SIGNAL {debug_count + 1} ===")
        print(f"Signal time: {entry_signal_time}, direction: {direction}")
        print(f"Entry snapshot: {entry_snapshot_time}")
        print(f"Underlying at snapshot: ${underlying_at_snapshot:.2f}")
        debug_count += 1
    
    entry_option = find_entry_option(entry_snapshot_time, underlying_at_snapshot, option_type, debug=should_debug)
    
    if entry_option is None:
        rejected_no_entry_option += 1
        continue
    
    entry_price = entry_option['price_for_greeks']
    entry_strike = entry_option['strike']
    
    # Now check P&L at EVERY MINUTE using Greeks interpolation
    # Check for next 15 minutes (same max hold time as old backtest)
    exit_price = None
    exit_time = None
    exit_reason = None
    exit_underlying = None
    
    for minutes_offset in range(1, 16):  # Check at 1, 2, 3, ... 15 minutes
        check_time = entry_signal_time + timedelta(minutes=minutes_offset)
        
        # Don't check beyond our data
        if check_time not in spy_1min.index:
            continue
        
        current_underlying = spy_1min.loc[check_time, 'close']
        
        # Get interpolated price
        current_price = get_interpolated_price(entry_option, check_time, current_underlying)
        
        if current_price is None or current_price <= 0:
            continue
        
        # Calculate P&L
        pnl = (current_price - entry_price) / entry_price
        
        # Check exit conditions
        if pnl >= PROFIT_TARGET:
            exit_price = current_price
            exit_time = check_time
            exit_reason = 'PROFIT_TARGET'
            exit_underlying = current_underlying
            break
        elif pnl <= -STOP_LOSS:
            exit_price = current_price
            exit_time = check_time
            exit_reason = 'STOP_LOSS'
            exit_underlying = current_underlying
            break
        elif minutes_offset == 15:
            # Max hold time
            exit_price = current_price
            exit_time = check_time
            exit_reason = 'TIME_LIMIT'
            exit_underlying = current_underlying
            break
    
    if exit_price is None:
        # No valid exit found
        continue
    
    # Calculate actual P&L
    actual_pnl = (exit_price - entry_price) / entry_price
    
    # Record trade
    trades.append({
        'entry_signal_time': entry_signal_time,
        'exit_time': exit_time,
        'entry_snapshot_time': entry_snapshot_time,
        'entry_price': entry_price,
        'exit_price': exit_price,
        'return': actual_pnl,
        'exit_reason': exit_reason,
        'direction': direction,
        'strike': entry_strike,
        'entry_underlying': underlying_entry,
        'exit_underlying': exit_underlying,
        'hold_minutes': minutes_offset
    })
    
    if len(trades) % 10 == 0:
        print(f"   Processed {len(trades)} trades...", end='\r')

print(f"\n   Complete!")

# ============================================================================
# 7. Results
# ============================================================================
print("\n" + "="*80)
print("RESULTS - GREEKS INTERPOLATION (MINUTE-BY-MINUTE)")
print("="*80)

print(f"\nSignal Processing:")
print(f"  • Total signals: {len(signals)}")
print(f"  • Rejected (no snapshot): {rejected_no_entry_data}")
print(f"  • Rejected (no option): {rejected_no_entry_option}")
print(f"  • Trades executed: {len(trades)}")

if len(trades) > 0:
    trades_df = pd.DataFrame(trades)
    
    print(f"\nTrade Results:")
    print(f"  • Total trades: {len(trades_df)}")
    print(f"  • Winners: {len(trades_df[trades_df['return'] > 0])} ({len(trades_df[trades_df['return'] > 0])/len(trades_df)*100:.1f}%)")
    print(f"  • Losers: {len(trades_df[trades_df['return'] < 0])} ({len(trades_df[trades_df['return'] < 0])/len(trades_df)*100:.1f}%)")
    
    print(f"\n  • Average return: {trades_df['return'].mean()*100:.2f}%")
    print(f"  • Median return: {trades_df['return'].median()*100:.2f}%")
    print(f"  • Best trade: {trades_df['return'].max()*100:.2f}%")
    print(f"  • Worst trade: {trades_df['return'].min()*100:.2f}%")
    
    print(f"\nExit Reasons:")
    print(trades_df['exit_reason'].value_counts())
    
    print(f"\nDirection Breakdown:")
    for direction in ['CALL', 'PUT']:
        dir_trades = trades_df[trades_df['direction'] == direction]
        if len(dir_trades) > 0:
            print(f"  {direction}s: {len(dir_trades)} trades, avg return: {dir_trades['return'].mean()*100:.2f}%")
    
    print(f"\nHolding Times:")
    print(f"  • Average: {trades_df['hold_minutes'].mean():.1f} minutes")
    print(f"  • Median: {trades_df['hold_minutes'].median():.1f} minutes")
    
    # Save results
    output_file = '/Users/nate/quant/thats_my_quantv1/1_month_data/backtest_jan23_greeks_minute_by_minute.csv'
    trades_df.to_csv(output_file, index=False)
    print(f"\nResults saved to: {output_file}")
    
    # Compare to old backtest
    print("\n" + "="*80)
    print("COMPARISON TO OLD BACKTEST")
    print("="*80)
    
    old_results = pd.read_csv('/Users/nate/quant/thats_my_quantv1/1_month_data/backtest_spy_jan23_30_5.csv')
    
    print(f"\nOLD (5-min snapshots only):")
    print(f"  • Trades: {len(old_results)}")
    print(f"  • Avg return: {old_results['actual_pnl_pct'].mean():.2f}%")
    print(f"  • Stop losses: {len(old_results[old_results['exit_reason'] == 'STOP_LOSS'])}")
    print(f"  • Profit targets: {len(old_results[old_results['exit_reason'] == 'PROFIT_TARGET'])}")
    
    print(f"\nNEW (minute-by-minute Greeks):")
    print(f"  • Trades: {len(trades_df)}")
    print(f"  • Avg return: {trades_df['return'].mean()*100:.2f}%")
    print(f"  • Stop losses: {len(trades_df[trades_df['exit_reason'] == 'STOP_LOSS'])}")
    print(f"  • Profit targets: {len(trades_df[trades_df['exit_reason'] == 'PROFIT_TARGET'])}")
    
    print(f"\n💡 KEY INSIGHT:")
    print(f"   If new backtest has MORE stop losses, it means the old backtest")
    print(f"   was missing intra-snapshot price drops and overestimating profits!")

else:
    print("\nNo trades executed!")

print("\n" + "="*80)
