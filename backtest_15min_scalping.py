#!/usr/bin/env python
"""
15-Minute Options Scalping Strategy Backtest
Using Multi-Factor Signal-Weighted Position Sizing

Strategy:
- Hold for exactly 15 minutes
- Use multi-factor signal to determine position size
- Factors: Delta, Gamma, Momentum, Spread, Liquidity, IV
"""

import pandas as pd
import numpy as np
import sys
from datetime import datetime, timedelta
sys.path.append('/Users/nate/quant/thats_my_quantv1')

from backtester.positionsizer import SignalWeighted
from backtest_multi_factor_weighted import (
    calculate_delta_score,
    calculate_gamma_score,
    calculate_short_term_momentum,
    calculate_spread_score,
    calculate_liquidity_score,
    calculate_iv_expansion_score,
    calculate_multi_factor_signal
)

print("=" * 80)
print("15-MINUTE OPTIONS SCALPING BACKTEST")
print("Multi-Factor Signal-Weighted Position Sizing")
print("=" * 80)
print()

# =============================================================================
# HELPER FUNCTIONS
# =============================================================================

def calculate_option_greeks(spot_price, strike, dte, volatility=0.15, option_type='call'):
    """
    Simplified Black-Scholes approximation for Greeks
    Good enough for backtesting without full BS implementation
    """
    # ATM options have predictable Greeks
    moneyness = spot_price / strike
    
    # Delta approximation
    if option_type == 'call':
        if moneyness > 1.05:  # Deep ITM
            delta = 0.85
        elif moneyness > 1.02:  # Slightly ITM
            delta = 0.75
        elif moneyness > 0.98:  # ATM
            delta = 0.50 + (moneyness - 0.98) / 0.04 * 0.25
        elif moneyness > 0.95:  # Slightly OTM
            delta = 0.30 + (moneyness - 0.95) / 0.03 * 0.20
        else:  # Far OTM
            delta = 0.15
    else:
        delta = -delta  # Put delta is negative
    
    # Gamma is highest ATM
    gamma = 0.05 * np.exp(-((moneyness - 1.0) ** 2) / 0.01)
    
    # Theta depends on DTE (higher for shorter dates)
    theta = -0.10 * (1.0 / max(dte, 1))
    
    return delta, gamma, theta


def estimate_option_price(spot_price, strike, dte, volatility=0.15, option_type='call'):
    """
    Estimate option price using simplified intrinsic + time value
    """
    # Intrinsic value
    if option_type == 'call':
        intrinsic = max(0, spot_price - strike)
    else:
        intrinsic = max(0, strike - spot_price)
    
    # Time value (simple approximation)
    time_value = spot_price * volatility * np.sqrt(dte / 365) * 0.4
    
    return intrinsic + time_value


def find_best_strike(spot_price, target_delta=0.70):
    """
    Find strike that gives us target delta
    For calls, higher strike = lower delta
    """
    if target_delta >= 0.80:
        return spot_price * 0.98  # ITM
    elif target_delta >= 0.60:
        return spot_price * 1.00  # ATM to slightly OTM
    elif target_delta >= 0.40:
        return spot_price * 1.02  # OTM
    else:
        return spot_price * 1.05  # Far OTM


# =============================================================================
# LOAD DATA
# =============================================================================

print("Loading SPY 1-minute data...")
df = pd.read_csv('/Users/nate/quant/thats_my_quantv1/1_month_data/spy_1min_jan27.csv')
df['Datetime'] = pd.to_datetime(df['Datetime'])
df.set_index('Datetime', inplace=True)
df.columns = df.columns.str.lower()

# Filter to market hours only (9:30-16:00 ET)
df = df.between_time('09:30', '15:45')

print(f"Loaded {len(df)} bars from {df.index[0]} to {df.index[-1]}")
print()

# =============================================================================
# STRATEGY PARAMETERS
# =============================================================================

HOLD_MINUTES = 15
INITIAL_CAPITAL = 100000
DTE = 2  # Trade 2-day options (liquid)
TARGET_DELTA = 0.70
BASE_VOLATILITY = 0.15
MIN_MOMENTUM_THRESHOLD = 0.10  # Need at least 0.1% move to enter

