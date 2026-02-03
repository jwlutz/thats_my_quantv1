#!/usr/bin/env python
"""
DEMO: Options strategy using actual options data from 10AM snapshots.
This shows what the full backtest will look like once 15-min data is collected.
"""

import pandas as pd
import numpy as np
import os
from datetime import datetime, timedelta
import sys
sys.path.insert(0, '/Users/nate/quant/thats_my_quantv1')
from backtester.indicators import compute_indicators

print("="*80)
print("DEMO: SPY Options Strategy with Real Options Data")
print("Using 10AM snapshots (limited to signals around 10:00 AM)")
print("="*80)

def load_spy_minute_data():
    """Load SPY 1-minute bar data"""
    df = pd.read_csv('/Users/nate/quant/thats_my_quantv1/1_month_data/spy_1min_30days.csv', 
                     index_col=0, parse_dates=True)
    df.columns = df.columns.str.lower()
    return df

def find_atm_option(options_df, underlying_price, option_type='call'):
    """Find the at-the-money option from options chain"""
    if options_df is None or len(options_df) == 0:
        return None
    
    # Filter by expiration (use only options expiring within 1-2 weeks)
    today = options_df['date'].iloc[0]
    options_df['dte'] = (pd.to_datetime(options_df['expiration']) - pd.to_datetime(today)).dt.days
    options_df = options_df[(options_df['dte'] >= 1) & (options_df['dte'] <= 14)]
    
    if len(options_df) == 0:
        return None
    
    # Find strike closest to underlying price
    options_df['strike_diff'] = abs(options_df['strike'] - underlying_price)
    atm_option = options_df.loc[options_df['strike_diff'].idxmin()]
    
    return {
        'strike': atm_option['strike'],
        'entry_price': atm_option['close'],
        'underlying_price': underlying_price,
        'expiration': atm_option['expiration'],
        'dte': atm_option['dte']
    }

def load_10am_options(date, symbol='SPY'):
    """Load options data from 10AM snapshot"""
    date_str = date.strftime('%Y-%m-%d')
    path = f'/Users/nate/Options_data/10AM/{date_str}/options_{symbol}_{date_str}.csv'
    
    if os.path.exists(path):
        return pd.read_csv(path)
    return None

