#!/usr/bin/env python
"""
15-Minute Options Scalping Backtest with REAL OPTIONS DATA + INDICATORS
Uses actual options chain snapshots + Greeks interpolation + ATR/MACD filter
Relaxed filters: 10% less selective than pure scalping version
"""

import pandas as pd
import numpy as np
import sys
from datetime import datetime, timedelta
import glob
import yfinance as yf
from scipy.interpolate import interp1d

sys.path.append('/Users/nate/quant/thats_my_quantv1')

from backtester.positionsizer import SignalWeighted
from backtest_multi_factor_weighted import calculate_multi_factor_signal

print("=" * 80)
print("15-MINUTE OPTIONS SCALPING - REAL OPTIONS DATA")
print("Using Feb 2, 2026 Raspberry Pi Options Snapshots")
print("=" * 80)
print()

# =============================================================================
# CONFIGURATION - Change these to backtest different dates
# =============================================================================

BACKTEST_DATE = "2026-02-03"  # Format: YYYY-MM-DD
BACKTEST_START_HOUR = 7       # Start trading hour PST (7 AM PST = 10 AM EST)
BACKTEST_END_HOUR = 12        # Stop trading hour PST (12 PM PST = 3 PM EST, before last snapshot at 12:30)

# =============================================================================
# PARAMETERS
# =============================================================================

HOLD_MINUTES = 15
INITIAL_CAPITAL = 100000
TARGET_DELTA_MIN = 0.60
TARGET_DELTA_MAX = 0.80
MIN_SIGNAL_THRESHOLD = 0.36  # Decreased from 0.40 (10% more lenient)
PROFIT_TARGET_PCT = 30.0  # 30% profit target
STOP_LOSS_PCT = 5.0  # 5% stop loss
CAP_AT_TARGET_LEVELS = True  # Realistic assumption: orders execute at exact target/stop levels

# Position sizing - REALISTIC limits
MAX_POSITION_PCT = 5.0  # Maximum 5% of current capital per trade
MIN_POSITION_PCT = 2.0  # Minimum 2% of current capital per trade

# Trading window (set dynamically based on backtest date)
# Note: Using PST timezone since data collection is in PST
TRADING_START_TIME = pd.to_datetime(f'{BACKTEST_DATE} {BACKTEST_START_HOUR:02d}:00:00').tz_localize('America/Los_Angeles').tz_convert('America/New_York')
TRADING_END_TIME = pd.to_datetime(f'{BACKTEST_DATE} {BACKTEST_END_HOUR:02d}:00:00').tz_localize('America/Los_Angeles').tz_convert('America/New_York')  # Stop at 12 PM PST, before last snapshot

# =============================================================================
# LOAD SPY 1-MINUTE DATA FROM YFINANCE
# =============================================================================

print(f"Downloading SPY 1-minute data for {BACKTEST_DATE}...")
spy_ticker = yf.Ticker("SPY")
next_day = (pd.to_datetime(BACKTEST_DATE) + pd.Timedelta(days=1)).strftime('%Y-%m-%d')
spy_data = spy_ticker.history(start=BACKTEST_DATE, end=next_day, interval="1m")

if len(spy_data) == 0:
    print("ERROR: No data downloaded from yfinance!")
    print("Falling back to local data if available...")
    # Try local file
    try:
        spy_data = pd.read_csv('/Users/nate/quant/thats_my_quantv1/1_month_data/spy_1min_jan27.csv')
        spy_data['Datetime'] = pd.to_datetime(spy_data['Datetime'])
        spy_data.set_index('Datetime', inplace=True)
        spy_data.columns = spy_data.columns.str.lower()
        print(f"Loaded local data: {len(spy_data)} bars")
    except:
        print("Could not load local data either. Exiting.")
        sys.exit(1)
else:
    spy_data.columns = spy_data.columns.str.lower()
    spy_data = spy_data.between_time('09:30', '16:00')
    print(f"Downloaded {len(spy_data)} 1-minute bars")

print(f"SPY data range: {spy_data.index[0]} to {spy_data.index[-1]}")
print()

# =============================================================================
# COMPUTE INDICATORS (using top-performing combo from indicator selector)
# =============================================================================