# Position sizer
sizer = SignalWeighted(
    base_dollar_amount=10000,
    min_allocation_pct=0.25,
    max_allocation_pct=1.0
)

# =============================================================================
# BACKTEST LOGIC
# =============================================================================

print("Running backtest...")
print(f"Hold period: {HOLD_MINUTES} minutes")
print(f"Target delta: {TARGET_DELTA}")
print(f"DTE: {DTE} days")
print()

trades = []
capital = INITIAL_CAPITAL
in_trade = False
entry_time = None
entry_price = None
entry_contracts = None
entry_spy_price = None
entry_strike = None
entry_delta = None
entry_gamma = None
entry_signal = None

# Track recent IV for scoring
recent_ivs = [BASE_VOLATILITY] * 60  # Start with baseline

for i in range(60, len(df) - HOLD_MINUTES):
    current_time = df.index[i]
    current_bar = df.iloc[i]
    spy_price = current_bar['close']
    
    # Skip if already in trade
    if in_trade:
        # Check if 15 minutes have passed
        if (current_time - entry_time).total_seconds() >= HOLD_MINUTES * 60:
            # EXIT TRADE
            exit_spy_price = spy_price
            
            # Calculate option P&L using Greeks
            spy_move = exit_spy_price - entry_spy_price
            spy_pct = spy_move / entry_spy_price
            
            # Option move = delta * spy_move + 0.5 * gamma * spy_move^2
            option_move = entry_delta * spy_move + 0.5 * entry_gamma * (spy_move ** 2)
            exit_option_price = entry_price + option_move
            
            # Calculate P&L
            pnl = entry_contracts * option_move * 100  # 100 shares per contract
            capital += pnl
            
            trade_record = {
                'entry_time': entry_time,
                'exit_time': current_time,
                'entry_spy': entry_spy_price,
                'exit_spy': exit_spy_price,
                'spy_move_pct': spy_pct * 100,
                'entry_option': entry_price,
                'exit_option': exit_option_price,
                'contracts': entry_contracts,
                'pnl': pnl,
                'pnl_pct': (exit_option_price - entry_price) / entry_price * 100,
                'signal_strength': entry_signal,
                'delta': entry_delta,
                'gamma': entry_gamma,
                'capital': capital
            }
            trades.append(trade_record)
            
            in_trade = False
            
        continue
    
    # ENTRY LOGIC - Check for entry signal
    # Calculate momentum over last 6 bars (6 minutes)
    if i < 66:
        continue
    
    recent_prices = df.iloc[i-6:i+1]['close'].values
    momentum_score = calculate_short_term_momentum(recent_prices, period=5)
    
    # Skip if no momentum
    if momentum_score < 0.3:
        continue
    
    # Find strike based on target delta
    strike = find_best_strike(spy_price, TARGET_DELTA)
    
    # Calculate Greeks
    delta, gamma, theta = calculate_option_greeks(spy_price, strike, DTE)
    
    # Option pricing
    option_price = estimate_option_price(spy_price, strike, DTE, BASE_VOLATILITY)
    
    # Simulate bid-ask spread (tighter for liquid strikes)
    spread_pct = 0.015  # 1.5% typical for liquid options
    bid = option_price * (1 - spread_pct / 2)
    ask = option_price * (1 + spread_pct / 2)
    mark = (bid + ask) / 2
    
    # Simulate liquidity (assume good liquidity for ATM options during market hours)
    hour = current_time.hour
    if 10 <= hour < 15:  # Best liquidity mid-day
        volume = 8000
        open_interest = 15000
    else:  # Opening/closing hours
        volume = 3000
        open_interest = 8000
    
    # IV tracking for IV expansion score
    current_iv = BASE_VOLATILITY * (1 + np.random.normal(0, 0.1))  # Add some noise
    recent_ivs.append(current_iv)
    recent_ivs = recent_ivs[-60:]  # Keep last hour
    recent_iv_low = min(recent_ivs)
    recent_iv_high = max(recent_ivs)
    
    # Calculate multi-factor signal
    signal_strength, factors = calculate_multi_factor_signal(
        delta=delta,
        gamma=gamma,
        spot_price=spy_price,
        recent_prices=recent_prices,
        bid=bid,
        ask=ask,
        mark=mark,
        volume=volume,
        open_interest=open_interest,
        current_iv=current_iv,
        recent_iv_low=recent_iv_low,
        recent_iv_high=recent_iv_high,
        dte=DTE
    )
    
    # Minimum signal threshold to enter
    if signal_strength < 0.40:
        continue
    
    # Calculate position size
    contracts = sizer.calculate_shares(
        price=mark,
        available_cash=capital * 0.5,  # Use max 50% of capital
        portfolio_value=capital,
        signal_strength=signal_strength
    )
    
    if contracts < 1:
        continue
    
    # ENTER TRADE
    in_trade = True
    entry_time = current_time
    entry_price = mark
    entry_contracts = int(contracts)
    entry_spy_price = spy_price
    entry_strike = strike
    entry_delta = delta
    entry_gamma = gamma
    entry_signal = signal_strength

