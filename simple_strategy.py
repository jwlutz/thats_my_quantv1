#!/usr/bin/env python
"""
Trading strategy using best indicator combination: ATR-14 + MACD Signal
Strategy logic for 15-minute predictions on SPY 1-minute data.
Uses options for leverage and filters out first/last 30 minutes.
"""

import pandas as pd
import numpy as np
import matplotlib.pyplot as plt
import sys
sys.path.insert(0, '/Users/nate/quant/thats_my_quantv1')
from backtester.indicators import compute_indicators

print("="*80)
print("SPY 15-Minute Prediction Strategy")
print("Using: ATR-14 + MACD Signal")
print("Instrument: At-The-Money (ATM) Call/Put Options")
print("Trading Hours: 10:00 AM - 3:30 PM (excluding first/last 30 min)")
print("="*80)

# Load data
print("\nLoading SPY 1-minute data...")
df = pd.read_csv('/Users/nate/quant/thats_my_quantv1/1_month_data/spy_1min_30days.csv', 
                 index_col=0, parse_dates=True)
df.columns = df.columns.str.lower()
print(f"Loaded {len(df):,} bars from {df.index[0]} to {df.index[-1]}")

# Compute indicators
print("\nComputing indicators...")
df = compute_indicators(df, close_col='close')

# Drop NaN rows
df = df.dropna(subset=['atr_14', 'macd_signal'])
print(f"Valid bars after indicator computation: {len(df):,}")

# Filter out first/last 30 minutes of trading
# Market hours: 9:30 AM - 4:00 PM ET
# We'll trade: 10:00 AM - 3:30 PM ET
df['time'] = df.index.time
from datetime import time as dt_time
trading_start = dt_time(10, 0)  # 10:00 AM
trading_end = dt_time(15, 30)   # 3:30 PM

df['in_trading_hours'] = (df['time'] >= trading_start) & (df['time'] <= trading_end)
df_trading = df[df['in_trading_hours']].copy()

print(f"Bars during trading hours (10:00-15:30): {len(df_trading):,}")
print(f"Bars filtered out: {len(df) - len(df_trading):,}")

# Strategy logic: Use ATR and MACD Signal for 15-minute predictions
# Options strategy:
# - Long Call: When MACD Signal rising + ATR expanding
# - Long Put: When MACD Signal falling + ATR expanding
# - Hold for 15 minutes (15 bars)

df_trading['macd_signal_change'] = df_trading['macd_signal'].diff()
df_trading['atr_change'] = df_trading['atr_14'].diff()

# Generate signals
df_trading['signal'] = 0

# Long Call: MACD Signal rising and ATR rising (bullish momentum + volatility)
long_call_condition = (df_trading['macd_signal_change'] > 0) & (df_trading['atr_change'] > 0)
df_trading.loc[long_call_condition, 'signal'] = 1

# Long Put: MACD Signal falling and ATR rising (bearish momentum + volatility)
long_put_condition = (df_trading['macd_signal_change'] < 0) & (df_trading['atr_change'] > 0)
df_trading.loc[long_put_condition, 'signal'] = -1

# Calculate forward returns (15 bars ahead)
df_trading['forward_15min_return'] = df_trading['close'].shift(-15) / df_trading['close'] - 1

# Options leverage simulation
# Assume ATM options with ~5-10x leverage on average
# Call option: gains when stock goes up
# Put option: gains when stock goes down
# Simple model: option_return = stock_return * delta * leverage
# Delta for ATM options ≈ 0.5, but with gamma effect, effective leverage ≈ 7x for 15min moves

OPTIONS_LEVERAGE = 7.0

df_trading['option_return'] = 0.0

# Call options (long signal): profit from upward moves
call_signals = df_trading['signal'] == 1
df_trading.loc[call_signals, 'option_return'] = df_trading.loc[call_signals, 'forward_15min_return'] * OPTIONS_LEVERAGE

