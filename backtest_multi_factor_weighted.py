"""
Multi-Factor Options Strategy with Signal-Weighted Position Sizing
OPTIMIZED FOR 15-MINUTE INTRADAY SCALPING

Combines multiple signals to determine position size:
1. Delta - High delta (0.6-0.8) for directional sensitivity
2. Gamma - High gamma for fast profit acceleration  
3. Momentum - Short-term price momentum (5-bar ROC)
4. Bid-Ask Spread - Tight spreads for scalping (< 2% of premium)
5. Liquidity (Volume/OI) - Can exit quickly without slippage
6. IV Expansion Potential - Want volatility to spike while in trade

Signal confluence → Larger positions
Theta decay is IRRELEVANT for 15-minute holds
"""

import pandas as pd
import numpy as np
from datetime import datetime, timedelta
from backtester.positionsizer import SignalWeighted

# =============================================================================
# SIGNAL CALCULATORS FOR 15-MINUTE SCALPING
# =============================================================================

def calculate_delta_score(delta):
    """
    Score delta for directional scalping
    
    For calls (assuming directional up):
    - Optimal: 0.60-0.80 (sweet spot for leverage + movement)
    - Too low: < 0.50 (too far OTM, won't move enough)
    - Too high: > 0.85 (acts like stock, expensive)
    
    Returns:
        float: Score [0, 1]
    """
    delta = abs(delta)  # Handle both calls and puts
    
    if 0.60 <= delta <= 0.80:
        return 1.0
    elif 0.50 <= delta < 0.60:
        # Linearly scale from 0.5 to 1.0
        return (delta - 0.50) / 0.10 * 0.5 + 0.5
    elif 0.80 < delta <= 0.90:
        # Still good but decreasing
        return 1.0 - (delta - 0.80) / 0.10 * 0.5
    elif delta < 0.50:
        # Too far OTM
        return max(0.0, delta / 0.50 * 0.5)
    else:
        # Too deep ITM (> 0.90)
        return 0.0


def calculate_gamma_score(gamma, spot_price):
    """
    Score gamma for profit acceleration
    
    High gamma = faster delta changes = faster profits on moves
    Normalize by spot price for comparison across strikes
    
    Returns:
        float: Score [0, 1]
    """
    normalized_gamma = gamma * spot_price
    
    # Typical ranges for SPY options (adjust based on observation)
    # High gamma: > 0.03, Low gamma: < 0.01
    if normalized_gamma >= 0.03:
        return 1.0
    elif normalized_gamma <= 0.01:
        return 0.0
    else:
        return (normalized_gamma - 0.01) / (0.03 - 0.01)


def calculate_short_term_momentum(prices, period=5):
    """
    Calculate short-term momentum for 15-min scalping
    
    Instead of traditional RSI, look at rate of change over last 5 bars
    
    Returns:
        tuple: (score, direction)
        - score [0, 1]: Strength of momentum (1.0 = strong, 0.0 = weak)
        - direction: 'call' for upward momentum, 'put' for downward momentum
    """
    if len(prices) < period + 1:
        return 0.5, 'call'
    
    # Rate of change over period
    roc = (prices[-1] - prices[-period-1]) / prices[-period-1] * 100
    roc_abs = abs(roc)
    
    # Determine direction
    direction = 'call' if roc >= 0 else 'put'
    
    # Score based on strength (regardless of direction)
    if roc_abs >= 0.3:  # Strong move (>0.3%)
        return 1.0, direction
    elif roc_abs >= 0.1:  # Moderate move
        score = 0.5 + (roc_abs - 0.1) / (0.3 - 0.1) * 0.5
        return score, direction
    elif roc_abs >= 0:  # Slight move
        score = 0.5 * (roc_abs / 0.1)
        return score, direction
    else:
        return 0.0, direction