# =============================================================================
# RESULTS
# =============================================================================

print("=" * 80)
print("BACKTEST RESULTS")
print("=" * 80)
print()

if len(trades) == 0:
    print("No trades executed!")
else:
    trades_df = pd.DataFrame(trades)
    
    # Summary stats
    total_trades = len(trades_df)
    winning_trades = len(trades_df[trades_df['pnl'] > 0])
    losing_trades = len(trades_df[trades_df['pnl'] <= 0])
    win_rate = winning_trades / total_trades * 100
    
    total_pnl = trades_df['pnl'].sum()
    avg_pnl = trades_df['pnl'].mean()
    avg_win = trades_df[trades_df['pnl'] > 0]['pnl'].mean() if winning_trades > 0 else 0
    avg_loss = trades_df[trades_df['pnl'] <= 0]['pnl'].mean() if losing_trades > 0 else 0
    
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
    
    print(f"Best Trade:      ${trades_df['pnl'].max():,.0f}")
    print(f"Worst Trade:     ${trades_df['pnl'].min():,.0f}")
    print()
    
    # Signal strength analysis
    print("Signal Strength Analysis:")
    print(f"  Average Signal:  {trades_df['signal_strength'].mean():.3f}")
    print(f"  Signal Range:    {trades_df['signal_strength'].min():.3f} - {trades_df['signal_strength'].max():.3f}")
    
    # Correlation between signal strength and P&L
    if len(trades_df) > 3:
        correlation = trades_df['signal_strength'].corr(trades_df['pnl'])
        print(f"  Signal/P&L Corr: {correlation:.3f}")
    print()
    
    # Save results
    output_file = '1_month_data/backtest_15min_scalping.csv'
    trades_df.to_csv(output_file, index=False)
    print(f"Trades saved to: {output_file}")
    print()
    
    # Show sample trades
    print("=" * 80)
    print("SAMPLE TRADES")
    print("=" * 80)
    print()
    
    sample_size = min(10, len(trades_df))
    for idx, trade in trades_df.head(sample_size).iterrows():
        print(f"Trade {idx + 1}:")
        print(f"  Entry:  {trade['entry_time']} @ SPY ${trade['entry_spy']:.2f}")
        print(f"  Exit:   {trade['exit_time']} @ SPY ${trade['exit_spy']:.2f} ({trade['spy_move_pct']:+.2f}%)")
        print(f"  Signal: {trade['signal_strength']:.3f} | Delta: {trade['delta']:.2f} | Gamma: {trade['gamma']:.3f}")
        print(f"  Option: ${trade['entry_option']:.2f} → ${trade['exit_option']:.2f}")
        print(f"  P&L:    ${trade['pnl']:,.0f} ({trade['pnl_pct']:+.1f}%) | {trade['contracts']:.0f} contracts")
        print()

print("=" * 80)
print("BACKTEST COMPLETE")
print("=" * 80)
