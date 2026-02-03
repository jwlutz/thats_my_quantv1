"""
Example: Signal-Weighted Position Sizing

Shows how to allocate position sizes based on signal strength.
Stronger signals → Larger positions
Weaker signals → Smaller positions
"""

from backtester.positionsizer import SignalWeighted, FixedDollarAmount

# =============================================================================
# SCENARIO: RSI Mean Reversion Strategy
# =============================================================================
# We want to buy more when RSI shows STRONG oversold (RSI < 20)
# and less when RSI shows WEAK oversold (20 < RSI < 30)

def calculate_rsi_signal_strength(rsi_value):
    """
    Convert RSI to signal strength [0.0, 1.0]
    
    RSI mapping:
    - RSI <= 15: signal_strength = 1.0 (VERY oversold, full allocation)
    - RSI = 20: signal_strength = 0.75 (Strong oversold, 75% allocation)
    - RSI = 25: signal_strength = 0.5 (Medium oversold, 50% allocation)  
    - RSI = 30: signal_strength = 0.25 (Weak oversold, 25% allocation)
    - RSI >= 30: No entry signal
    """
    if rsi_value >= 30:
        return 0.0  # No signal
    elif rsi_value <= 15:
        return 1.0  # Maximum signal
    else:
        # Linear interpolation between 30 (min) and 15 (max)
        return (30 - rsi_value) / (30 - 15)

# =============================================================================
# EXAMPLE 1: Basic Signal-Weighted Sizing
# =============================================================================

print("=" * 60)
print("EXAMPLE 1: Basic Signal-Weighted Position Sizing")
print("=" * 60)

# Create signal-weighted sizer
# Base: $10,000 per trade (at full signal strength)
# Min: 25% of base ($2,500 at weakest signal)
# Max: 100% of base ($10,000 at strongest signal)
sizer = SignalWeighted(
    base_dollar_amount=10000,
    min_allocation_pct=0.25,
    max_allocation_pct=1.0
)

# Test different RSI scenarios
price = 100.0  # SPY at $100
available_cash = 50000

scenarios = [
    (15, "VERY OVERSOLD - Buy aggressively"),
    (18, "Strong oversold"),
    (22, "Moderate oversold"),
    (26, "Weak oversold"),
    (29, "Barely oversold"),
    (32, "No signal (don't enter)")
]

print(f"\nSPY Price: ${price}")
print(f"Available Cash: ${available_cash:,.0f}")
print(f"Base Allocation: $10,000\n")

for rsi, description in scenarios:
    signal_strength = calculate_rsi_signal_strength(rsi)
    
    shares = sizer.calculate_shares(
        price=price,
        available_cash=available_cash,
        portfolio_value=50000,
        signal_strength=signal_strength
    )
    
    position_value = shares * price
    
    print(f"RSI={rsi:2d} ({description})")
    print(f"  Signal Strength: {signal_strength:.2f}")
    print(f"  Shares: {shares:.0f}")
    print(f"  Position Value: ${position_value:,.0f}")
    print()

# =============================================================================
# EXAMPLE 2: Aggressive Signal-Weighting
# =============================================================================

print("=" * 60)
print("EXAMPLE 2: Aggressive Signal-Weighted Sizing")
print("=" * 60)

# More aggressive: Allow up to 150% allocation on strongest signals
aggressive_sizer = SignalWeighted(
    base_dollar_amount=10000,
    min_allocation_pct=0.10,  # Only 10% minimum
    max_allocation_pct=1.5    # Up to 150% on best signals!
)

print("\nAggressive sizing (10% min, 150% max):\n")

for rsi, description in scenarios[:3]:  # Only show strong signals
    signal_strength = calculate_rsi_signal_strength(rsi)
    
    shares = aggressive_sizer.calculate_shares(
        price=price,
        available_cash=available_cash,
        portfolio_value=50000,
        signal_strength=signal_strength
    )
    
    position_value = shares * price
    
    print(f"RSI={rsi:2d}")
    print(f"  Signal: {signal_strength:.2f} → Position: ${position_value:,.0f}")

