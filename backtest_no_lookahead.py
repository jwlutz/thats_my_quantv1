"""
Backtest with NO look-ahead bias.

Key features:
1. Uses ONLY past snapshots (at or before signal time)
2. Works with new data format (calls + puts with bid/ask)
3. Enforces realistic execution timing
4. Tracks actual hold times (which may vary)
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
    date_str = timestamp.strftime('%Y-%m-%d')
    
    # Convert timestamp to PST (collection time zone)
    pst = timezone(timedelta(hours=-8))
    timestamp_pst = timestamp.astimezone(pst)
    
    # Try to find a snapshot at or before this time
    # Search backwards in 5-minute increments
    for offset_minutes in range(0, max_delay_minutes + 5, 5):
        check_time = timestamp_pst - timedelta(minutes=offset_minutes)
        
        hour = check_time.hour
        minute = check_time.minute
        
        # Round down to nearest 5 minutes
        minute = (minute // 5) * 5
        
        if 0 <= hour <= 23 and 0 <= minute < 60:
            time_str = f"{hour:02d}{minute:02d}"
            path = f'/Users/nate/Options_data/intraday/{time_str}/{date_str}/options_{symbol}_{date_str}.csv'
            
            if os.path.exists(path):
                # Calculate actual timestamp of this snapshot
                actual_ts = timestamp_pst.replace(hour=hour, minute=minute, second=0, microsecond=0)
                return pd.read_csv(path), time_str, actual_ts
    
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
    
    # Filter by option type
    options_df = options_df[options_df['type'] == option_type].copy()
    
    if len(options_df) == 0:
        return None, None, None
    
    # Filter to 0-DTE options only (same day expiration)
    options_df['expiration'] = pd.to_datetime(options_df['expiration'])
    options_df['date'] = pd.to_datetime(options_df['date'])
    options_df = options_df[options_df['expiration'] == options_df['date']]
    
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


def backtest_no_lookahead(spy_data_path='1_month_data/spy_1min_jan22.csv', 
                          output_path='1_month_data/backtest_no_lookahead.csv',
                          max_delay_minutes=10):
    """
    Run backtest with NO look-ahead bias.
    Only uses option prices from AT OR BEFORE the signal time.
    """
    print("\n" + "="*80)
    print("BACKTEST WITH NO LOOK-AHEAD BIAS")
    print("="*80)
    print(f"\nConfiguration:")
    print(f"  • Max snapshot delay: {max_delay_minutes} minutes")
    print(f"  • Entry: Use snapshot AT OR BEFORE signal time")
    print(f"  • Exit: Use snapshot AT OR BEFORE exit time")
    print(f"  • 0-DTE options only")
    print(f"  • Max 2 strikes OTM, min $0.10 bid")
    print()
    
    print("Loading SPY 1-minute data...")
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
    rejected_no_exit_data = 0
    rejected_entry_delay = 0
    rejected_exit_delay = 0
    rejected_otm = 0
    rejected_no_exit_option = 0
    
    print("\nProcessing trades...")
    print("-" * 80)
    
    for idx, row in signals.iterrows():
        entry_signal_time = idx
        exit_signal_time = entry_signal_time + timedelta(minutes=15)
        
        # Load entry options data (AT OR BEFORE entry signal)
        entry_options, entry_snapshot, entry_snapshot_ts = load_options_data_before(
            entry_signal_time, max_delay_minutes=max_delay_minutes
        )
        
        if entry_options is None:
            rejected_no_entry_data += 1
            continue
        
        # Check entry delay
        entry_delay = (entry_signal_time - entry_snapshot_ts.replace(tzinfo=entry_signal_time.tzinfo)).total_seconds() / 60
        if entry_delay > max_delay_minutes:
            rejected_entry_delay += 1
            continue
        
        # Load exit options data (AT OR BEFORE exit signal)
        exit_options, exit_snapshot, exit_snapshot_ts = load_options_data_before(
            exit_signal_time, max_delay_minutes=max_delay_minutes
        )
        
        if exit_options is None:
            rejected_no_exit_data += 1
            continue
        
        # Check exit delay
        exit_delay = (exit_signal_time - exit_snapshot_ts.replace(tzinfo=exit_signal_time.tzinfo)).total_seconds() / 60
        if exit_delay > max_delay_minutes:
            rejected_exit_delay += 1
            continue
        
        # Ensure exit snapshot is after entry snapshot (no backwards time)
        if exit_snapshot <= entry_snapshot:
            rejected_no_exit_data += 1
            continue
        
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
        
        # Find exit option (same strike, use BID price since we're selling)
        exit_option_df = exit_options[
            (exit_options['strike'] == entry_strike) & 
            (exit_options['type'] == option_type)
        ].copy()
        
        exit_option_df['expiration'] = pd.to_datetime(exit_option_df['expiration'])
        exit_option_df['date'] = pd.to_datetime(exit_option_df['date'])
        exit_option_df = exit_option_df[exit_option_df['expiration'] == exit_option_df['date']]
        
        if len(exit_option_df) == 0:
            rejected_no_exit_option += 1
            continue
        
        exit_price = exit_option_df.iloc[0]['bid']
        if pd.isna(exit_price):
            exit_price = exit_option_df.iloc[0]['close']  # Fallback to close if bid missing
        
        # Calculate P&L
        pnl_pct = ((exit_price - entry_price) / entry_price) * 100
        
        # Get underlying prices
        underlying_entry = row['close']
        exit_bars = df[df.index == exit_signal_time]
        underlying_exit = exit_bars.iloc[0]['close'] if len(exit_bars) > 0 else underlying_entry
        
        # Calculate actual hold time (snapshot to snapshot)
        actual_hold_minutes = (exit_snapshot_ts - entry_snapshot_ts).total_seconds() / 60
        
        trades.append({
            'entry_signal_time': entry_signal_time,
            'exit_signal_time': exit_signal_time,
            'entry_snapshot': entry_snapshot,
            'exit_snapshot': exit_snapshot,
            'entry_delay_min': entry_delay,
            'exit_delay_min': exit_delay,
            'actual_hold_min': actual_hold_minutes,
            'direction': direction,
            'strike': entry_strike,
            'strikes_otm': entry_strikes_otm,
            'entry_price': entry_price,
            'exit_price': exit_price,
            'pnl_pct': pnl_pct,
            'underlying_entry': underlying_entry,
            'underlying_exit': underlying_exit
        })
    
    print(f"\n✓ Processing complete")
    print(f"\nTrade Execution Summary:")
    print(f"  • Valid trades executed: {len(trades)}")
    print(f"  • Rejected (no entry data): {rejected_no_entry_data}")
    print(f"  • Rejected (no exit data): {rejected_no_exit_data}")
    print(f"  • Rejected (entry delay > {max_delay_minutes} min): {rejected_entry_delay}")
    print(f"  • Rejected (exit delay > {max_delay_minutes} min): {rejected_exit_delay}")
    print(f"  • Rejected (OTM/price filter): {rejected_otm}")
    print(f"  • Rejected (no exit option): {rejected_no_exit_option}")
    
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
    print("✓ NO LOOK-AHEAD BIAS - All prices are from AT OR BEFORE signal times")
    print("="*80 + "\n")


if __name__ == "__main__":
    backtest_no_lookahead(
        spy_data_path='1_month_data/spy_1min_jan23.csv',
        output_path='1_month_data/backtest_jan23_no_stops.csv',
        max_delay_minutes=10
    )
