#!/usr/bin/env python3
"""
BACKTEST WITH ENTROPY-BASED REGIME FILTER - February 2, 2026

ENHANCEMENT: Adds Shannon entropy calculation to filter out trades during
high-entropy (choppy/random) market conditions.

Strategy:
  • Entry: MACD change + ATR change signals (5-min snapshots)
  • NEW: Skip entry if market entropy is too high (choppy regime)
  • Exit: +30% profit target OR -5% stop loss
  • Check P&L: Every SECOND using Greeks interpolation

Theory:
  - Low entropy = Market is trending/predictable (TAKE TRADES)
  - High entropy = Market is choppy/random (SKIP TRADES)
  
The entropy is calculated on a rolling 100-bar (100 minute) window of returns.
"""

import sys
sys.path.insert(0, '/Users/nate/quant/thats_my_quantv1')

import pandas as pd
import numpy as np
from pathlib import Path
from datetime import datetime, timedelta, timezone, time as dt_time
from backtester.indicators import compute_indicators
from backtester.black_scholes import calculate_greeks, interpolate_option_price_with_greeks
from backtester.atm_fallback import find_atm_option_with_fallback
from scipy.optimize import brentq
from backtest_with_stops import load_options_data_before

print("="*80)
print("ENTROPY-FILTERED BACKTEST - February 2, 2026")
print("="*80)
print("\nThis uses:")
print("  • SPY 1-SECOND data from Raspberry Pi collector")
print("  • Options snapshots every 5 minutes")
print("  • Entry signals: MACD change + ATR change")
print("  • NEW: Shannon entropy filter (skip high-entropy periods)")
print("  • Min option price: $0.50 (with fallback to later expirations)")
print("  • Profit target: +30%")
print("  • Stop loss: -5%")
print("  • P&L check: Every SECOND using Greeks interpolation")
print("="*80)

# =============================================================================
# ENTROPY CALCULATION FUNCTIONS
# =============================================================================

def calculate_shannon_entropy(returns, bins=20):
    """
    Calculate Shannon entropy of returns distribution.
    
    H(X) = -Σ p(x) * log2(p(x))
    
    Args:
        returns: Series of returns (can be any window)
        bins: Number of bins for histogram
    
    Returns:
        entropy: Shannon entropy in bits (higher = more random/uncertain)
    """
    # Remove NaNs
    returns = returns.dropna()
    
    if len(returns) < 10:
        return np.nan
    
    # Create histogram (probability distribution)
    hist, bin_edges = np.histogram(returns, bins=bins, density=True)
    
    # Convert to probabilities (normalize)
    bin_width = bin_edges[1] - bin_edges[0]
    prob = hist * bin_width
    prob = prob / prob.sum()  # Ensure it sums to 1
    
    # Remove zero probabilities (avoid log(0))
    prob = prob[prob > 0]
    
    # Calculate Shannon entropy
    entropy = -np.sum(prob * np.log2(prob))
    
    return entropy


def calculate_rolling_entropy(price_series, window=100, bins=20):
    """
    Calculate rolling Shannon entropy on a price series.
    
    Args:
        price_series: Series of prices
        window: Rolling window size (number of bars)
        bins: Number of bins for histogram
    
    Returns:
        Series of entropy values
    """
    # Calculate returns
    returns = price_series.pct_change()
    
    # Calculate rolling entropy
    entropies = []
    for i in range(len(returns)):
        if i < window:
            entropies.append(np.nan)
        else:
            window_returns = returns.iloc[i-window:i]
            entropy = calculate_shannon_entropy(window_returns, bins=bins)
            entropies.append(entropy)
    
    return pd.Series(entropies, index=price_series.index)


def get_entropy_percentile(current_entropy, historical_entropies):
    """
    Calculate what percentile the current entropy is at.
    
    Args:
        current_entropy: Current entropy value
        historical_entropies: Series of historical entropy values
    
    Returns:
        Percentile (0-100)
    """
    if pd.isna(current_entropy):
        return np.nan
    
    valid_hist = historical_entropies.dropna()
    if len(valid_hist) < 10:
        return np.nan
    
    percentile = (valid_hist < current_entropy).sum() / len(valid_hist) * 100
    return percentile


# ============================================================================
# 1. Load SPY 1-SECOND data from Raspberry Pi
# ============================================================================
print("\n1. Loading SPY 1-second data...")
spy_1sec = pd.read_csv('/Users/nate/SPY_data/1sec/spy_1sec_2026-02-02.csv')

