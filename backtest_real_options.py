#!/usr/bin/env python
"""
Options strategy backtester using REAL options chain data.
Matches SPY signals to actual option prices from collected data.
"""

import pandas as pd
import numpy as np
import os
from datetime import datetime, timedelta
import sys
sys.path.insert(0, '/Users/nate/quant/thats_my_quantv1')
from backtester.indicators import compute_indicators

print("="*80)
print("SPY Options Strategy - Real Options Data Backtest")
print("Using: ATR-14 + MACD Signal with actual SPY option prices")
print("="*80)

# TODO: This will be implemented once you have 15-minute options data collected
# For now, this is a template showing the approach

def load_spy_minute_data():
    """Load SPY 1-minute bar data"""
    df = pd.read_csv('/Users/nate/quant/thats_my_quantv1/1_month_data/spy_1min_30days.csv', 
                     index_col=0, parse_dates=True)
    df.columns = df.columns.str.lower()
    return df

def find_atm_option(options_df, underlying_price, option_type='call', max_strikes_otm=2):
    """
    Find the at-the-money option from options chain.
    Limits selection to within max_strikes_otm strikes of ATM.
    
    Args:
        options_df: DataFrame with columns [strike, close]
        underlying_price: Current stock price
        option_type: 'call' or 'put'
        max_strikes_otm: Maximum strikes out of the money (default 2)
    
    Returns:
        Dictionary with strike and price, or None if too far OTM
    """
    if options_df is None or len(options_df) == 0:
        return None
    
    # Find strike closest to underlying price
    options_df = options_df.copy()
    options_df['strike_diff'] = abs(options_df['strike'] - underlying_price)
    atm_option = options_df.loc[options_df['strike_diff'].idxmin()]
    
    # Calculate strike intervals (typically $1 or $5 for SPY)
    strikes_sorted = sorted(options_df['strike'].unique())
    if len(strikes_sorted) < 2:
        strike_interval = 1.0
    else:
        strike_interval = strikes_sorted[1] - strikes_sorted[0]
    
    # Check if option is too far OTM
    selected_strike = atm_option['strike']
    strikes_away = abs(selected_strike - underlying_price) / strike_interval
    
    if strikes_away > max_strikes_otm:
        return None  # Too far OTM, reject this trade
    
    # Also reject if option is too cheap (< $0.10, likely illiquid)
    if atm_option['close'] < 0.10:
        return None
    
    return {
        'strike': atm_option['strike'],
        'entry_price': atm_option['close'],
        'underlying_price': underlying_price,
        'strikes_otm': round(strikes_away, 1)
    }

def load_options_data(timestamp, symbol='SPY'):
    """
    Load options data for a specific timestamp.
    Finds the nearest available 15-minute snapshot.
    
    Args:
        timestamp: pd.Timestamp
        symbol: Ticker symbol (default SPY)
    
    Returns:
        DataFrame with options chain data
    """
    date_str = timestamp.strftime('%Y-%m-%d')
    
    # Round to nearest 15-minute interval
    minute = timestamp.minute
    rounded_minute = round(minute / 15) * 15
    if rounded_minute == 60:
        rounded_hour = timestamp.hour + 1
        rounded_minute = 0
    else:
        rounded_hour = timestamp.hour
    
    time_str = f"{rounded_hour:02d}{rounded_minute:02d}"
    
    # Try to load from intraday directory (15-minute snapshots)
    intraday_path = f'/Users/nate/Options_data/intraday/{time_str}/{date_str}/options_{symbol}_{date_str}.csv'
    
    if os.path.exists(intraday_path):
        return pd.read_csv(intraday_path)
    
    # Try nearby snapshots (±15 minutes)
    for offset in [15, -15, 30, -30]:
        adj_minute = minute + offset
        adj_hour = rounded_hour
        
        if adj_minute >= 60:
            adj_hour += 1
            adj_minute -= 60
        elif adj_minute < 0:
            adj_hour -= 1
            adj_minute += 60
            
        if 0 <= adj_hour <= 23 and 0 <= adj_minute < 60:
            time_str = f"{adj_hour:02d}{adj_minute:02d}"
            alt_path = f'/Users/nate/Options_data/intraday/{time_str}/{date_str}/options_{symbol}_{date_str}.csv'
            if os.path.exists(alt_path):
                return pd.read_csv(alt_path)
    
    # Fallback to 10AM snapshot if time is before 11:30 AM
    if timestamp.hour < 11 or (timestamp.hour == 11 and timestamp.minute < 30):
        path_10am = f'/Users/nate/Options_data/10AM/{date_str}/options_{symbol}_{date_str}.csv'
        if os.path.exists(path_10am):
            return pd.read_csv(path_10am)
    
    # Fallback to 12:30PM snapshot if time is after 11:30 AM
    path_1230 = f'/Users/nate/Options_data/1230PM/{date_str}/options_{symbol}_{date_str}.csv'
    if os.path.exists(path_1230):
        return pd.read_csv(path_1230)
    
    return None