def calculate_spread_score(bid, ask, mark):
    """
    Score bid-ask spread quality
    
    For scalping, need TIGHT spreads to minimize slippage
    
    Returns:
        float: Score [0, 1]
        - 1.0 = Spread < 1% (excellent for scalping)
        - 0.5 = Spread 1-2% (acceptable)
        - 0.0 = Spread > 3% (too wide for scalping)
    """
    spread = ask - bid
    spread_pct = spread / mark if mark > 0 else 1.0
    
    if spread_pct <= 0.01:  # < 1%
        return 1.0
    elif spread_pct <= 0.02:  # 1-2%
        return 1.0 - (spread_pct - 0.01) / 0.01 * 0.5
    elif spread_pct <= 0.03:  # 2-3%
        return 0.5 - (spread_pct - 0.02) / 0.01 * 0.5
    else:  # > 3%
        return 0.0


def calculate_liquidity_score(volume, open_interest, min_volume=1000, min_oi=500):
    """
    Score liquidity for quick exits
    
    Need high volume AND open interest to exit 15-min scalp without slippage
    
    Returns:
        float: Score [0, 1]
    """
    # Volume score
    if volume >= min_volume * 5:
        vol_score = 1.0
    elif volume >= min_volume:
        vol_score = (volume - min_volume) / (min_volume * 4)
    else:
        vol_score = 0.0
    
    # Open interest score
    if open_interest >= min_oi * 5:
        oi_score = 1.0
    elif open_interest >= min_oi:
        oi_score = (open_interest - min_oi) / (min_oi * 4)
    else:
        oi_score = 0.0
    
    # Return minimum (both must be good)
    return min(vol_score, oi_score)


def calculate_iv_expansion_score(current_iv, recent_iv_low, recent_iv_high):
    """
    Score potential for IV expansion during trade
    
    For scalping, you want to buy when IV is low and hope it spikes
    while you're in the trade (15 minutes)
    
    Returns:
        float: Score [0, 1]
        - 1.0 = IV at bottom of recent range (most expansion potential)
        - 0.0 = IV at top of recent range (no expansion potential)
    """
    if recent_iv_high == recent_iv_low:
        return 0.5
    
    # Where is current IV in recent range?
    iv_position = (current_iv - recent_iv_low) / (recent_iv_high - recent_iv_low)
    
    # Invert: low IV = high score
    return 1.0 - iv_position


def calculate_dte_liquidity_check(dte):
    """
    For scalping, DTE only matters for liquidity
    
    0-7 DTE = Most liquid (ATM options)
    > 30 DTE = Less liquid, wider spreads
    
    Returns:
        float: Score [0, 1]
    """
    if dte <= 7:
        return 1.0  # 0DTE to 1 week = most liquid
    elif dte <= 14:
        return 0.8  # 1-2 weeks = still good
    elif dte <= 30:
        return 0.5  # 2-4 weeks = moderate
    else:
        return 0.3  # > 1 month = less liquid


# =============================================================================
# MULTI-FACTOR SIGNAL STRENGTH CALCULATOR FOR 15-MIN SCALPING
# =============================================================================