print("Computing indicators (ATR-14, MACD, MACD Signal)...")
from backtester.indicators import compute_indicators

spy_data = compute_indicators(spy_data, close_col='close')

# Generate entry signals from indicators (73.7% accuracy from selector)
spy_data['macd_signal_change'] = spy_data['macd_signal'].diff()
spy_data['atr_change'] = spy_data['atr_14'].diff()

# Signal: MACD signal increasing + ATR increasing (volatility + momentum alignment)
spy_data['indicator_signal'] = 0
spy_data.loc[(spy_data['macd_signal_change'] > 0) & (spy_data['atr_change'] > 0), 'indicator_signal'] = 1

# Drop rows with NaN from indicator calculation
spy_data = spy_data.dropna(subset=['atr_14', 'macd_signal'])

print(f"Computed indicators. Valid bars: {len(spy_data)}")
print(f"Indicator signals generated: {(spy_data['indicator_signal'] == 1).sum()}")
print()

# =============================================================================
# LOAD ALL OPTIONS SNAPSHOTS
# =============================================================================

# Convert BACKTEST_DATE to format for file paths
date_formatted = BACKTEST_DATE.replace('-', '')  # 2026-02-02 -> 20260202
date_path = BACKTEST_DATE  # Keep hyphenated for directory path

print(f"Loading options chain snapshots from {BACKTEST_DATE}...")
options_files = sorted(glob.glob(f'/Users/nate/Options_data/intraday/*/{date_path}/SPY_options_{date_formatted}_*.csv'))

if len(options_files) == 0:
    print("ERROR: No options snapshots found!")
    print("Looking in: /Users/nate/Options_data/intraday/*/2026-02-02/")
    sys.exit(1)

print(f"Found {len(options_files)} options snapshots")

# Load all snapshots into a dictionary
options_snapshots = {}

# Parse the backtest date
backtest_year, backtest_month, backtest_day = map(int, BACKTEST_DATE.split('-'))

for file_path in options_files:
    # Extract time from filename (e.g., SPY_options_20260202_0945.csv -> 09:45)
    filename = file_path.split('/')[-1]
    time_str = filename.split('_')[-1].replace('.csv', '')
    hour = int(time_str[:2])
    minute = int(time_str[2:])
    
    # Create timestamp - snapshot filenames are in PST, convert to EST to match SPY data
    snapshot_time = pd.Timestamp(year=backtest_year, month=backtest_month, day=backtest_day, hour=hour, minute=minute, tz='America/Los_Angeles').tz_convert('America/New_York')
    
    # Load options data
    try:
        df = pd.read_csv(file_path)
        options_snapshots[snapshot_time] = df
    except Exception as e:
        print(f"Warning: Could not load {filename}: {e}")

snapshot_times = sorted(options_snapshots.keys())
print(f"Loaded {len(snapshot_times)} snapshots from {snapshot_times[0].strftime('%H:%M')} to {snapshot_times[-1].strftime('%H:%M')}")
print()

# Filter SPY data to only times we have options snapshots
first_snapshot = snapshot_times[0]
last_snapshot = snapshot_times[-1]
# Allow trading up until we can exit (15 min before last snapshot is no longer needed)
spy_data = spy_data[(spy_data.index >= first_snapshot)]
print(f"Using SPY data from {spy_data.index[0].strftime('%H:%M')} to {spy_data.index[-1].strftime('%H:%M')}")
print()

# =============================================================================
# HELPER FUNCTIONS
# =============================================================================

