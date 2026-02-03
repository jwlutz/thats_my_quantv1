#!/usr/bin/env python3
"""
Backtest SPY strategy on Jan 23, 2026 with Greeks-based interpolation.
Uses 5-minute options snapshots and interpolates prices between them.
Strategy: 30% profit target, 5% stop loss
"""

import sys
sys.path.insert(0, '/Users/nate/quant/thats_my_quantv1')

import pandas as pd
import numpy as np
from pathlib import Path
from datetime import datetime, timedelta
from backtester.indicators import compute_indicators
from backtester.black_scholes import calculate_greeks, interpolate_option_price_with_greeks
from scipy.optimize import brentq

print("="*80)
print("SPY Strategy Backtest - Jan 23, 2026")
print("With Greeks-Based Option Price Interpolation")
print("="*80)

# ============================================================================
# 1. Load SPY 1-minute data
# ============================================================================
print("\n1. Loading SPY 1-minute data...")
spy_1min = pd.read_csv('/Users/nate/quant/thats_my_quantv1/1_month_data/spy_1min_jan23.csv',
                       index_col=0, parse_dates=True)
spy_1min.columns = spy_1min.columns.str.lower()
spy_1min = spy_1min.loc['2026-01-23']
print(f"   Loaded {len(spy_1min)} bars for Jan 23")
print(f"   Time range: {spy_1min.index[0]} to {spy_1min.index[-1]}")

# ============================================================================
# 2. Load all options snapshots for Jan 23
# ============================================================================
print("\n2. Loading options snapshots...")
options_dir = Path('/Users/nate/Options_data/intraday')
snapshots_list = []

# Find all Jan 23 snapshot directories
jan23_dirs = sorted(options_dir.glob('*/2026-01-23'))

for dir_path in jan23_dirs:
    time_str = dir_path.parent.name
    spy_file = dir_path / 'options_SPY_2026-01-23.csv'
    
    if spy_file.exists():
        df = pd.read_csv(spy_file)
        # Add snapshot time with timezone
        snapshot_time = pd.to_datetime(f'2026-01-23 {time_str[:2]}:{time_str[2:]}:00').tz_localize('America/New_York')
        df['snapshot_time'] = snapshot_time
        snapshots_list.append(df)

if not snapshots_list:
    print("   ERROR: No options snapshots found!")
    sys.exit(1)

options_snapshots = pd.concat(snapshots_list, ignore_index=True)
print(f"   Loaded {len(jan23_dirs)} snapshots with {len(options_snapshots)} total option records")

# ============================================================================
# 3. Calculate implied volatility and Greeks for all snapshots
# ============================================================================
print("\n3. Calculating implied volatility and Greeks...")

def implied_volatility_from_price(option_price, S, K, T, r, option_type='C', max_iter=100):
    """Calculate implied volatility from option price using Brent's method."""
    from backtester.black_scholes import black_scholes_price
    
    if T <= 0 or option_price <= 0:
        return None
    
    # Intrinsic value
    if option_type == 'C':
        intrinsic = max(0, S - K)
    else:
        intrinsic = max(0, K - S)
    
    if option_price < intrinsic * 0.99:  # Option price below intrinsic (with small tolerance)
        return None
    
    try:
        def objective(sigma):
            if sigma <= 0:
                return 1e10
            bs_price = black_scholes_price(S, K, T, r, sigma, option_type)
            return bs_price - option_price
        
        # Search between 1% and 500% volatility
        iv = brentq(objective, 0.01, 5.0, maxiter=max_iter)
        return iv
    except:
        return None

# Add Greeks to snapshots
risk_free_rate = 0.045
options_with_greeks = []