def calculate_multi_factor_signal(delta, gamma, spot_price, recent_prices,
                                   bid, ask, mark, volume, open_interest,
                                   current_iv, recent_iv_low, recent_iv_high,
                                   dte, weights=None):
    """
    Combine multiple factors into single signal strength [0, 1]
    OPTIMIZED FOR 15-MINUTE INTRADAY SCALPING
    
    Args:
        delta: Option delta
        gamma: Option gamma
        spot_price: Current SPY price
        recent_prices: Last 10-20 bars for momentum (1-min or 5-min bars)
        bid: Option bid price
        ask: Option ask price
        mark: Option mark/mid price
        volume: Today's option volume
        open_interest: Option open interest
        current_iv: Current implied volatility
        recent_iv_low: Recent low IV (last hour or day)
        recent_iv_high: Recent high IV (last hour or day)
        dte: Days to expiration
        weights: Dict of factor weights
    
    Returns:
        float: Combined signal strength [0, 1]
        dict: Individual factor scores for analysis
    """
    if weights is None:
        # Weights optimized for 15-minute scalping
        weights = {
            'delta': 0.25,          # 25% - Need directional sensitivity
            'gamma': 0.20,          # 20% - Want fast profit acceleration
            'momentum': 0.25,       # 25% - Short-term momentum critical
            'spread': 0.15,         # 15% - Must have tight spreads
            'liquidity': 0.10,      # 10% - Need to exit quickly
            'iv_expansion': 0.05    # 5% - Nice to have IV spike
        }
    
    # Calculate individual factor scores
    factors = {}
    
    # 1. Delta Score (0.60-0.80 optimal)
    factors['delta'] = calculate_delta_score(delta)
    
    # 2. Gamma Score (higher = faster profits)
    factors['gamma'] = calculate_gamma_score(gamma, spot_price)
    
    # 3. Momentum Score (short-term rate of change) - returns (score, direction)
    momentum_score, direction = calculate_short_term_momentum(recent_prices)
    factors['momentum'] = momentum_score
    
    # 4. Spread Score (must be tight for scalping)
    factors['spread'] = calculate_spread_score(bid, ask, mark)
    
    # 5. Liquidity Score (volume + OI)
    factors['liquidity'] = calculate_liquidity_score(volume, open_interest)
    
    # 6. IV Expansion Potential
    factors['iv_expansion'] = calculate_iv_expansion_score(current_iv, recent_iv_low, recent_iv_high)
    
    # DTE check (not weighted, just a filter)
    dte_check = calculate_dte_liquidity_check(dte)
    
    # Weighted combination
    signal_strength = sum(factors[k] * weights[k] for k in weights.keys())
    
    # Apply DTE liquidity filter (reduces signal if illiquid DTE)
    signal_strength *= dte_check
    
    # CRITICAL FILTERS for scalping:
    # 1. Spread MUST be acceptable (< 3%)
    if factors['spread'] < 0.1:
        signal_strength *= 0.3  # Severely penalize wide spreads
    
    # 2. Liquidity MUST be acceptable
    if factors['liquidity'] < 0.3:
        signal_strength *= 0.5  # Penalize illiquid options
    
    # 3. Need confluence: at least 3 factors > 0.5
    num_strong_factors = sum(1 for v in factors.values() if v > 0.5)
    if num_strong_factors < 3:
        signal_strength *= 0.7  # Reduce if not enough confluence
    
    return signal_strength, factors, direction


# =============================================================================
# EXAMPLE BACKTEST SIMULATION
# =============================================================================