# Parse timestamp
spy_1sec['timestamp'] = pd.to_datetime(spy_1sec['timestamp'])
spy_1sec.set_index('timestamp', inplace=True)

# Filter to trading hours (10:00-15:30 EST / 7:00-12:30 PST)
spy_1sec['time'] = spy_1sec.index.time
spy_1sec['in_trading_hours'] = (spy_1sec['time'] >= dt_time(10, 0)) & (spy_1sec['time'] <= dt_time(15, 30))
spy_1sec = spy_1sec[spy_1sec['in_trading_hours']].copy()

print(f"   Loaded {len(spy_1sec)} ticks (10:00-15:30 EST)")
print(f"   Price range: ${spy_1sec['price'].min():.2f} - ${spy_1sec['price'].max():.2f}")

# Resample to 1-minute for signal generation (MACD needs minute bars)
spy_1min = spy_1sec['price'].resample('1min').agg({
    'open': 'first',
    'high': 'max',
    'low': 'min',
    'close': 'last',
    'volume': 'count'  # Count of ticks in each minute
}).dropna()

print(f"   Resampled to {len(spy_1min)} minute bars for signal generation")

# ============================================================================
# 2. CALCULATE ROLLING ENTROPY (NEW!)
# ============================================================================
print("\n2. Calculating rolling entropy (100-bar window)...")

entropy_window = 100  # 100 minutes = ~1.5 hours
entropy_bins = 20

spy_1min['entropy'] = calculate_rolling_entropy(
    spy_1min['close'], 
    window=entropy_window, 
    bins=entropy_bins
)

# Calculate what percentile each entropy value is at (for filtering)
valid_entropies = spy_1min['entropy'].dropna()
spy_1min['entropy_percentile'] = spy_1min['entropy'].apply(
    lambda x: get_entropy_percentile(x, valid_entropies)
)

print(f"   Entropy statistics:")
print(f"     Mean: {valid_entropies.mean():.3f} bits")
print(f"     Median: {valid_entropies.median():.3f} bits")
print(f"     Std: {valid_entropies.std():.3f} bits")
print(f"     Min: {valid_entropies.min():.3f} bits (trending)")
print(f"     Max: {valid_entropies.max():.3f} bits (choppy)")

# ============================================================================
# 3. Load options snapshots (7:00-12:30 PST)
# ============================================================================
print("\n3. Loading options snapshots...")
options_dir = Path('/Users/nate/Options_data/intraday')
snapshots_list = []

# Get all directories with today's date
feb2_dirs = sorted(options_dir.glob('*/2026-02-02'))

for dir_path in feb2_dirs:
    time_str = dir_path.parent.name
    spy_file = dir_path / f'SPY_options_20260202_{time_str}.csv'
    
    if spy_file.exists():
        # Parse snapshot time in PST
        hour = int(time_str[:2])
        minute = int(time_str[2:])
        
        # Only load snapshots during trading hours (7:00-12:30 PST = 10:00-15:30 EST)
        snapshot_time_obj = dt_time(hour, minute)
        if not (snapshot_time_obj >= dt_time(7, 0) and snapshot_time_obj <= dt_time(12, 30)):
            continue
        
        # Convert to EST for consistency with SPY data
        snapshot_time = pd.to_datetime(f'2026-02-02 {time_str[:2]}:{time_str[2:]}:00')
        snapshot_time = snapshot_time.tz_localize('America/Los_Angeles').tz_convert('America/New_York')
        
        df = pd.read_csv(spy_file)
        df['snapshot_time'] = snapshot_time
        snapshots_list.append(df)

if not snapshots_list:
    print("   ERROR: No options snapshots found!")
    sys.exit(1)

options_df = pd.concat(snapshots_list, ignore_index=True)
print(f"   Loaded {len(snapshots_list)} snapshots, {len(options_df)} total options")

# ============================================================================
# 4. Compute indicators on 1-minute bars
# ============================================================================
print("\n4. Computing indicators (MACD, ATR, Stochastic)...")

# Convert to DataFrame with proper column names if needed
if isinstance(spy_1min, pd.Series):
    spy_1min = spy_1min.to_frame(name='close')

# Ensure we have OHLC columns
if 'close' not in spy_1min.columns:
    if 'price' in spy_1min.columns:
        spy_1min.rename(columns={'price': 'close'}, inplace=True)