for idx, row in options_snapshots.iterrows():
    snapshot_time = row['snapshot_time']
    
    # Get underlying price at snapshot time
    if snapshot_time in spy_1min.index:
        underlying = spy_1min.loc[snapshot_time, 'close']
    else:
        # Find nearest
        nearest_idx = spy_1min.index.get_indexer([snapshot_time], method='nearest')[0]
        underlying = spy_1min.iloc[nearest_idx]['close']
    
    # Time to expiration
    expiration = pd.to_datetime(row['expiration']).tz_localize('America/New_York')
    T = (expiration - snapshot_time).total_seconds() / (365 * 24 * 3600)
    
    if T <= 0:
        continue
    
    # Calculate implied volatility
    iv = implied_volatility_from_price(
        option_price=row['close'],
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
        
        options_with_greeks.append(row_with_greeks)
    except:
        continue
    
    if (idx + 1) % 1000 == 0:
        print(f"   Processed {idx + 1}/{len(options_snapshots)} options...", end='\r')

options_df = pd.DataFrame(options_with_greeks)
print(f"\n   Successfully calculated Greeks for {len(options_df)} options")

# ============================================================================
# 4. Compute indicators
# ============================================================================
print("\n4. Computing indicators...")
spy_with_indicators = compute_indicators(spy_1min)
print(f"   Indicators computed")

# ============================================================================
# 5. Generate signals (SAME AS OLD BACKTEST)
# ============================================================================
print("\n5. Generating entry signals...")
signals = spy_with_indicators.copy()

# Calculate changes
signals['macd_signal_change'] = signals['macd_signal'].diff()
signals['atr_change'] = signals['atr_14'].diff()

# Generate directional signals
signals['signal'] = 0
signals.loc[(signals['macd_signal_change'] > 0) & (signals['atr_change'] > 0), 'signal'] = 1   # Calls
signals.loc[(signals['macd_signal_change'] < 0) & (signals['atr_change'] > 0), 'signal'] = -1  # Puts

call_signals = signals[signals['signal'] == 1].index
put_signals = signals[signals['signal'] == -1].index
print(f"   Generated {len(call_signals)} call signals, {len(put_signals)} put signals ({len(call_signals) + len(put_signals)} total)")

# ============================================================================
# 6. Backtest with Greeks interpolation
# ============================================================================
print("\n6. Running backtest with Greeks-based interpolation...")

def find_atm_option(options_df, timestamp, underlying_price, option_type='C', max_dte_days=7):
    """Find ATM call or put option at given timestamp."""
    # Filter to snapshot at or before this time
    snapshot_times = options_df['snapshot_time'].unique()
    valid_snapshots = [t for t in snapshot_times if t <= timestamp]
    
    if not valid_snapshots:
        return None
    
    most_recent_snapshot = max(valid_snapshots)
    
    # Filter options
    opts = options_df[
        (options_df['snapshot_time'] == most_recent_snapshot) &
        (options_df['type'] == option_type)
    ].copy()
    
    if len(opts) == 0:
        return None
    
    # Filter by DTE
    opts['dte_days'] = (pd.to_datetime(opts['expiration']).dt.tz_localize('America/New_York') - timestamp).dt.total_seconds() / (24 * 3600)
    opts = opts[opts['dte_days'] <= max_dte_days]
    
    if len(opts) == 0:
        return None
    
    # Find ATM
    opts['strike_diff'] = abs(opts['strike'] - underlying_price)
    atm = opts.loc[opts['strike_diff'].idxmin()]
    
    return atm

def get_option_price(option_contract, timestamp, underlying_price, options_df):
    """Get option price at timestamp using Greeks interpolation."""
    strike = option_contract['strike']
    expiration = option_contract['expiration']
    option_type = option_contract['type']
    
    # Find most recent snapshot
    snapshot_times = options_df['snapshot_time'].unique()
    valid_snapshots = [t for t in snapshot_times if t <= timestamp]
    
    if not valid_snapshots:
        return None
    
    most_recent_snapshot = max(valid_snapshots)
    
    # Get the option at that snapshot
    snapshot_option = options_df[
        (options_df['snapshot_time'] == most_recent_snapshot) &
        (options_df['strike'] == strike) &
        (options_df['expiration'] == expiration) &
        (options_df['type'] == option_type)
    ]
    
    if len(snapshot_option) == 0:
        return None
    
    snapshot_option = snapshot_option.iloc[0]
    
    # If this IS the snapshot time, return the price
    if timestamp == most_recent_snapshot:
        return snapshot_option['close']
    
    # Otherwise, interpolate using Greeks
    time_elapsed_days = (timestamp - most_recent_snapshot).total_seconds() / (24 * 3600)
    
    greeks = {
        'delta': snapshot_option['delta'],
        'gamma': snapshot_option['gamma'],
        'theta': snapshot_option['theta'],
        'vega': snapshot_option['vega']
    }
    
    interpolated_price = interpolate_option_price_with_greeks(
        initial_price=snapshot_option['close'],
        initial_underlying=snapshot_option['underlying_price'],
        current_underlying=underlying_price,
        time_elapsed_days=time_elapsed_days,
        greeks=greeks
    )
    
    return interpolated_price

# Run backtest
trades = []
in_position = False
position_entry = None

PROFIT_TARGET = 0.30  # 30%
STOP_LOSS = 0.05      # 5%

for idx, timestamp in enumerate(spy_1min.index):
    underlying_price = spy_1min.loc[timestamp, 'close']
    
    # Check for entry signal (CALLS)
    if not in_position and timestamp in call_signals:
        # Find ATM call
        option_contract = find_atm_option(options_df, timestamp, underlying_price, option_type='C', max_dte_days=7)
        
        if option_contract is None:
            print(f"   No ATM call found at {timestamp} (SPY: ${underlying_price:.2f})")
            continue
        
        if option_contract is not None:
            entry_price = get_option_price(option_contract, timestamp, underlying_price, options_df)
            
            if entry_price is None:
                print(f"   Could not price call at {timestamp}")
                continue
            
            if entry_price <= 0.10:
                print(f"   Call too cheap at {timestamp}: ${entry_price:.4f}")
                continue
            
            in_position = True
            position_entry = {
                'entry_time': timestamp,
                'entry_price': entry_price,
                'entry_underlying': underlying_price,
                'strike': option_contract['strike'],
                'expiration': option_contract['expiration'],
                'contract': option_contract,
                'direction': 'CALL'
            }
            print(f"   ENTRY CALL at {timestamp}: ${entry_price:.4f}, strike ${option_contract['strike']}, SPY ${underlying_price:.2f}")
    
    # Check for entry signal (PUTS)
    elif not in_position and timestamp in put_signals:
        # Find ATM put
        option_contract = find_atm_option(options_df, timestamp, underlying_price, option_type='P', max_dte_days=7)
        
        if option_contract is None:
            print(f"   No ATM put found at {timestamp} (SPY: ${underlying_price:.2f})")
            continue
        
        if option_contract is not None:
            entry_price = get_option_price(option_contract, timestamp, underlying_price, options_df)
            
            if entry_price is None:
                print(f"   Could not price put at {timestamp}")
                continue
            
            if entry_price <= 0.10:
                print(f"   Put too cheap at {timestamp}: ${entry_price:.4f}")
                continue
            
            in_position = True
            position_entry = {
                'entry_time': timestamp,
                'entry_price': entry_price,
                'entry_underlying': underlying_price,
                'strike': option_contract['strike'],
                'expiration': option_contract['expiration'],
                'contract': option_contract,
                'direction': 'PUT'
            }
            print(f"   ENTRY PUT at {timestamp}: ${entry_price:.4f}, strike ${option_contract['strike']}, SPY ${underlying_price:.2f}")
    
    # Check for exit if in position
    elif in_position:
        # Get current option price
        current_price = get_option_price(
            position_entry['contract'],
            timestamp,
            underlying_price,
            options_df
        )
        
        if current_price is None or current_price <= 0:
            # Option expired worthless or can't price
            trades.append({
                'entry_time': position_entry['entry_time'],
                'exit_time': timestamp,
                'entry_price': position_entry['entry_price'],
                'exit_price': 0.01,
                'return': -0.99,
                'exit_reason': 'expired/worthless',
                'strike': position_entry['strike'],
                'entry_underlying': position_entry['entry_underlying'],
                'exit_underlying': underlying_price,
                'direction': position_entry['direction']
            })
            in_position = False
            position_entry = None
            continue
        
        # Calculate return
        position_return = (current_price - position_entry['entry_price']) / position_entry['entry_price']
        
        # Check profit target
        if position_return >= PROFIT_TARGET:
            trades.append({
                'entry_time': position_entry['entry_time'],
                'exit_time': timestamp,
                'entry_price': position_entry['entry_price'],
                'exit_price': current_price,
                'return': position_return,
                'exit_reason': 'profit_target',
                'strike': position_entry['strike'],
                'entry_underlying': position_entry['entry_underlying'],
                'exit_underlying': underlying_price,
                'direction': position_entry['direction']
            })
            in_position = False
            position_entry = None
        
        # Check stop loss
        elif position_return <= -STOP_LOSS:
            trades.append({
                'entry_time': position_entry['entry_time'],
                'exit_time': timestamp,
                'entry_price': position_entry['entry_price'],
                'exit_price': current_price,
                'return': position_return,
                'exit_reason': 'stop_loss',
                'strike': position_entry['strike'],
                'entry_underlying': position_entry['entry_underlying'],
                'exit_underlying': underlying_price,
                'direction': position_entry['direction']
            })
            in_position = False
            position_entry = None
    
    if (idx + 1) % 60 == 0:
        print(f"   Processed {idx + 1}/{len(spy_1min)} bars...", end='\r')

print(f"\n   Backtest complete!")

# ============================================================================
# 7. Analyze results
# ============================================================================
print("\n" + "="*80)
print("RESULTS")
print("="*80)

if len(trades) == 0:
    print("No trades executed!")
else:
    trades_df = pd.DataFrame(trades)
    
    print(f"\nTotal Trades: {len(trades_df)}")
    print(f"Winners: {len(trades_df[trades_df['return'] > 0])} ({len(trades_df[trades_df['return'] > 0])/len(trades_df)*100:.1f}%)")
    print(f"Losers: {len(trades_df[trades_df['return'] < 0])} ({len(trades_df[trades_df['return'] < 0])/len(trades_df)*100:.1f}%)")
    
    print(f"\nAverage Return: {trades_df['return'].mean()*100:.2f}%")
    print(f"Median Return: {trades_df['return'].median()*100:.2f}%")
    print(f"Best Trade: {trades_df['return'].max()*100:.2f}%")
    print(f"Worst Trade: {trades_df['return'].min()*100:.2f}%")
    
    print(f"\nExit Reasons:")
    print(trades_df['exit_reason'].value_counts())
    
    print(f"\nHolding Times:")
    trades_df['holding_time'] = (trades_df['exit_time'] - trades_df['entry_time']).dt.total_seconds() / 60
    print(f"Average: {trades_df['holding_time'].mean():.1f} minutes")
    print(f"Median: {trades_df['holding_time'].median():.1f} minutes")
    
    # Save results
    output_file = '/Users/nate/quant/thats_my_quantv1/1_month_data/backtest_jan23_greeks_30_5.csv'
    trades_df.to_csv(output_file, index=False)
    print(f"\nResults saved to: {output_file}")

print("\n" + "="*80)