def find_best_option(options_df, target_delta_min, target_delta_max, option_type='call'):
    """
    Find the best option from the chain based on target delta range
    
    Args:
        options_df: DataFrame with option chain
        target_delta_min: Minimum target delta (absolute value)
        target_delta_max: Maximum target delta (absolute value)
        option_type: 'call' or 'put'
    """
    # Filter by option type
    type_code = 'C' if option_type == 'call' else 'P'
    options = options_df[options_df['type'] == type_code].copy()
    
    if len(options) == 0:
        return None
    
    # Find options within delta range
    options['delta_abs'] = options['delta'].abs()
    in_range = options[(options['delta_abs'] >= target_delta_min) & (options['delta_abs'] <= target_delta_max)]
    
    if len(in_range) == 0:
        # If no options in range, find closest
        options['delta_diff'] = abs(options['delta_abs'] - (target_delta_min + target_delta_max) / 2)
        best = options.loc[options['delta_diff'].idxmin()]
    else:
        # Pick the one closest to middle of range
        target_mid = (target_delta_min + target_delta_max) / 2
        in_range['delta_diff'] = abs(in_range['delta_abs'] - target_mid)
        best = in_range.loc[in_range['delta_diff'].idxmin()]
    
    return {
        'strike': best['strike'],
        'bid': best['bid'],
        'ask': best['ask'],
        'mark': (best['bid'] + best['ask']) / 2,
        'delta': best['delta'],
        'gamma': best['gamma'],
        'vega': best['vega'],
        'theta': best['theta'],
        'iv': best['implied_volatility'],
        'expiration': best['expiration']
    }


def interpolate_option_greeks(option_data, current_time, spy_price, option_type='call'):
    """
    Interpolate Greeks and price between snapshots
    Uses linear interpolation for time and adjusts for spot price movement
    
    Args:
        option_data: The entry option dict (unused, for compatibility)
        current_time: Current timestamp
        spy_price: Current SPY price
        option_type: 'call' or 'put'
    """
    # Find surrounding snapshots
    before_time = None
    after_time = None
    
    for t in snapshot_times:
        if t <= current_time:
            before_time = t
        if t > current_time and after_time is None:
            after_time = t
            break
    
    if before_time is None:
        before_time = snapshot_times[0]
    if after_time is None:
        # Past last snapshot - use last snapshot and extrapolate based on SPY movement
        after_time = snapshot_times[-1]
        before_time = snapshot_times[-1]
    
    # If exact match, use that snapshot
    if before_time == current_time:
        return find_best_option(options_snapshots[before_time], TARGET_DELTA_MIN, TARGET_DELTA_MAX, option_type)
    
    # Get options from both snapshots
    before_option = find_best_option(options_snapshots[before_time], TARGET_DELTA_MIN, TARGET_DELTA_MAX, option_type)
    
    if before_option is None:
        return None
    
    # If we only have one snapshot (at or past end of day), use it directly
    if after_time == before_time:
        return before_option
    
    after_option = find_best_option(options_snapshots[after_time], TARGET_DELTA_MIN, TARGET_DELTA_MAX, option_type)
    
    if after_option is None:
        return before_option  # Fall back to before_option
    
    # Linear interpolation weight
    total_seconds = (after_time - before_time).total_seconds()
    elapsed_seconds = (current_time - before_time).total_seconds()
    weight = elapsed_seconds / total_seconds if total_seconds > 0 else 0.5
    
    # Interpolate all fields
    interpolated = {
        'strike': before_option['strike'],  # Strike doesn't change
        'bid': before_option['bid'] * (1 - weight) + after_option['bid'] * weight,
        'ask': before_option['ask'] * (1 - weight) + after_option['ask'] * weight,
        'delta': before_option['delta'] * (1 - weight) + after_option['delta'] * weight,
        'gamma': before_option['gamma'] * (1 - weight) + after_option['gamma'] * weight,
        'vega': before_option['vega'] * (1 - weight) + after_option['vega'] * weight,
        'theta': before_option['theta'] * (1 - weight) + after_option['theta'] * weight,
        'iv': before_option['iv'] * (1 - weight) + after_option['iv'] * weight,
        'expiration': before_option['expiration']
    }
    
    interpolated['mark'] = (interpolated['bid'] + interpolated['ask']) / 2
    
    return interpolated

# =============================================================================
# BACKTEST LOGIC
# =============================================================================

print("Running 15-minute scalping backtest...")
print(f"Target delta range: {TARGET_DELTA_MIN:.2f} - {TARGET_DELTA_MAX:.2f}")
print(f"Minimum signal threshold: {MIN_SIGNAL_THRESHOLD:.2f}")
print()