def demo_backtest():
    """Demo backtest using 10AM snapshots"""
    print("\nLoading SPY 1-minute data...")
    df = load_spy_minute_data()
    
    print("Computing indicators...")
    df = compute_indicators(df, close_col='close')
    df = df.dropna(subset=['atr_14', 'macd_signal'])
    
    # Filter to 9:45-10:15 window (around 10AM snapshot time)
    from datetime import time as dt_time
    df['time'] = df.index.time
    df['near_10am'] = (df['time'] >= dt_time(9, 45)) & (df['time'] <= dt_time(10, 15))
    df = df[df['near_10am']].copy()
    
    print(f"Analyzing {len(df):,} bars around 10:00 AM...")
    
    # Generate signals
    df['macd_signal_change'] = df['macd_signal'].diff()
    df['atr_change'] = df['atr_14'].diff()
    
    df['signal'] = 0
    df.loc[(df['macd_signal_change'] > 0) & (df['atr_change'] > 0), 'signal'] = 1   # Calls
    df.loc[(df['macd_signal_change'] < 0) & (df['atr_change'] > 0), 'signal'] = -1  # Puts
    
    # Process each signal
    trades = []
    signals_df = df[df['signal'] != 0].copy()
    
    print(f"\nFound {len(signals_df)} signals near 10:00 AM")
    print("Matching to 10AM options data...\n")
    
    for idx, row in signals_df.iterrows():
        signal_time = idx
        signal_date = signal_time.date()
        option_type = 'call' if row['signal'] == 1 else 'put'
        
        # Load 10AM options data
        options = load_10am_options(pd.Timestamp(signal_date), 'SPY')
        
        if options is None:
            continue
        
        # Find ATM option
        atm_option = find_atm_option(options, row['close'], option_type)
        
        if atm_option is None:
            continue
        
        # For demo, calculate theoretical exit 15 minutes later
        exit_time = signal_time + timedelta(minutes=15)
        
        if exit_time not in df.index:
            continue
        
        underlying_exit = df.loc[exit_time, 'close']
        underlying_move = (underlying_exit - atm_option['underlying_price']) / atm_option['underlying_price']
        
        # Estimate option price change (simplified: delta ~0.5 for ATM, gamma effect)
        # Real options have non-linear moves - this is just for demo
        option_delta = 0.50 if option_type == 'call' else -0.50
        underlying_dollar_move = underlying_exit - atm_option['underlying_price']
        
        estimated_option_exit = atm_option['entry_price'] + (option_delta * underlying_dollar_move)
        option_return = (estimated_option_exit - atm_option['entry_price']) / atm_option['entry_price']
        
        trades.append({
            'entry_time': signal_time,
            'exit_time': exit_time,
            'direction': option_type.upper(),
            'strike': atm_option['strike'],
            'entry_price': atm_option['entry_price'],
            'estimated_exit': estimated_option_exit,
            'pnl_pct': option_return * 100,
            'underlying_entry': atm_option['underlying_price'],
            'underlying_exit': underlying_exit,
            'underlying_move_pct': underlying_move * 100,
            'expiration': atm_option['expiration'],
            'dte': atm_option['dte']
        })
    
    if len(trades) == 0:
        print("⚠️  No matches found in this time window")
        return
    
    # Analyze results
    trades_df = pd.DataFrame(trades)
    
    print(f"✅ Matched {len(trades_df)} trades with 10AM options data")
    print("\n" + "="*80)
    print("DEMO Results (Estimated Option Exit Prices)")
    print("="*80)
    
    # Performance metrics
    avg_return = trades_df['pnl_pct'].mean()
    median_return = trades_df['pnl_pct'].median()
    win_rate = (trades_df['pnl_pct'] > 0).mean() * 100
    best_trade = trades_df['pnl_pct'].max()
    worst_trade = trades_df['pnl_pct'].min()
    
    print(f"\nOverall Strategy:")
    print(f"  Total trades:           {len(trades_df)}")
    print(f"  Average option return:  {avg_return:+.2f}%")
    print(f"  Median option return:   {median_return:+.2f}%")
    print(f"  Win rate:               {win_rate:.1f}%")
    print(f"  Best trade:             {best_trade:+.2f}%")
    print(f"  Worst trade:            {worst_trade:+.2f}%")
    print(f"  Avg underlying move:    {trades_df['underlying_move_pct'].mean():+.2f}%")
    print(f"  Avg DTE:                {trades_df['dte'].mean():.1f} days")
    
    # By direction
    calls = trades_df[trades_df['direction'] == 'CALL']
    puts = trades_df[trades_df['direction'] == 'PUT']
    
    if len(calls) > 0:
        print(f"\nCall Options ({len(calls)} trades):")
        print(f"  Average return:         {calls['pnl_pct'].mean():+.2f}%")
        print(f"  Win rate:               {(calls['pnl_pct'] > 0).mean()*100:.1f}%")
    
    if len(puts) > 0:
        print(f"\nPut Options ({len(puts)} trades):")
        print(f"  Average return:         {puts['pnl_pct'].mean():+.2f}%")
        print(f"  Win rate:               {(puts['pnl_pct'] > 0).mean()*100:.1f}%")
    
    # Show sample trades
    print("\nSample Trades:")
    print(trades_df[['entry_time', 'direction', 'strike', 'entry_price', 
                     'estimated_exit', 'pnl_pct', 'underlying_move_pct']].head(10).to_string(index=False))
    
    # Save results
    output_file = '/Users/nate/quant/thats_my_quantv1/1_month_data/demo_real_options.csv'
    trades_df.to_csv(output_file, index=False)
    print(f"\n✅ Results saved to {output_file}")
    
    print("\n" + "="*80)
    print("NOTE: This is a DEMO using estimated option exit prices.")
    print("The full backtest will use actual option prices from 15-min snapshots.")
    print("="*80)

if __name__ == '__main__':
    demo_backtest()
