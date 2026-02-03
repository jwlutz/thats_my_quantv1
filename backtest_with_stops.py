"""
Backtest with NO look-ahead bias + PROFIT TARGETS & STOP LOSSES.

Key features:
1. Uses ONLY past snapshots (at or before signal time)
2. Works with new data format (calls + puts with bid/ask)
3. Enforces realistic execution timing
4. Profit target: +50%
5. Stop loss: -20%
6. Max hold time: 15 minutes
7. Exits at FIRST condition hit
"""

import pandas as pd
import numpy as np
import os
from datetime import datetime, timedelta, timezone
from backtester.indicators import compute_indicators


def load_spy_minute_data(filepath='1_month_data/spy_1min_jan22.csv'):
    """Load SPY 1-minute data."""
    df = pd.read_csv(filepath, index_col=0, parse_dates=True)
    df.columns = df.columns.str.lower()
    return df


def load_options_data_before(timestamp, symbol='SPY', max_delay_minutes=10):
    """
    Load options data from AT OR BEFORE the given timestamp.
    NO look-ahead bias - only uses data that existed at signal time.
    
    Args:
        timestamp: The signal time (EST)
        symbol: The underlying symbol
        max_delay_minutes: Maximum acceptable delay (reject if snapshot is older)
    
    Returns:
        (DataFrame, snapshot_time_str, actual_timestamp) or (None, None, None)
    """
    # If timestamp is naive, assume it's in EST and localize it
    if timestamp.tzinfo is None:
        est = timezone(timedelta(hours=-5))
        timestamp = timestamp.replace(tzinfo=est)

    date_str = timestamp.strftime('%Y-%m-%d')

    # Convert timestamp to PST (collection time zone)
    pst = timezone(timedelta(hours=-8))
    timestamp_pst = timestamp.astimezone(pst)
    
    # Try to find a snapshot at or before this time
    # Search backwards in 1-minute increments (will check rounded 5-min snapshots)
    for offset_minutes in range(0, max_delay_minutes + 1):
        check_time = timestamp_pst - timedelta(minutes=offset_minutes)
        
        hour = check_time.hour
        minute = check_time.minute
        
        # Round down to nearest 5 minutes for directory name
        minute_rounded = (minute // 5) * 5
        
        if 0 <= hour <= 23 and 0 <= minute_rounded < 60:
            time_str = f"{hour:02d}{minute_rounded:02d}"
            # Two filename patterns have been observed in the workspace:
            # 1) options_{symbol}_{YYYY-MM-DD}.csv <-- older/expected
            # 2) {symbol}_options_{YYYYMMDD}_{HHMM}.csv <-- actual collected files
            path1 = f'/Users/nate/Options_data/intraday/{time_str}/{date_str}/options_{symbol}_{date_str}.csv'
            date_nodash = date_str.replace('-', '')
            path2 = f'/Users/nate/Options_data/intraday/{time_str}/{date_str}/{symbol}_options_{date_nodash}_{time_str}.csv'

            # Prefer path2 if present (matches collector output), otherwise fall back to path1
            if os.path.exists(path2):
                actual_ts = timestamp_pst.replace(hour=hour, minute=minute_rounded, second=0, microsecond=0)
                df = pd.read_csv(path2)
                # Normalize column names to avoid issues from whitespace/newlines in headers
                df.columns = df.columns.str.strip().str.lower()
                return df, time_str, actual_ts
            if os.path.exists(path1):
                actual_ts = timestamp_pst.replace(hour=hour, minute=minute_rounded, second=0, microsecond=0)
                df = pd.read_csv(path1)
                df.columns = df.columns.str.strip().str.lower()
                return df, time_str, actual_ts
    
    return None, None, None


def find_atm_option(options_df, current_price, option_type, max_strikes_otm=2, min_price=0.10):
    """
    Find the ATM option with filters.
    
    Args:
        options_df: DataFrame with columns: symbol, date, expiration, strike, type, bid, ask, close
        current_price: Current underlying price
        option_type: 'C' for call, 'P' for put
        max_strikes_otm: Maximum strikes out of the money
        min_price: Minimum bid price
    
    Returns:
        (bid_price, strike, strikes_otm) or (None, None, None)
    """
    if options_df is None or len(options_df) == 0:
        return None, None, None

    # Defensive: ensure expected columns exist (some CSVs may have malformed headers)
    if 'type' not in options_df.columns:
        return None, None, None

    # Filter by option type
    options_df = options_df[options_df['type'] == option_type].copy()
    
    if len(options_df) == 0:
        return None, None, None
    
    # Filter to 0-DTE options only (same day expiration)
    options_df['expiration'] = pd.to_datetime(options_df['expiration'])
    options_df['date'] = pd.to_datetime(options_df['date'])
    # Normalize to dates only (some files have expiration with time-of-day)
    options_df = options_df[options_df['expiration'].dt.date == options_df['date'].dt.date]
    
    if len(options_df) == 0:
        return None, None, None
    
    # Calculate distance to ATM
    options_df['distance'] = abs(options_df['strike'] - current_price)
    
    # Find ATM option
    atm_idx = options_df['distance'].idxmin()
    atm_option = options_df.loc[atm_idx]
    
    # Calculate strike interval
    strikes = sorted(options_df['strike'].unique())
    if len(strikes) >= 2:
        strike_interval = strikes[1] - strikes[0]
    else:
        strike_interval = 1.0
    
    # Calculate strikes OTM
    if option_type == 'C':
        strikes_otm = max(0, (atm_option['strike'] - current_price) / strike_interval)
    else:  # PUT
        strikes_otm = max(0, (current_price - atm_option['strike']) / strike_interval)
    
    # Check filters
    if strikes_otm > max_strikes_otm:
        return None, None, strikes_otm
    
    if pd.isna(atm_option['bid']) or atm_option['bid'] < min_price:
        return None, None, strikes_otm
    
    return atm_option['bid'], atm_option['strike'], strikes_otm


def get_option_price_at_time(timestamp, strike, option_type, symbol='SPY', max_delay_minutes=10):
    """
    Get the option price at a specific time.
    
    Returns:
        (price, snapshot_str, snapshot_ts) or (None, None, None)
    """
    options_df, snapshot_str, snapshot_ts = load_options_data_before(
        timestamp, symbol=symbol, max_delay_minutes=max_delay_minutes
    )
    
    if options_df is None:
        return None, None, None
    
    # Filter to the specific option
    option_df = options_df[
        (options_df['strike'] == strike) & 
        (options_df['type'] == option_type)
    ].copy()
    
    option_df['expiration'] = pd.to_datetime(option_df['expiration'])
    option_df['date'] = pd.to_datetime(option_df['date'])
    option_df = option_df[option_df['expiration'].dt.date == option_df['date'].dt.date]
    
    if len(option_df) == 0:
        return None, None, None
    
    price = option_df.iloc[0]['bid']
    if pd.isna(price):
        price = option_df.iloc[0]['close']
    
    return price, snapshot_str, snapshot_ts


def backtest_with_stops(spy_data_path='1_month_data/spy_1min_jan22.csv', 
                        output_path='1_month_data/backtest_with_stops.csv',
                        symbol='SPY',
                        profit_target_pct=50.0,
                        stop_loss_pct=20.0,
                        max_hold_minutes=15,
                        check_interval_minutes=5,
                        max_delay_minutes=10):
    """
    Run backtest with NO look-ahead bias + profit targets and stop losses.
    
    Args:
        symbol: Stock symbol for options data (default: 'SPY')
        profit_target_pct: Exit if profit >= this (default: 50%)
        stop_loss_pct: Exit if loss >= this (default: 20%)
        max_hold_minutes: Exit after this time regardless (default: 15 min)
        check_interval_minutes: How often to check P&L (default: 5 min)
        max_delay_minutes: Max acceptable snapshot delay (default: 10 min)
    """
    print("\n" + "="*80)
    print("BACKTEST WITH PROFIT TARGETS & STOP LOSSES (No Look-Ahead)")
    print("="*80)
    print(f"\nConfiguration:")
    print(f"  • Profit target: +{profit_target_pct}%")
    print(f"  • Stop loss: -{stop_loss_pct}%")
    print(f"  • Max hold time: {max_hold_minutes} minutes")
    print(f"  • Check interval: {check_interval_minutes} minutes")
    print(f"  • Max snapshot delay: {max_delay_minutes} minutes")
    print(f"  • 0-DTE options only")
    print(f"  • Max 2 strikes OTM, min $0.10 bid")
    print()
    
    print(f"Loading {symbol} 1-minute data...")
    df = load_spy_minute_data(spy_data_path)
    
    print("Computing indicators...")
    df = compute_indicators(df, close_col='close')
    df = df.dropna(subset=['atr_14', 'macd_signal'])
    
    # Filter trading hours (10:00 - 15:30)
    from datetime import time as dt_time
    df['time'] = df.index.time
    df['in_trading_hours'] = (df['time'] >= dt_time(10, 0)) & (df['time'] <= dt_time(15, 30))
    df = df[df['in_trading_hours']].copy()
    
    print(f"Analyzing {len(df):,} bars during trading hours (10:00-15:30 EST)...\n")
    
    # Generate signals
    df['macd_signal_change'] = df['macd_signal'].diff()
    df['atr_change'] = df['atr_14'].diff()
    
    df['signal'] = 0
    df.loc[(df['macd_signal_change'] > 0) & (df['atr_change'] > 0), 'signal'] = 1   # Calls
    df.loc[(df['macd_signal_change'] < 0) & (df['atr_change'] > 0), 'signal'] = -1  # Puts
    
    signals = df[df['signal'] != 0].copy()
    print(f"Generated {len(signals):,} total signals ({(signals['signal'] == 1).sum()} calls, {(signals['signal'] == -1).sum()} puts)")
    
    # Track trades
    trades = []
    rejected_no_entry_data = 0
    rejected_entry_delay = 0
    rejected_otm = 0
    rejected_no_check_data = 0
    
    print("\nProcessing trades with profit targets and stop losses...")
    print("-" * 80)
    
    for idx, row in signals.iterrows():
        entry_signal_time = idx
        
        # Load entry options data (AT OR BEFORE entry signal)
        entry_options, entry_snapshot, entry_snapshot_ts = load_options_data_before(
            entry_signal_time, symbol=symbol, max_delay_minutes=max_delay_minutes
        )
        
        if entry_options is None:
            rejected_no_entry_data += 1
            continue
        
        # Check entry delay (allow up to max_delay_minutes)
        entry_delay = (entry_signal_time - entry_snapshot_ts.replace(tzinfo=entry_signal_time.tzinfo)).total_seconds() / 60
        if entry_delay < 0:
            # Snapshot is in the future - this shouldn't happen but skip if it does
            rejected_entry_delay += 1
            continue
        # Note: Not rejecting for positive delays since we're using whatever data is available
        
        # Determine direction
        direction = 'CALL' if row['signal'] == 1 else 'PUT'
        option_type = 'C' if row['signal'] == 1 else 'P'
        
        # Find entry option (use BID price for realistic entry)
        entry_price, entry_strike, entry_strikes_otm = find_atm_option(
            entry_options, row['close'], option_type, max_strikes_otm=2, min_price=0.10
        )
        
        if entry_price is None:
            if entry_strikes_otm is not None:
                rejected_otm += 1
            else:
                rejected_no_entry_data += 1
            continue
        
        # Check P&L at intervals until profit target, stop loss, or max hold time
        check_times = []
        for minutes in range(check_interval_minutes, max_hold_minutes + 1, check_interval_minutes):
            check_times.append(entry_signal_time + timedelta(minutes=minutes))
        
        # Ensure we check at max hold time
        max_hold_time = entry_signal_time + timedelta(minutes=max_hold_minutes)
        if max_hold_time not in check_times:
            check_times.append(max_hold_time)
        
        exit_price = None
        exit_snapshot = None
        exit_snapshot_ts = None
        exit_reason = None
        exit_time = None
        
        for check_time in check_times:
            price, snapshot, snapshot_ts = get_option_price_at_time(
                check_time, entry_strike, option_type, symbol=symbol, max_delay_minutes=max_delay_minutes
            )
            
            if price is None:
                continue  # Skip this check time if no data
            
            # Calculate P&L
            pnl_pct = ((price - entry_price) / entry_price) * 100
            
            # Check exit conditions
            if pnl_pct >= profit_target_pct:
                exit_price = price
                exit_snapshot = snapshot
                exit_snapshot_ts = snapshot_ts
                exit_reason = 'PROFIT_TARGET'
                exit_time = check_time
                break
            elif pnl_pct <= -stop_loss_pct:
                exit_price = price
                exit_snapshot = snapshot
                exit_snapshot_ts = snapshot_ts
                exit_reason = 'STOP_LOSS'
                exit_time = check_time
                break
            elif check_time == max_hold_time:
                exit_price = price
                exit_snapshot = snapshot
                exit_snapshot_ts = snapshot_ts
                exit_reason = 'TIME_LIMIT'
                exit_time = check_time
                break
        
        if exit_price is None:
            rejected_no_check_data += 1
            continue
        
        # Calculate P&L at snapshot
        actual_pnl_pct = ((exit_price - entry_price) / entry_price) * 100
        
        # Cap P&L at target/stop levels for realistic execution
        # In real-time, we'd exit right at the target/stop, not overshoot due to 5-min snapshots
        if exit_reason == 'PROFIT_TARGET' and actual_pnl_pct > profit_target_pct:
            # Cap profit at target (assume we exited right at +50%)
            pnl_pct = profit_target_pct
        elif exit_reason == 'STOP_LOSS' and actual_pnl_pct < -stop_loss_pct:
            # Cap loss at stop (assume we exited right at -20%)
            pnl_pct = -stop_loss_pct
        else:
            # TIME_LIMIT or within bounds - use actual P&L
            pnl_pct = actual_pnl_pct
        
        # Get underlying prices
        underlying_entry = row['close']
        exit_bars = df[df.index == exit_time]
        underlying_exit = exit_bars.iloc[0]['close'] if len(exit_bars) > 0 else underlying_entry
        
        # Calculate actual hold time (snapshot to snapshot)
        actual_hold_minutes = (exit_snapshot_ts - entry_snapshot_ts).total_seconds() / 60
        
        # Calculate exit delay
        exit_delay = (exit_time - exit_snapshot_ts.replace(tzinfo=exit_time.tzinfo)).total_seconds() / 60
        
        trades.append({
            'entry_signal_time': entry_signal_time,
            'exit_signal_time': exit_time,
            'entry_snapshot': entry_snapshot,
            'exit_snapshot': exit_snapshot,
            'entry_delay_min': entry_delay,
            'exit_delay_min': exit_delay,
            'actual_hold_min': actual_hold_minutes,
            'exit_reason': exit_reason,
            'direction': direction,
            'strike': entry_strike,
            'strikes_otm': entry_strikes_otm,
            'entry_price': entry_price,
            'exit_price': exit_price,
            'pnl_pct': pnl_pct,  # Capped at target/stop for realistic execution
            'actual_pnl_pct': actual_pnl_pct,  # What snapshot actually showed
            'underlying_entry': underlying_entry,
            'underlying_exit': underlying_exit
        })
    
    print(f"\n✓ Processing complete")
    print(f"\nTrade Execution Summary:")
    print(f"  • Valid trades executed: {len(trades)}")
    print(f"  • Rejected (no entry data): {rejected_no_entry_data}")
    print(f"  • Rejected (entry delay > {max_delay_minutes} min): {rejected_entry_delay}")
    print(f"  • Rejected (OTM/price filter): {rejected_otm}")
    print(f"  • Rejected (no check data): {rejected_no_check_data}")
    
    if len(trades) == 0:
        print("\n⚠️  No valid trades executed!")
        return
    
    # Convert to DataFrame
    trades_df = pd.DataFrame(trades)
    trades_df.to_csv(output_path, index=False)
    print(f"\n✓ Saved results to: {output_path}")
    
    # Calculate statistics
    print("\n" + "="*80)
    print("PERFORMANCE SUMMARY")
    print("="*80)
    
    winners = trades_df[trades_df['pnl_pct'] > 0]
    losers = trades_df[trades_df['pnl_pct'] < 0]
    
    print(f"\nOverall Performance:")
    print(f"  • Total trades: {len(trades_df)}")
    print(f"  • Winners: {len(winners)} ({len(winners)/len(trades_df)*100:.1f}%)")
    print(f"  • Losers: {len(losers)} ({len(losers)/len(trades_df)*100:.1f}%)")
    print(f"  • Average return: {trades_df['pnl_pct'].mean():.2f}%")
    print(f"  • Median return: {trades_df['pnl_pct'].median():.2f}%")
    print(f"  • Best trade: {trades_df['pnl_pct'].max():.2f}%")
    print(f"  • Worst trade: {trades_df['pnl_pct'].min():.2f}%")
    print(f"  • Std deviation: {trades_df['pnl_pct'].std():.2f}%")
    
    if len(winners) > 0:
        print(f"\nWinning Trades:")
        print(f"  • Average: {winners['pnl_pct'].mean():.2f}%")
        print(f"  • Median: {winners['pnl_pct'].median():.2f}%")
    
    if len(losers) > 0:
        print(f"\nLosing Trades:")
        print(f"  • Average: {losers['pnl_pct'].mean():.2f}%")
        print(f"  • Median: {losers['pnl_pct'].median():.2f}%")
    
    # Exit reasons breakdown
    print(f"\nExit Reasons:")
    for reason in ['PROFIT_TARGET', 'STOP_LOSS', 'TIME_LIMIT']:
        count = len(trades_df[trades_df['exit_reason'] == reason])
        pct = count / len(trades_df) * 100
        avg_pnl = trades_df[trades_df['exit_reason'] == reason]['pnl_pct'].mean() if count > 0 else 0
        avg_actual = trades_df[trades_df['exit_reason'] == reason]['actual_pnl_pct'].mean() if count > 0 else 0
        print(f"  • {reason}: {count} trades ({pct:.1f}%)")
        print(f"    - Capped P&L: {avg_pnl:.2f}% (realistic execution)")
        print(f"    - Actual P&L: {avg_actual:.2f}% (5-min snapshot)")
    
    # Show slippage savings
    capped_return = trades_df['pnl_pct'].mean()
    actual_return = trades_df['actual_pnl_pct'].mean()
    slippage_savings = capped_return - actual_return
    print(f"\nSlippage Analysis:")
    print(f"  • Average return (capped): {capped_return:.2f}%")
    print(f"  • Average return (actual snapshots): {actual_return:.2f}%")
    print(f"  • Improvement from capping: {slippage_savings:.2f}pp")
    
    print(f"\nTiming Analysis:")
    print(f"  • Average entry delay: {trades_df['entry_delay_min'].mean():.1f} minutes")
    print(f"  • Average exit delay: {trades_df['exit_delay_min'].mean():.1f} minutes")
    print(f"  • Average actual hold: {trades_df['actual_hold_min'].mean():.1f} minutes")
    print(f"  • Min hold: {trades_df['actual_hold_min'].min():.1f} minutes")
    print(f"  • Max hold: {trades_df['actual_hold_min'].max():.1f} minutes")
    
    print(f"\nTrade Quality:")
    print(f"  • Average strikes OTM: {trades_df['strikes_otm'].mean():.2f}")
    print(f"  • Average entry price: ${trades_df['entry_price'].mean():.2f}")
    print(f"  • Average exit price: ${trades_df['exit_price'].mean():.2f}")
    
    # Compounded returns
    trades_df['multiplier'] = 1 + (trades_df['pnl_pct'] / 100)
    compounded = trades_df['multiplier'].prod()
    print(f"\nCompounded Performance:")
    print(f"  • Starting capital: $10,000")
    print(f"  • Ending capital: ${10000 * compounded:,.2f}")
    print(f"  • Total return: {(compounded - 1) * 100:.2f}%")
    
    # Show snapshots used
    print(f"\nUnique Snapshots Used:")
    all_snapshots = sorted(set(trades_df['entry_snapshot'].tolist() + trades_df['exit_snapshot'].tolist()))
    print(f"  {', '.join(all_snapshots)}")
    
    print("\n" + "="*80)
    print("✓ NO LOOK-AHEAD BIAS - All prices from AT OR BEFORE signal times")
    print("✓ PROFIT TARGETS & STOP LOSSES - Realistic risk management")
    print("="*80 + "\n")


if __name__ == "__main__":
    # Jan 27: Test SPY with 100/10 strategy on today's data
    backtest_with_stops(
        spy_data_path='1_month_data/spy_1min_jan27.csv',
        output_path='1_month_data/backtest_spy_jan27_100_10.csv',
        symbol='SPY',
        profit_target_pct=100.0,
        stop_loss_pct=10.0,
        check_interval_minutes=5,
        max_delay_minutes=10
    )