trades = []
capital = INITIAL_CAPITAL
in_trade = False
entry_time = None
entry_option = None
entry_contracts = None
entry_spy_price = None
entry_signal = None
entry_option_type = None  # Track whether we entered calls or puts

# Track recent IVs for scoring
recent_ivs = []

for i in range(60, len(spy_data) - HOLD_MINUTES):
    current_time = spy_data.index[i]
    current_bar = spy_data.iloc[i]
    spy_price = current_bar['close']
    
    # Skip if already in trade
    if in_trade:
        # Check exit conditions every bar
        minutes_elapsed = (current_time - entry_time).total_seconds() / 60
        
        # Get current option price for P&L check (use same type as entry)
        current_option = interpolate_option_greeks(None, current_time, spy_price, option_type=entry_option_type)
        
        if current_option is None:
            # Can't get option price, skip this bar
            continue
        
        current_mark = current_option['mark']
        entry_mark = entry_option['mark']
        pnl_pct = ((current_mark - entry_mark) / entry_mark) * 100
        
        # Check exit conditions
        should_exit = False
        exit_reason = None
        
        if pnl_pct >= PROFIT_TARGET_PCT:
            should_exit = True
            # Realistic assumption: in live trading, profit target executes at +30%
            if CAP_AT_TARGET_LEVELS:
                pnl_pct = PROFIT_TARGET_PCT  # Cap at exactly +30%
            exit_reason = f"Profit Target ({pnl_pct:.1f}%)"
        elif pnl_pct <= -STOP_LOSS_PCT:
            should_exit = True
            # Realistic assumption: in live trading, stop would execute at -5%
            if CAP_AT_TARGET_LEVELS:
                pnl_pct = -STOP_LOSS_PCT  # Cap at exactly -5%
            exit_reason = f"Stop Loss ({pnl_pct:.1f}%)"
        elif minutes_elapsed >= HOLD_MINUTES:
            should_exit = True
            exit_reason = f"Time Limit ({minutes_elapsed:.1f} min)"
        
        if should_exit:
            # EXIT TRADE
            exit_spy_price = spy_price
            exit_option = current_option
            
            # Calculate P&L (using capped pnl_pct if stop loss)
            option_pnl_per_contract = (entry_mark * (pnl_pct / 100)) * 100  # Use pnl_pct for accurate calculation
            total_pnl = entry_contracts * option_pnl_per_contract
            
            capital += total_pnl
            
            trade_record = {
                'entry_time': entry_time,
                'exit_time': current_time,
                'hold_minutes': minutes_elapsed,
                'exit_reason': exit_reason,
                'option_type': entry_option_type,  # Track whether it was a call or put
                'entry_spy': entry_spy_price,
                'exit_spy': exit_spy_price,
                'spy_move_pct': ((exit_spy_price - entry_spy_price) / entry_spy_price) * 100,
                'strike': entry_option['strike'],
                'entry_option_mark': entry_mark,
                'exit_option_mark': current_mark,
                'entry_delta': entry_option['delta'],
                'entry_gamma': entry_option['gamma'],
                'entry_iv': entry_option['iv'],
                'contracts': entry_contracts,
                'pnl_per_contract': option_pnl_per_contract,
                'total_pnl': total_pnl,
                'pnl_pct': pnl_pct,
                'signal_strength': entry_signal,
                'capital': capital
            }
            trades.append(trade_record)
            
            in_trade = False
            
        continue
    
    # ENTRY LOGIC
    # Filter: Only trade during window with good snapshot coverage
    if current_time < TRADING_START_TIME or current_time > TRADING_END_TIME:
        continue
    
    # Calculate momentum over last 6 minutes to determine direction FIRST
    if i < 66:
        continue
    
    recent_prices = spy_data.iloc[i-6:i+1]['close'].values
    
    # Determine direction from momentum
    roc = (recent_prices[-1] - recent_prices[-6]) / recent_prices[-6] * 100
    direction = 'call' if roc >= 0 else 'put'
    
    # Get current option data with correct direction
    current_option = interpolate_option_greeks(None, current_time, spy_price, option_type=direction)
    
    # If we can't find an option in the preferred direction, skip the trade
    # DO NOT fall back to opposite direction - that would bet against our signal!
    if current_option is None:
        continue
    
    # Track IV for expansion score
    recent_ivs.append(current_option['iv'])
    if len(recent_ivs) > 60:
        recent_ivs = recent_ivs[-60:]
    
    recent_iv_low = min(recent_ivs) if len(recent_ivs) > 0 else current_option['iv']
    recent_iv_high = max(recent_ivs) if len(recent_ivs) > 0 else current_option['iv']
    
    # Estimate liquidity based on time of day
    hour = current_time.hour
    if 10 <= hour < 15:
        volume = 8000
        open_interest = 15000
    else:
        volume = 3000
        open_interest = 8000
    
    # Calculate days to expiration
    expiration = pd.to_datetime(current_option['expiration']).tz_localize('America/New_York')
    dte = (expiration - current_time).days + (expiration - current_time).seconds / 86400
    
    # Calculate multi-factor signal (now returns direction too, which should match what we already determined)
    signal_strength, factors, calc_direction = calculate_multi_factor_signal(
        delta=current_option['delta'],
        gamma=current_option['gamma'],
        spot_price=spy_price,
        recent_prices=recent_prices,
        bid=current_option['bid'],
        ask=current_option['ask'],
        mark=current_option['mark'],
        volume=volume,
        open_interest=open_interest,
        current_iv=current_option['iv'],
        recent_iv_low=recent_iv_low,
        recent_iv_high=recent_iv_high,
        dte=dte
    )
    
    # BOOST signal if traditional indicators align (ATR + MACD from 73.7% accuracy combo)
    if current_bar['indicator_signal'] == 1:
        signal_strength = min(signal_strength * 1.15, 1.0)  # 15% boost (more aggressive), cap at 1.0
    
    # Check minimum signal threshold
    if signal_strength < MIN_SIGNAL_THRESHOLD:
        continue
    
    # Calculate position size - Use 5% of current (compounded) capital max
    # Scale from MIN_POSITION_PCT to MAX_POSITION_PCT based on signal strength
    signal_range = 1.0 - MIN_SIGNAL_THRESHOLD  # 1.0 - 0.4 = 0.6
    signal_normalized = (signal_strength - MIN_SIGNAL_THRESHOLD) / signal_range  # 0.0 to 1.0
    
    position_pct = MIN_POSITION_PCT + (MAX_POSITION_PCT - MIN_POSITION_PCT) * signal_normalized
    position_pct = min(position_pct, MAX_POSITION_PCT)  # Cap at max
    
    # Calculate position value based on CURRENT capital (compounded)
    position_value = capital * (position_pct / 100)
    contracts = int(position_value / (current_option['mark'] * 100))
    
    if contracts < 1:
        continue
    
    # ENTER TRADE
    in_trade = True
    entry_time = current_time
    entry_option = current_option
    entry_contracts = int(contracts)
    entry_spy_price = spy_price
    entry_signal = signal_strength
    entry_option_type = direction  # Store the option type (call or put)
    
    print(f"ENTRY @ {entry_time.strftime('%H:%M')} | {direction.upper()} | SPY: ${spy_price:.2f} | Strike: {current_option['strike']:.0f} | Signal: {signal_strength:.3f} | {entry_contracts} contracts")

