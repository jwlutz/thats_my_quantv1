"""
Multi-Factor Options Strategy with Signal-Weighted Position Sizing
OPTIMIZED FOR 15-MINUTE INTRADAY SCALPING

Combines multiple signals to determine position size:
1. Delta - High delta (0.6-0.8) for directional sensitivity
2. Gamma - High gamma for fast profit acceleration
3. RSI (Short-term) - Momentum-based entries (< 5 min lookback)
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
        return (delta - 0.50) / 0.10
    elif 0.80 < delta <= 0.90:
        # Still good but decreasing
        return 1.0 - (delta - 0.80) / 0.10
    elif delta < 0.50:
        # Too far OTM
        return max(0.0, delta / 0.50)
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
        float: Score [0, 1]
        - 1.0 = Strong momentum in your direction
        - 0.0 = No momentum or wrong direction
    """
    if len(prices) < period + 1:
        return 0.5
    
    # Rate of change over period
    roc = (prices[-1] - prices[-period-1]) / prices[-period-1] * 100
    
    # For call scalping, want positive momentum
    # Adjust thresholds based on your timeframe (1-min, 5-min bars)
    if roc >= 0.3:  # Strong up move (>0.3%)
        return 1.0
    elif roc >= 0.1:  # Moderate up move
        return 0.5 + (roc - 0.1) / (0.3 - 0.1) * 0.5
    elif roc >= 0:  # Slight up move
        return 0.5 * (roc / 0.1)
    else:  # Down move - no signal
        return 0.0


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
    
    # 3. Momentum Score (short-term rate of change)
    factors['momentum'] = calculate_short_term_momentum(recent_prices)
    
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
    
    return signal_strength, factors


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
    
    # Custom weights (adjust based on your preference)
    factor_weights = {
        'iv_percentile': 0.35,   # Emphasize IV more
        'rsi': 0.30,
        'theta': 0.20,
        'dte': 0.15
    }
    
    print("Factor Weights:")
    for factor, weight in factor_weights.items():
        print(f"  {factor}: {weight*100:.0f}%")
    print()
    print("-" * 70)
    
    results = []
    
    for scenario in scenarios:
        print(f"\n{scenario['date']} - {scenario['description']}")
        print("=" * 70)
        
        # Calculate signal strength
        signal_strength, factors = calculate_multi_factor_signal(
            spy_price=scenario['spy_price'],
            spy_prices=scenario['spy_prices'],
            current_iv=scenario['current_iv'],
            iv_history=scenario['iv_history'],
            theta=scenario['theta'],
            premium=scenario['premium'],
            dte=scenario['dte'],
            weights=factor_weights
        )
        
        # Calculate position size
        shares = sizer.calculate_shares(
            price=scenario['premium'],
            available_cash=50000,
            portfolio_value=initial_capital,
            signal_strength=signal_strength
        )
        
        position_value = shares * scenario['premium']
        
        # Display results
        print(f"\nMarket Conditions:")
        print(f"  SPY Price: ${scenario['spy_price']:.2f}")
        print(f"  Option Premium: ${scenario['premium']:.2f}")
        print(f"  Implied Volatility: {scenario['current_iv']*100:.1f}%")
        print(f"  IV Percentile: {calculate_iv_percentile(scenario['current_iv'], scenario['iv_history'])*100:.0f}%")
        print(f"  RSI: {calculate_rsi(scenario['spy_prices']):.1f}")
        print(f"  Theta: ${scenario['theta']:.2f}/day ({abs(scenario['theta'])/scenario['premium']*100:.1f}% daily decay)")
        print(f"  Days to Expiration: {scenario['dte']}")
        
        print(f"\nFactor Scores:")
        for factor_name, score in factors.items():
            indicator = "✅" if score > 0.6 else "⚠️" if score > 0.3 else "❌"
            print(f"  {indicator} {factor_name}: {score:.2f}")
        
        print(f"\nPosition Sizing:")
        print(f"  Combined Signal Strength: {signal_strength:.2f}")
        print(f"  Contracts: {shares:.0f}")
        print(f"  Position Value: ${position_value:,.0f}")
        print(f"  % of Base: {position_value / sizer.base_dollar_amount * 100:.0f}%")
        
        results.append({
            'date': scenario['date'],
            'description': scenario['description'],
            'signal_strength': signal_strength,
            'position_value': position_value,
            **factors
        })
    
    # Summary
    print("\n" + "=" * 70)
    print("SUMMARY")
    print("=" * 70)
    
    df = pd.DataFrame(results)
    
    print(f"\nTotal Scenarios: {len(scenarios)}")
    print(f"Average Signal Strength: {df['signal_strength'].mean():.2f}")
    print(f"Average Position Size: ${df['position_value'].mean():,.0f}")
    print(f"\nSignal Strength Distribution:")
    print(f"  Strong (>0.6): {(df['signal_strength'] > 0.6).sum()} scenarios")
    print(f"  Medium (0.3-0.6): {((df['signal_strength'] >= 0.3) & (df['signal_strength'] <= 0.6)).sum()} scenarios")
    print(f"  Weak (<0.3): {(df['signal_strength'] < 0.3).sum()} scenarios")
    
    print(f"\nPosition Size Range:")
    print(f"  Largest: ${df['position_value'].max():,.0f}")
    print(f"  Smallest: ${df['position_value'].min():,.0f}")
    print(f"  Difference: ${df['position_value'].max() - df['position_value'].min():,.0f}")
    
    print("\n" + "=" * 70)
    print("KEY INSIGHTS")
    print("=" * 70)
    print("""
1. Multi-factor confluence produces more reliable signals than single factors
2. Signal weighting automatically scales risk based on setup quality
3. Strong setups (>0.6) get full allocation, weak setups (<0.3) get minimal
4. This approach improves risk-adjusted returns by:
   - Going bigger on high-probability setups
   - Staying small on marginal setups
   - Avoiding bad setups entirely (can add threshold filter)
    
5. For your Greeks strategy, you could:
   - Require signal_strength > 0.4 to enter at all
   - Scale position from 20% to 100% based on signal
   - Track which factors contribute most to winning trades
   - Adjust factor weights based on backtest results
""")
    
    return df


if __name__ == '__main__':
    results = simulate_multi_factor_backtest()
    
    print("\n" + "=" * 70)
    print("Next Steps: Integrate into your actual backtest")
    print("=" * 70)
    print("""
To use this in your real backtest:

1. Add signal strength calculation to your entry rule
2. Pass signal_strength to portfolio.open_position()
3. Portfolio passes it to position_sizer.calculate_shares()
4. Track signal_strength in RoundTrip for post-analysis
5. Analyze: Do stronger signals = better trades?
""")