spy_1min = compute_indicators(spy_1min)
print(f"   Columns after indicators: {list(spy_1min.columns)}")

# ============================================================================
# 5. Generate signals (match `backtest_with_stops.py`)
# ============================================================================
print("\n5. Generating entry signals...")

# spy_1min already has indicators from compute_indicators
# Use macd_signal change and atr_14 change (same as canonical backtest)
spy_1min['macd_signal_change'] = spy_1min['macd_signal'].diff()
spy_1min['atr_change'] = spy_1min['atr_14'].diff()

spy_1min['signal'] = 0
spy_1min.loc[(spy_1min['macd_signal_change'] > 0) & (spy_1min['atr_change'] > 0), 'signal'] = 1
spy_1min.loc[(spy_1min['macd_signal_change'] < 0) & (spy_1min['atr_change'] > 0), 'signal'] = -1

signals_df = spy_1min[spy_1min['signal'] != 0].copy()
print(f"   Generated {len(signals_df)} raw entry signals")

if len(signals_df) == 0:
    print("\n   No signals generated! This could mean:")
    print("   - Not enough data for indicators to warm up")
    print("   - No MACD+ATR changes detected")
    print("   - Check if market was open during data collection")
    sys.exit(0)

# ============================================================================
# 6. FILTER SIGNALS BY ENTROPY (NEW!)
# ============================================================================
print("\n6. Filtering signals by entropy...")

ENTROPY_PERCENTILE_THRESHOLD = 70  # Skip trades if entropy > 70th percentile

signals_before_filter = len(signals_df)
signals_df = signals_df[signals_df['entropy_percentile'] <= ENTROPY_PERCENTILE_THRESHOLD].copy()
signals_after_filter = len(signals_df)

print(f"   Entropy threshold: {ENTROPY_PERCENTILE_THRESHOLD}th percentile")
print(f"   Signals before filter: {signals_before_filter}")
print(f"   Signals after filter: {signals_after_filter}")
print(f"   Filtered out: {signals_before_filter - signals_after_filter} ({(signals_before_filter - signals_after_filter) / signals_before_filter * 100:.1f}%)")

if len(signals_df) == 0:
    print("\n   All signals filtered out by entropy! Market was too choppy.")
    print("   Try lowering ENTROPY_PERCENTILE_THRESHOLD or check market conditions.")
    sys.exit(0)

# ============================================================================
# 7. Simulate trades with Greeks interpolation
# ============================================================================
print("\n7. Simulating trades with Greeks interpolation...")
print("   (This checks P&L at EVERY SECOND between snapshots)")

trades = []
max_concurrent_positions = 5  # Same as old backtest