# =============================================================================
# RESULTS
# =============================================================================

print()
print("=" * 80)
print("BACKTEST RESULTS")
print("=" * 80)
print()

if len(trades) == 0:
    print("No trades executed!")
    print(f"Final capital: ${capital:,.0f}")
else:
    trades_df = pd.DataFrame(trades)
    
    # Summary stats
    total_trades = len(trades_df)
    winning_trades = len(trades_df[trades_df['total_pnl'] > 0])
    losing_trades = len(trades_df[trades_df['total_pnl'] <= 0])
    win_rate = winning_trades / total_trades * 100
    
    total_pnl = trades_df['total_pnl'].sum()
    avg_pnl = trades_df['total_pnl'].mean()
    avg_win = trades_df[trades_df['total_pnl'] > 0]['total_pnl'].mean() if winning_trades > 0 else 0
    avg_loss = trades_df[trades_df['total_pnl'] <= 0]['total_pnl'].mean() if losing_trades > 0 else 0
    
    final_capital = capital
    total_return_pct = (final_capital - INITIAL_CAPITAL) / INITIAL_CAPITAL * 100
    
    print(f"Initial Capital: ${INITIAL_CAPITAL:,.0f}")
    print(f"Final Capital:   ${final_capital:,.0f}")
    print(f"Total Return:    ${total_pnl:,.0f} ({total_return_pct:+.2f}%)")
    print()
    
    print(f"Total Trades:    {total_trades}")
    print(f"Winners:         {winning_trades} ({win_rate:.1f}%)")
    print(f"Losers:          {losing_trades}")
    print()
    
    print(f"Average P&L:     ${avg_pnl:,.0f}")
    print(f"Average Win:     ${avg_win:,.0f}")
    print(f"Average Loss:    ${avg_loss:,.0f}")
    if avg_loss != 0:
        print(f"Win/Loss Ratio:  {abs(avg_win / avg_loss):.2f}")
    print()
    
    print(f"Best Trade:      ${trades_df['total_pnl'].max():,.0f}")
    print(f"Worst Trade:     ${trades_df['total_pnl'].min():,.0f}")
    print()
    
    # Signal strength analysis
    print("Signal Strength Analysis:")
    print(f"  Average Signal:  {trades_df['signal_strength'].mean():.3f}")
    print(f"  Signal Range:    {trades_df['signal_strength'].min():.3f} - {trades_df['signal_strength'].max():.3f}")
    
    # Correlation between signal strength and P&L
    if len(trades_df) > 3:
        correlation = trades_df['signal_strength'].corr(trades_df['total_pnl'])
        print(f"  Signal/P&L Corr: {correlation:+.3f}")
    print()
    
    # Greeks analysis
    print("Greeks Analysis:")
    print(f"  Avg Entry Delta: {trades_df['entry_delta'].mean():.3f}")
    print(f"  Avg Entry Gamma: {trades_df['entry_gamma'].mean():.4f}")
    print(f"  Avg Entry IV:    {trades_df['entry_iv'].mean():.3f}")
    print()
    
    # Exit reason breakdown
    print("Exit Reason Breakdown:")
    exit_counts = trades_df['exit_reason'].value_counts()
    for reason, count in exit_counts.items():
        pct = count / total_trades * 100
        avg_pnl = trades_df[trades_df['exit_reason'] == reason]['total_pnl'].mean()
        print(f"  {reason}: {count} trades ({pct:.1f}%) - Avg P&L: ${avg_pnl:,.0f}")
    print()
    
    # Save results
    # Save trades to CSV
    date_str = BACKTEST_DATE.replace('-', '_')  # 2026-02-02 -> 2026_02_02
    output_file = f'1_month_data/backtest_15min_with_indicators_{date_str}.csv'
    trades_df.to_csv(output_file, index=False)
    print(f"Trades saved to: {output_file}")
    print()
    
    # Show all trades
    print("=" * 80)
    print("ALL TRADES")
    print("=" * 80)
    print()
    
    for idx, trade in trades_df.iterrows():
        status = "✅ WIN" if trade['total_pnl'] > 0 else "❌ LOSS"
        print(f"Trade {idx + 1}: {status}")
        print(f"  Entry:  {trade['entry_time'].strftime('%H:%M')} @ SPY ${trade['entry_spy']:.2f} | Strike {trade['strike']:.0f}")
        print(f"  Exit:   {trade['exit_time'].strftime('%H:%M')} @ SPY ${trade['exit_spy']:.2f} ({trade['spy_move_pct']:+.2f}%)")
        print(f"  Signal: {trade['signal_strength']:.3f} | Delta: {trade['entry_delta']:.2f} | Gamma: {trade['entry_gamma']:.4f}")
        print(f"  Option: ${trade['entry_option_mark']:.2f} → ${trade['exit_option_mark']:.2f} ({trade['pnl_pct']:+.1f}%)")
        print(f"  P&L:    ${trade['total_pnl']:,.0f} | {trade['contracts']:.0f} contracts")
        print()

print("=" * 80)
print("BACKTEST COMPLETE")
print("=" * 80)