# Put options (short signal): profit from downward moves (invert the return)
put_signals = df_trading['signal'] == -1
df_trading.loc[put_signals, 'option_return'] = -df_trading.loc[put_signals, 'forward_15min_return'] * OPTIONS_LEVERAGE

df_trading['option_return_pct'] = df_trading['option_return'] * 100

# Strategy performance
valid_signals = df_trading[df_trading['signal'] != 0].copy()
valid_signals = valid_signals.dropna(subset=['option_return'])

print("\n" + "="*80)
print("Strategy Performance (Options with 7x Leverage)")
print("="*80)

if len(valid_signals) > 0:
    long_signals = valid_signals[valid_signals['signal'] == 1]
    short_signals = valid_signals[valid_signals['signal'] == -1]
    
    # Long Call performance
    if len(long_signals) > 0:
        call_returns = long_signals['option_return']
        print(f"\n📈 LONG CALL SIGNALS ({len(long_signals)} trades):")
        print(f"   Average return:     {call_returns.mean()*100:+.2f}%")
        print(f"   Median return:      {call_returns.median()*100:+.2f}%")
        print(f"   Win rate:           {(call_returns > 0).mean()*100:.1f}%")
        print(f"   Best trade:         {call_returns.max()*100:+.2f}%")
        print(f"   Worst trade:        {call_returns.min()*100:+.2f}%")
        print(f"   Std dev:            {call_returns.std()*100:.2f}%")
    
    # Long Put performance
    if len(short_signals) > 0:
        put_returns = short_signals['option_return']
        print(f"\n📉 LONG PUT SIGNALS ({len(short_signals)} trades):")
        print(f"   Average return:     {put_returns.mean()*100:+.2f}%")
        print(f"   Median return:      {put_returns.median()*100:+.2f}%")
        print(f"   Win rate:           {(put_returns > 0).mean()*100:.1f}%")
        print(f"   Best trade:         {put_returns.max()*100:+.2f}%")
        print(f"   Worst trade:        {put_returns.min()*100:+.2f}%")
        print(f"   Std dev:            {put_returns.std()*100:.2f}%")
    
    # Combined performance
    all_returns = valid_signals['option_return']
    
    print(f"\n🎯 OVERALL STRATEGY ({len(valid_signals)} total option trades):")
    print(f"   Average return:     {all_returns.mean()*100:+.2f}%")
    print(f"   Median return:      {all_returns.median()*100:+.2f}%")
    print(f"   Win rate:           {(all_returns > 0).mean()*100:.1f}%")
    print(f"   Sharpe ratio:       {all_returns.mean() / all_returns.std():.3f}" if all_returns.std() > 0 else "   Sharpe ratio:       N/A")
    
    winning_trades = all_returns[all_returns > 0]
    losing_trades = all_returns[all_returns < 0]
    if len(losing_trades) > 0:
        profit_factor = winning_trades.sum() / abs(losing_trades.sum())
        print(f"   Profit factor:      {profit_factor:.3f}")
    
    # Cumulative returns
    cumulative_returns = (1 + all_returns).cumprod()
    total_return = (cumulative_returns.iloc[-1] - 1) * 100
    print(f"   Total return:       {total_return:+.2f}%")
    
    # Max drawdown
    cumulative_max = cumulative_returns.cummax()
    drawdown = (cumulative_returns - cumulative_max) / cumulative_max
    max_drawdown = drawdown.min() * 100
    print(f"   Max drawdown:       {max_drawdown:.2f}%")
    
    # Save trade log
    trade_log = valid_signals[['close', 'atr_14', 'macd_signal', 'signal', 'forward_15min_return', 'option_return_pct']].copy()
    trade_log['direction'] = trade_log['signal'].map({1: 'LONG_CALL', -1: 'LONG_PUT'})
    trade_log['stock_move_pct'] = trade_log['forward_15min_return'] * 100
    trade_log = trade_log.rename(columns={
        'option_return_pct': 'option_pnl_pct',
        'close': 'entry_price'
    })
    trade_log = trade_log[['entry_price', 'direction', 'atr_14', 'macd_signal', 'stock_move_pct', 'option_pnl_pct']]
    
    output_file = '/Users/nate/quant/thats_my_quantv1/1_month_data/strategy_trades_options.csv'
    trade_log.to_csv(output_file)
    print(f"\n✅ Trade log saved to {output_file}")
    
    # Create visualization
    fig, axes = plt.subplots(3, 1, figsize=(15, 12))
    fig.suptitle('ATR-14 + MACD Signal Options Strategy (7x Leverage)', fontsize=16, fontweight='bold')
    
    # 1. Price and signals
    ax1 = axes[0]
    ax1.plot(df_trading.index, df_trading['close'], label='SPY Close', color='black', linewidth=1, alpha=0.7)
    
    long_entries = df_trading[df_trading['signal'] == 1]
    short_entries = df_trading[df_trading['signal'] == -1]
    
    ax1.scatter(long_entries.index, long_entries['close'], 
               color='green', marker='^', s=100, label='Long Call', zorder=5, alpha=0.7)
    ax1.scatter(short_entries.index, short_entries['close'], 
               color='red', marker='v', s=100, label='Long Put', zorder=5, alpha=0.7)
    
    ax1.set_ylabel('Price ($)', fontweight='bold')
    ax1.set_title('SPY Price with Option Entry Signals (10:00-15:30 only)', fontweight='bold')
    ax1.legend(loc='upper left')
    ax1.grid(True, alpha=0.3)
    
    # 2. Indicators
    ax2 = axes[1]
    ax2_twin = ax2.twinx()
    
    ax2.plot(df_trading.index, df_trading['macd_signal'], label='MACD Signal', color='blue', linewidth=1.5)
    ax2.axhline(y=0, color='gray', linestyle='--', alpha=0.5)
    ax2.set_ylabel('MACD Signal', color='blue', fontweight='bold')
    ax2.tick_params(axis='y', labelcolor='blue')
    
    ax2_twin.plot(df_trading.index, df_trading['atr_14'], label='ATR-14', color='orange', linewidth=1.5)
    ax2_twin.set_ylabel('ATR-14', color='orange', fontweight='bold')
    ax2_twin.tick_params(axis='y', labelcolor='orange')
    
    ax2.set_title('Indicators Over Time', fontweight='bold')
    ax2.grid(True, alpha=0.3)
    
    # 3. Cumulative returns
    ax3 = axes[2]
    cumulative_returns_indexed = cumulative_returns.reset_index(drop=True)
    ax3.plot(cumulative_returns_indexed.index, (cumulative_returns_indexed - 1) * 100, 
            label='Options Strategy Cumulative Return', color='green', linewidth=2)
    ax3.axhline(y=0, color='black', linestyle='--', alpha=0.5)
    ax3.fill_between(cumulative_returns_indexed.index, 0, (cumulative_returns_indexed - 1) * 100, 
                     alpha=0.3, color='green' if total_return > 0 else 'red')
    ax3.set_xlabel('Trade Number', fontweight='bold')
    ax3.set_ylabel('Cumulative Return (%)', fontweight='bold')
    ax3.set_title(f'Options Strategy Cumulative Returns (Total: {total_return:+.2f}%, Max DD: {max_drawdown:.2f}%)', 
                 fontweight='bold')
    ax3.legend(loc='upper left')
    ax3.grid(True, alpha=0.3)
    
    plt.tight_layout()
    chart_file = '/Users/nate/quant/thats_my_quantv1/1_month_data/strategy_performance_options.png'
    plt.savefig(chart_file, dpi=150, bbox_inches='tight')
    print(f"✅ Performance chart saved to {chart_file}")
    
    print("\n" + "="*80)
    print("Strategy analysis complete!")
    print("="*80)
    
else:
    print("\n⚠️ No valid signals generated with current parameters.")
    print("Try adjusting the signal logic or thresholds.")