def simulate_multi_factor_backtest():
    """
    Simulate a multi-factor options backtest for 15-MINUTE SCALPING
    """
    
    print("=" * 80)
    print("MULTI-FACTOR OPTIONS SCALPING - 15 MINUTE HOLDS")
    print("=" * 80)
    print()
    
    # Portfolio setup
    initial_capital = 100000
    
    # Position sizer with signal weighting
    sizer = SignalWeighted(
        base_dollar_amount=10000,    # $10k per trade at full signal
        min_allocation_pct=0.25,     # Minimum 25% ($2.5k)
        max_allocation_pct=1.0       # Maximum 100% ($10k)
    )
    
    # Simulated 15-minute scalping scenarios
    scenarios = [
        {
            'name': 'IDEAL SCALP SETUP',
            'delta': 0.70,
            'gamma': 0.05,
            'spot_price': 592.0,
            'recent_prices': [591.5, 591.6, 591.7, 591.8, 591.9, 592.0],  # Up momentum
            'bid': 4.80,
            'ask': 4.85,
            'mark': 4.825,
            'volume': 5000,
            'open_interest': 10000,
            'current_iv': 0.15,
            'recent_iv_low': 0.13,
            'recent_iv_high': 0.20,
            'dte': 2
        },
        {
            'name': 'POOR LIQUIDITY',
            'delta': 0.75,
            'gamma': 0.04,
            'spot_price': 592.0,
            'recent_prices': [591.8, 591.85, 591.9, 591.95, 592.0, 592.05],  # Good momentum
            'bid': 3.50,
            'ask': 3.90,  # WIDE SPREAD (11%)
            'mark': 3.70,
            'volume': 200,  # LOW VOLUME
            'open_interest': 300,  # LOW OI
            'current_iv': 0.14,
            'recent_iv_low': 0.12,
            'recent_iv_high': 0.18,
            'dte': 3
        },
        {
            'name': 'WRONG DELTA',
            'delta': 0.30,  # TOO FAR OTM
            'gamma': 0.08,  # High gamma but wrong delta
            'spot_price': 592.0,
            'recent_prices': [591.7, 591.75, 591.8, 591.85, 591.9, 592.0],
            'bid': 0.45,
            'ask': 0.48,
            'mark': 0.465,
            'volume': 8000,
            'open_interest': 15000,
            'current_iv': 0.14,
            'recent_iv_low': 0.13,
            'recent_iv_high': 0.19,
            'dte': 1
        },
        {
            'name': 'NO MOMENTUM',
            'delta': 0.65,
            'gamma': 0.045,
            'spot_price': 592.0,
            'recent_prices': [592.1, 592.0, 591.9, 592.0, 592.1, 592.0],  # FLAT
            'bid': 5.20,
            'ask': 5.25,
            'mark': 5.225,
            'volume': 3000,
            'open_interest': 8000,
            'current_iv': 0.16,
            'recent_iv_low': 0.14,
            'recent_iv_high': 0.20,
            'dte': 3
        },
        {
            'name': 'STRONG CONFLUENCE',
            'delta': 0.68,  # Perfect delta
            'gamma': 0.055,  # Strong gamma
            'spot_price': 592.0,
            'recent_prices': [590.8, 591.0, 591.3, 591.5, 591.8, 592.0],  # Strong up
            'bid': 6.10,
            'ask': 6.13,  # TIGHT SPREAD (0.5%)
            'mark': 6.115,
            'volume': 12000,  # HIGH VOLUME
            'open_interest': 20000,  # HIGH OI
            'current_iv': 0.135,  # Low IV
            'recent_iv_low': 0.13,
            'recent_iv_high': 0.22,
            'dte': 1  # 0DTE liquidity
        }
    ]
    
    print("Optimized for 15-minute intraday scalping")
    print("Base position: $10k | Range: $2.5k-$10k based on signal strength")
    print()
    print("-" * 80)
    
    results = []
    
    for scenario in scenarios:
        print(f"\n{scenario['name']}")
        print("=" * 80)
        
        # Calculate signal strength
        signal_strength, factors = calculate_multi_factor_signal(
            delta=scenario['delta'],
            gamma=scenario['gamma'],
            spot_price=scenario['spot_price'],
            recent_prices=scenario['recent_prices'],
            bid=scenario['bid'],
            ask=scenario['ask'],
            mark=scenario['mark'],
            volume=scenario['volume'],
            open_interest=scenario['open_interest'],
            current_iv=scenario['current_iv'],
            recent_iv_low=scenario['recent_iv_low'],
            recent_iv_high=scenario['recent_iv_high'],
            dte=scenario['dte']
        )
        
        # Calculate position size
        shares = sizer.calculate_shares(
            price=scenario['mark'],
            available_cash=50000,
            portfolio_value=initial_capital,
            signal_strength=signal_strength
        )
        
        position_value = shares * scenario['mark']
        
        # Display results
        spread_pct = (scenario['ask'] - scenario['bid']) / scenario['mark'] * 100
        
        print(f"\nOption Greeks & Characteristics:")
        print(f"  Delta: {scenario['delta']:.2f}")
        print(f"  Gamma: {scenario['gamma']:.3f}")
        print(f"  DTE: {scenario['dte']} days")
        print(f"  Mark: ${scenario['mark']:.2f}")
        print(f"  Bid-Ask Spread: {spread_pct:.1f}% (${scenario['ask'] - scenario['bid']:.2f})")
        
        print(f"\nLiquidity Metrics:")
        print(f"  Volume: {scenario['volume']:,}")
        print(f"  Open Interest: {scenario['open_interest']:,}")
        
        print(f"\nMarket Momentum:")
        momentum_pct = (scenario['recent_prices'][-1] - scenario['recent_prices'][0]) / scenario['recent_prices'][0] * 100
        print(f"  Recent Price Action: {momentum_pct:+.2f}%")
        print(f"  Current IV: {scenario['current_iv']*100:.1f}%")
        print(f"  IV Range (recent): {scenario['recent_iv_low']*100:.1f}% - {scenario['recent_iv_high']*100:.1f}%")
        
        print(f"\nFactor Scores:")
        for factor_name, score in factors.items():
            if score >= 0.7:
                indicator = "✅✅"
            elif score >= 0.5:
                indicator = "✅"
            elif score >= 0.3:
                indicator = "⚠️"
            else:
                indicator = "❌"
            print(f"  {indicator} {factor_name:15s}: {score:.2f}")
        
        print(f"\nPosition Sizing:")
        print(f"  Combined Signal: {signal_strength:.3f}")
        print(f"  Contracts: {shares:.0f}")
        print(f"  Position Value: ${position_value:,.0f}")
        print(f"  % of Base ($10k): {position_value / sizer.base_dollar_amount * 100:.0f}%")
        
        # 15-minute P&L scenarios
        print(f"\nExpected 15-Min Outcomes:")
        spy_move_1pct = scenario['spot_price'] * 0.01
        option_move_1pct = spy_move_1pct * scenario['delta'] + (spy_move_1pct ** 2) * scenario['gamma'] * 0.5
        pnl_1pct = shares * option_move_1pct * 100
        print(f"  If SPY +1% in 15 min: ${pnl_1pct:,.0f} profit")
        pnl_05pct = shares * (spy_move_1pct * 0.5 * scenario['delta']) * 100
        print(f"  If SPY +0.5% in 15 min: ${pnl_05pct:,.0f} profit")
        
        results.append({
            'name': scenario['name'],
            'signal_strength': signal_strength,
            'position_value': position_value,
            **factors
        })
    
    # Summary
    print("\n" + "=" * 80)
    print("SUMMARY - 15-MINUTE SCALPING STRATEGY")
    print("=" * 80)
    
    df = pd.DataFrame(results)
    
    print(f"\nTotal Scenarios: {len(scenarios)}")
    print(f"Average Signal Strength: {df['signal_strength'].mean():.3f}")
    print(f"Average Position Size: ${df['position_value'].mean():,.0f}")
    print(f"\nSignal Strength Distribution:")
    print(f"  Strong (>0.6): {(df['signal_strength'] > 0.6).sum()} scenarios")
    print(f"  Medium (0.3-0.6): {((df['signal_strength'] >= 0.3) & (df['signal_strength'] <= 0.6)).sum()} scenarios")
    print(f"  Weak (<0.3): {(df['signal_strength'] < 0.3).sum()} scenarios")
    
    print(f"\nPosition Size Range:")
    print(f"  Largest: ${df['position_value'].max():,.0f}")
    print(f"  Smallest: ${df['position_value'].min():,.0f}")
    print(f"  Range: ${df['position_value'].max() - df['position_value'].min():,.0f}")
    
    print("\n" + "=" * 80)
    print("KEY INSIGHTS FOR 15-MINUTE SCALPING")
    print("=" * 80)
    print("""
1. DELTA (0.60-0.80) is critical - need directional sensitivity without overpaying
2. SPREAD must be tight (<2%) - wide spreads kill scalping profits
3. LIQUIDITY is non-negotiable - need volume/OI to exit fast
4. MOMENTUM matters more than mean reversion for 15-min holds
5. GAMMA accelerates profits when you're right quickly
6. THETA DECAY is negligible over 15 minutes - NOT a factor

POSITION SIZING:
- Strong confluence (4+ factors >0.5) → Full allocation
- Medium setups (2-3 factors good) → Partial allocation  
- Poor liquidity or spreads → Severely reduced position
- No momentum → Skip the trade

For your actual backtest integration:
- Calculate these factors at entry time from live options data
- Pass signal_strength to SignalWeighted position sizer
- Track correlation between signal_strength and 15-min P&L
- Adjust factor weights based on what predicts success
    """)
    
    return df


if __name__ == '__main__':
    results = simulate_multi_factor_backtest()
    
    print("\n" + "=" * 80)
    print("Next Steps: Integrate into your actual backtest")
    print("=" * 80)
    print("""
To use this in your real 15-minute scalping backtest:

1. At entry time, calculate signal_strength from your options data:
   - Delta/Gamma from options chain
   - Recent prices from last 5-10 bars
   - Bid/ask/mark from current quotes
   - Volume/OI from options data
   - IV from options chain (track recent low/high)
   - DTE from expiration date

2. Pass signal_strength to portfolio.open_position()
3. Portfolio passes it to position_sizer.calculate_shares()
4. Track signal_strength in RoundTrip for post-analysis
5. Analyze: Do stronger signals = better 15-min trades?
6. Adjust factor weights based on correlation with P&L
""")