# =============================================================================
# EXAMPLE 3: Comparison with Fixed Sizing
# =============================================================================

print("\n" + "=" * 60)
print("EXAMPLE 3: Signal-Weighted vs Fixed Sizing")
print("=" * 60)

fixed_sizer = FixedDollarAmount(dollar_amount=10000)
signal_sizer = SignalWeighted(
    base_dollar_amount=10000,
    min_allocation_pct=0.25,
    max_allocation_pct=1.0
)

print("\nComparing 3 entry scenarios:\n")

test_cases = [
    (15, "Best signal (RSI=15)"),
    (22, "Medium signal (RSI=22)"),
    (29, "Weak signal (RSI=29)")
]

for rsi, label in test_cases:
    signal_strength = calculate_rsi_signal_strength(rsi)
    
    # Fixed sizing - always same
    fixed_shares = fixed_sizer.calculate_shares(
        price=price,
        available_cash=available_cash,
        portfolio_value=50000
    )
    
    # Signal-weighted - varies by strength
    signal_shares = signal_sizer.calculate_shares(
        price=price,
        available_cash=available_cash,
        portfolio_value=50000,
        signal_strength=signal_strength
    )
    
    print(f"{label}")
    print(f"  Fixed Sizing:    ${fixed_shares * price:,.0f}")
    print(f"  Signal-Weighted: ${signal_shares * price:,.0f}")
    print(f"  Difference:      ${(signal_shares - fixed_shares) * price:+,.0f}")
    print()

# =============================================================================
# EXAMPLE 4: Greeks Strategy Signal Weighting
# =============================================================================

print("=" * 60)
print("EXAMPLE 4: Greeks Strategy - Weighted by Theta/Premium")
print("=" * 60)

def calculate_theta_signal_strength(theta, premium):
    """
    For options strategy: Signal strength based on theta decay rate
    
    Higher theta decay relative to premium = stronger signal
    (More time decay = better value for short options)
    """
    theta_pct = abs(theta) / premium  # theta is negative
    
    # Normalize to [0, 1]
    # Assume 1% daily theta = weak signal
    # Assume 5% daily theta = strong signal
    if theta_pct <= 0.01:
        return 0.0
    elif theta_pct >= 0.05:
        return 1.0
    else:
        return (theta_pct - 0.01) / (0.05 - 0.01)

options_sizer = SignalWeighted(
    base_dollar_amount=5000,  # $5k base per option trade
    min_allocation_pct=0.30,
    max_allocation_pct=1.0
)

print("\nOption signal strength based on theta/premium ratio:\n")

option_scenarios = [
    (0.50, 100, "High theta/premium"),
    (0.30, 100, "Medium theta/premium"),
    (0.10, 100, "Low theta/premium"),
]

for theta, premium, description in option_scenarios:
    signal = calculate_theta_signal_strength(theta, premium)
    allocation = options_sizer.base_dollar_amount * \
                (options_sizer.min_allocation_pct + 
                 (options_sizer.max_allocation_pct - options_sizer.min_allocation_pct) * signal)
    
    print(f"Theta=${theta:.2f}/day, Premium=${premium:.0f} ({description})")
    print(f"  Theta%: {theta/premium*100:.1f}% per day")
    print(f"  Signal: {signal:.2f}")
    print(f"  Allocation: ${allocation:,.0f}")
    print()

print("=" * 60)
print("KEY TAKEAWAYS")
print("=" * 60)
print("""
1. Signal-weighted sizing lets you "lean in" on high-conviction trades
2. Reduces risk on weaker signals while still capturing opportunities
3. Can significantly improve risk-adjusted returns
4. Works for any strategy with quantifiable signal strength:
   - RSI levels (mean reversion)
   - Theta/premium ratios (options)
   - Volatility differentials
   - Multiple indicator confluence
   - Machine learning prediction confidence
""")