for entry_signal_time, row in signals_df.iterrows():
    # entry_signal_time is a minute-bar timestamp (naive EST). Localize to EST for option lookup.
    entry_signal_time_est = pd.Timestamp(entry_signal_time).tz_localize('America/New_York')

    # Skip if we already have max positions
    active_positions = sum(1 for t in trades if t['status'] == 'open')
    if active_positions >= max_concurrent_positions:
        continue

    # Load the most recent snapshot AT OR BEFORE the signal (no look-ahead)
    entry_options, entry_snapshot_str, entry_snapshot_ts = load_options_data_before(
        entry_signal_time_est, symbol='SPY', max_delay_minutes=10
    )

    if entry_options is None:
        # No snapshot available at/before signal within max delay
        continue

    # Determine direction from the signal (1 = call, -1 = put)
    direction = int(row['signal'])
    option_type = 'C' if direction == 1 else 'P'

    # Use the minute close as the underlying price for selection
    underlying_price = row['close']

    # Find ATM option with fallback to later expirations if 0-DTE is too cheap
    entry_price, strike, strikes_otm, expiration_date = find_atm_option_with_fallback(
        entry_options, underlying_price, option_type, max_strikes_otm=2, min_price=0.50
    )
    if entry_price is None:
        continue

    # Extract the option row to get IV and expiration
    opt_rows = entry_options[
        (entry_options['strike'] == strike) & 
        (entry_options['type'] == option_type)
    ]
    # Filter to matching expiration
    opt_rows['expiration'] = pd.to_datetime(opt_rows['expiration'])
    opt_rows = opt_rows[opt_rows['expiration'].dt.date == expiration_date]
    
    if opt_rows.empty:
        continue
    opt_row = opt_rows.iloc[0]
    entry_iv = opt_row.get('implied_volatility', np.nan)
    expiration = pd.to_datetime(opt_row['expiration'])

    if pd.isna(entry_iv) or entry_iv <= 0:
        continue

    # Calculate profit and stop targets
    profit_target = entry_price * 1.30  # +30%
    stop_loss = entry_price * 0.95      # -5%

    # Determine entry_time (snapshot time) and convert to naive EST index for SPY ticks
    entry_time = pd.Timestamp(entry_snapshot_ts).tz_convert('America/New_York').tz_localize(None)

    # Compute days to expiry (fractional days until market close on expiration date)
    market_close = expiration.replace(hour=16, minute=0, second=0)
    time_to_close = (market_close - entry_time).total_seconds() / (24 * 3600)
    dte_days = max(time_to_close, 1 / (24 * 60))  # At least 1 minute

    risk_free_rate = 0.045  # 4.5%

    greeks_entry = calculate_greeks(
        S=underlying_price,
        K=strike,
        T=dte_days,
        r=risk_free_rate,
        sigma=entry_iv,
        option_type=option_type
    )
    
    # Now check P&L at EVERY SECOND from entry to exit
    # Filter SPY 1-second data from entry time onwards
    exit_time = None
    exit_price = None
    exit_reason = None
    
    # Get all ticks after entry
    future_ticks = spy_1sec[spy_1sec.index > entry_time].copy()
    
    if future_ticks.empty:
        continue
    
    # Check each second
    for tick_time, tick_row in future_ticks.iterrows():
        current_spy_price = tick_row['price']
        time_elapsed_days = (tick_time - entry_time).total_seconds() / (24 * 3600)
        
        # Update time to expiry
        current_dte = dte_days - time_elapsed_days
        if current_dte <= 0:
            current_dte = 1 / (24 * 60)  # 1 minute minimum
        
        # Interpolate option price using Greeks
        interpolated_price = interpolate_option_price_with_greeks(
            initial_price=entry_price,
            initial_underlying=underlying_price,
            current_underlying=current_spy_price,
            time_elapsed_days=time_elapsed_days,
            greeks=greeks_entry
        )
        
        # Check profit target
        if interpolated_price >= profit_target:
            exit_time = tick_time
            exit_price = interpolated_price
            exit_reason = 'profit_target'
            break
        
        # Check stop loss
        if interpolated_price <= stop_loss:
            exit_time = tick_time
            exit_price = interpolated_price
            exit_reason = 'stop_loss'
            break
    
    # If no exit triggered, mark as expired at end of day
    if exit_time is None:
        exit_time = future_ticks.index[-1]
        time_elapsed_days = (exit_time - entry_time).total_seconds() / (24 * 3600)
        exit_price = interpolate_option_price_with_greeks(
            initial_price=entry_price,
            initial_underlying=underlying_price,
            current_underlying=future_ticks.iloc[-1]['price'],
            time_elapsed_days=time_elapsed_days,
            greeks=greeks_entry
        )
        exit_reason = 'expired'
    
    # Calculate P&L
    pnl = exit_price - entry_price
    pnl_pct = (pnl / entry_price) * 100
    
    trades.append({
        'entry_time': entry_time,
        'exit_time': exit_time,
        'entry_price': entry_price,
        'exit_price': exit_price,
        'strike': strike,
        'expiration_date': expiration_date,
        'dte_at_entry': dte_days,
        'entry_spy': underlying_price,
        'exit_spy': future_ticks.loc[exit_time]['price'] if exit_time in future_ticks.index else None,
        'pnl': pnl,
        'pnl_pct': pnl_pct,
        'exit_reason': exit_reason,
        'duration_seconds': (exit_time - entry_time).total_seconds(),
        'entropy_at_entry': row['entropy'],
        'entropy_percentile': row['entropy_percentile'],
        'status': 'closed'
    })

# ============================================================================
# 8. Results
# ============================================================================
print("\n" + "="*80)
print("BACKTEST RESULTS - February 2, 2026 (WITH ENTROPY FILTER)")
print("="*80)

if not trades:
    print("\nNo trades executed!")
    sys.exit(0)

trades_df = pd.DataFrame(trades)