def backtest_with_real_options():
    """
    Run backtest using actual options data.
    """
    print("\nLoading SPY 1-minute data...")
    df = load_spy_minute_data()
    
    print("Computing indicators...")
    df = compute_indicators(df, close_col='close')
    df = df.dropna(subset=['atr_14', 'macd_signal'])
    
    # Filter trading hours (10:00 - 15:30)
    from datetime import time as dt_time
    df['time'] = df.index.time
    df['in_trading_hours'] = (df['time'] >= dt_time(10, 0)) & (df['time'] <= dt_time(15, 30))
    df = df[df['in_trading_hours']].copy()
    
    print(f"Analyzing {len(df):,} bars during trading hours...")
    
    # Generate signals
    df['macd_signal_change'] = df['macd_signal'].diff()
    df['atr_change'] = df['atr_14'].diff()
    
    df['signal'] = 0
    df.loc[(df['macd_signal_change'] > 0) & (df['atr_change'] > 0), 'signal'] = 1   # Calls
    df.loc[(df['macd_signal_change'] < 0) & (df['atr_change'] > 0), 'signal'] = -1  # Puts
    
    # Process each signal
    trades = []
    signals_df = df[df['signal'] != 0].copy()
    
    rejected_otm = 0
    rejected_price = 0
    rejected_no_data = 0
    
    print(f"\nFound {len(signals_df)} potential signals")
    print("Matching to options data...\n")
    
    for idx, row in signals_df.iterrows():
        signal_time = idx
        option_type = 'call' if row['signal'] == 1 else 'put'
        
        # Load options data at signal time
        entry_options = load_options_data(signal_time, 'SPY')
        
        if entry_options is None:
            rejected_no_data += 1
            continue
        
        # Find ATM option (max 2 strikes OTM, min $0.10 price)
        atm_option = find_atm_option(entry_options, row['close'], option_type, max_strikes_otm=2)
        
        if atm_option is None:
            rejected_otm += 1  # Rejected due to OTM or price filter
            continue
        
        # Calculate exit time (15 minutes later)
        exit_time = signal_time + timedelta(minutes=15)
        
        # Load options data at exit time
        exit_options = load_options_data(exit_time, 'SPY')
        
        if exit_options is None:
            continue
        
        # Find same strike at exit
        exit_option = exit_options[exit_options['strike'] == atm_option['strike']]
        
        if len(exit_option) == 0:
            continue
        
        exit_price = exit_option['close'].values[0]
        
        # Skip if entry and exit prices are identical (same snapshot loaded)
        if exit_price == atm_option['entry_price']:
            continue
        
        # Calculate P&L
        option_return = (exit_price - atm_option['entry_price']) / atm_option['entry_price']
        
        trades.append({
            'entry_time': signal_time,
            'exit_time': exit_time,
            'direction': option_type.upper(),
            'strike': atm_option['strike'],
            'strikes_otm': atm_option.get('strikes_otm', 0),
            'entry_price': atm_option['entry_price'],
            'exit_price': exit_price,
            'pnl_pct': option_return * 100,
            'underlying_entry': atm_option['underlying_price'],
            'underlying_exit': df.loc[exit_time, 'close'] if exit_time in df.index else np.nan
        })
    
    if len(trades) == 0:
        print("⚠️  No options data available yet!")
        print("\nThis backtest requires 15-minute options data collection.")
        print("To enable:")
        print("  1. Load the 15-minute collection job:")
        print("     launchctl load /Users/nate/Library/LaunchAgents/com.nate.options.snapshot.15min.plist")
        print("  2. Wait 1-2 trading days to collect data")
        print("  3. Re-run this script")
        return
    
    # Analyze results
    trades_df = pd.DataFrame(trades)
    
    print(f"✅ Matched {len(trades_df)} trades with options data")
    print(f"\nSignal Processing:")
    print(f"  Total signals:          {len(signals_df)}")
    print(f"  No options data:        {rejected_no_data}")
    print(f"  Rejected (>2 OTM/<$0.10): {rejected_otm}")
    print(f"  Valid trades:           {len(trades_df)}")
    print("\n" + "="*80)
    print("Real Options Backtest Results")
    print("="*80)
    
    # Performance metrics
    avg_return = trades_df['pnl_pct'].mean()
    median_return = trades_df['pnl_pct'].median()
    win_rate = (trades_df['pnl_pct'] > 0).mean() * 100
    best_trade = trades_df['pnl_pct'].max()
    worst_trade = trades_df['pnl_pct'].min()
    
    print(f"\nOverall Strategy:")
    print(f"  Total trades:       {len(trades_df)}")
    print(f"  Average return:     {avg_return:+.2f}%")
    print(f"  Median return:      {median_return:+.2f}%")
    print(f"  Win rate:           {win_rate:.1f}%")
    print(f"  Best trade:         {best_trade:+.2f}%")
    print(f"  Worst trade:        {worst_trade:+.2f}%")
    print(f"  Avg strikes OTM:    {trades_df['strikes_otm'].mean():.2f}")
    print(f"  Avg entry price:    ${trades_df['entry_price'].mean():.2f}")
    
    # By direction
    calls = trades_df[trades_df['direction'] == 'CALL']
    puts = trades_df[trades_df['direction'] == 'PUT']
    
    if len(calls) > 0:
        print(f"\nCall Options ({len(calls)} trades):")
        print(f"  Average return:     {calls['pnl_pct'].mean():+.2f}%")
        print(f"  Win rate:           {(calls['pnl_pct'] > 0).mean()*100:.1f}%")
    
    if len(puts) > 0:
        print(f"\nPut Options ({len(puts)} trades):")
        print(f"  Average return:     {puts['pnl_pct'].mean():+.2f}%")
        print(f"  Win rate:           {(puts['pnl_pct'] > 0).mean()*100:.1f}%")
    
    # Save results
    output_file = '/Users/nate/quant/thats_my_quantv1/1_month_data/backtest_real_options.csv'
    trades_df.to_csv(output_file, index=False)
    print(f"\n✅ Results saved to {output_file}")
    print("="*80)

if __name__ == '__main__':
    backtest_with_real_options()