print(f"\nTotal Trades: {len(trades_df)}")
print(f"Winning Trades: {len(trades_df[trades_df['pnl'] > 0])}")
print(f"Losing Trades: {len(trades_df[trades_df['pnl'] < 0])}")
print(f"Win Rate: {len(trades_df[trades_df['pnl'] > 0]) / len(trades_df) * 100:.1f}%")

winners = trades_df[trades_df['pnl'] > 0]
losers = trades_df[trades_df['pnl'] < 0]

if len(winners) > 0 and len(losers) > 0:
    avg_win = winners['pnl'].mean()
    avg_loss = abs(losers['pnl'].mean())
    win_loss_ratio = avg_win / avg_loss if avg_loss > 0 else np.inf
    print(f"Win/Loss Ratio: {win_loss_ratio:.2f}x")

print(f"\nP&L:")
print(f"  Total: ${trades_df['pnl'].sum():.2f}")
print(f"  Average per trade: ${trades_df['pnl'].mean():.2f}")
print(f"  Average %: {trades_df['pnl_pct'].mean():.2f}%")

# Calculate return on starting capital (assuming $10k)
starting_capital = 10000
total_return_pct = (trades_df['pnl'].sum() / starting_capital) * 100
print(f"  Return on ${starting_capital:,}: {total_return_pct:.2f}%")

print(f"\nEntropy Stats at Entry:")
print(f"  Mean entropy: {trades_df['entropy_at_entry'].mean():.3f} bits")
print(f"  Median entropy: {trades_df['entropy_at_entry'].median():.3f} bits")
print(f"  Mean percentile: {trades_df['entropy_percentile'].mean():.1f}%")
print(f"  (Threshold was: {ENTROPY_PERCENTILE_THRESHOLD}%)")

print(f"\nExit Reasons:")
for reason in ['profit_target', 'stop_loss', 'expired']:
    count = len(trades_df[trades_df['exit_reason'] == reason])
    pct = count / len(trades_df) * 100 if len(trades_df) > 0 else 0
    print(f"  {reason}: {count} ({pct:.1f}%)")

print(f"\nDuration Stats:")
print(f"  Average: {trades_df['duration_seconds'].mean() / 60:.1f} minutes")
print(f"  Median: {trades_df['duration_seconds'].median() / 60:.1f} minutes")

print("\n" + "="*80)
print("TRADE DETAILS:")
print("="*80)
for idx, trade in trades_df.iterrows():
    print(f"\nTrade {idx + 1}:")
    print(f"  Entry: {trade['entry_time']} @ ${trade['entry_price']:.2f} (SPY ${trade['entry_spy']:.2f})")
    print(f"  Entropy: {trade['entropy_at_entry']:.3f} bits ({trade['entropy_percentile']:.1f}%ile)")
    print(f"  Exit:  {trade['exit_time']} @ ${trade['exit_price']:.2f} (SPY ${trade['exit_spy']:.2f})")
    print(f"  Strike: ${trade['strike']:.2f}")
    print(f"  P&L: ${trade['pnl']:.2f} ({trade['pnl_pct']:.2f}%)")
    print(f"  Duration: {trade['duration_seconds'] / 60:.1f} minutes")
    print(f"  Exit: {trade['exit_reason']}")

# Save results
output_file = '/Users/nate/quant/thats_my_quantv1/1_month_data/backtest_feb2_with_entropy.csv'
trades_df.to_csv(output_file, index=False)
print(f"\n✓ Results saved to: {output_file}")

print("\n" + "="*80)
print("COMPARISON WITH ORIGINAL (NO ENTROPY FILTER):")
print("="*80)
print(f"\nOriginal backtest (backtest_feb2_greeks.csv):")
print(f"  • 86 trades, 22.1% win rate, -0.00% return")
print(f"  • W/L ratio: 1.18x")
print(f"\nWith entropy filter (this run):")
print(f"  • {len(trades_df)} trades, {len(trades_df[trades_df['pnl'] > 0]) / len(trades_df) * 100:.1f}% win rate, {total_return_pct:.2f}% return")
if len(winners) > 0 and len(losers) > 0:
    print(f"  • W/L ratio: {win_loss_ratio:.2f}x")
print(f"\nEntropy filtering removed {signals_before_filter - signals_after_filter} signals ({(signals_before_filter - signals_after_filter) / signals_before_filter * 100:.1f}%)")
print(f"This kept only the {ENTROPY_PERCENTILE_THRESHOLD}% most predictable market conditions.")

print("\n" + "="*80)
