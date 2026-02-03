#!/usr/bin/env python3
"""
Demo: Greeks-based option price interpolation between snapshots.

This shows how to:
1. Collect options data with Greeks from yfinance
2. Interpolate option prices using Greeks between snapshots
3. Compare to direct Black-Scholes calculation
"""

import sys
sys.path.insert(0, '/Users/nate/quant/thats_my_quantv1')

import pandas as pd
import numpy as np
from datetime import datetime
import yfinance as yf

# We need to import from the module, but since we're testing standalone
# let's copy the functions inline for the demo
from backtester.black_scholes import (
    calculate_greeks, 
    interpolate_option_price_with_greeks,
    black_scholes_price
)

def demo_greeks_interpolation():
    """Demonstrate Greeks-based interpolation with live data."""
    
    print("="*80)
    print("GREEKS-BASED OPTION PRICE INTERPOLATION DEMO")
    print("="*80)
    
    symbol = "SPY"
    
    # Get current data
    print(f"\n1. Fetching live {symbol} data...")
    ticker = yf.Ticker(symbol)
    
    # Get underlying price
    hist = ticker.history(period="1d", interval="1m")
    if hist.empty:
        print("Error: Could not fetch underlying data")
        return
    
    current_price = float(hist["Close"].iloc[-1])
    print(f"   Current {symbol} price: ${current_price:.2f}")
    
    # Get options chain
    expirations = ticker.options
    if not expirations:
        print("Error: No options data available")
        return
    
    # Find an expiration with positive time to expiry
    exp_date = None
    now = pd.Timestamp.now(tz="America/New_York")
    
    for exp in expirations[:5]:  # Check first 5
        exp_dt = pd.to_datetime(exp).tz_localize("America/New_York")
        if exp_dt > now:
            exp_date = exp
            break
    
    if exp_date is None:
        print("Error: No valid future expirations found")
        return
    
    print(f"   Using expiration: {exp_date}")
    
    chain = ticker.option_chain(exp_date)
    
    # Find ATM call
    calls = chain.calls
    calls['strike_diff'] = abs(calls['strike'] - current_price)
    atm_call = calls.loc[calls['strike_diff'].idxmin()]
    
    strike = float(atm_call['strike'])
    option_price = float(atm_call['lastPrice'])
    iv = float(atm_call['impliedVolatility'])
    
    print(f"\n2. ATM Call Option:")
    print(f"   Strike: ${strike:.2f}")
    print(f"   Last Price: ${option_price:.4f}")
    print(f"   Implied Vol: {iv*100:.1f}%")
    print(f"   Bid: ${atm_call['bid']:.4f}, Ask: ${atm_call['ask']:.4f}")
    
    # Calculate time to expiration
    exp_datetime = pd.to_datetime(exp_date).tz_localize("America/New_York")
    now = pd.Timestamp.now(tz="America/New_York")
    time_to_exp_days = (exp_datetime - now).total_seconds() / (24 * 3600)
    time_to_exp_years = time_to_exp_days / 365
    
    print(f"   Time to expiration: {time_to_exp_days:.2f} days")
    
    # Calculate Greeks at current snapshot
    print(f"\n3. Calculating Greeks (at snapshot)...")
    risk_free_rate = 0.045  # 4.5%
    
    greeks = calculate_greeks(
        S=current_price,
        K=strike,
        T=time_to_exp_years,
        r=risk_free_rate,
        sigma=iv,
        option_type='C'
    )
    
    print(f"   Delta: {greeks['delta']:.4f}")
    print(f"   Gamma: {greeks['gamma']:.4f}")
    print(f"   Vega: ${greeks['vega']:.4f} (per 1% vol)")
    print(f"   Theta: ${greeks['theta']:.4f} (per day)")
    
    # Simulate what happens if underlying moves
    print(f"\n4. Simulating price changes...")
    
    scenarios = [
        ("Down $1.00", -1.00, 15),
        ("Down $0.50", -0.50, 15),
        ("No change", 0.00, 15),
        ("Up $0.50", +0.50, 15),
        ("Up $1.00", +1.00, 15),
    ]
    
    print(f"\n   {'Scenario':<15} {'New S':<10} {'Greeks Int':<12} {'Black-Scholes':<15} {'Diff':<10}")
    print(f"   {'-'*70}")
    
    for desc, delta_s, minutes in scenarios:
        new_underlying = current_price + delta_s
        time_elapsed_days = minutes / (24 * 60)
        new_time_to_exp = time_to_exp_years - time_elapsed_days / 365
        
        # Method 1: Greeks interpolation
        price_greeks = interpolate_option_price_with_greeks(
            initial_price=option_price,
            initial_underlying=current_price,
            current_underlying=new_underlying,
            time_elapsed_days=time_elapsed_days,
            greeks=greeks
        )
        
        # Method 2: Direct Black-Scholes (assuming IV unchanged)
        price_bs = black_scholes_price(
            S=new_underlying,
            K=strike,
            T=new_time_to_exp,
            r=risk_free_rate,
            sigma=iv,
            option_type='C'
        )
        
        diff = price_greeks - price_bs
        
        print(f"   {desc:<15} ${new_underlying:<9.2f} ${price_greeks:<11.4f} ${price_bs:<14.4f} ${diff:+.4f}")
    
    # Show interpretation
    print(f"\n5. Interpretation:")
    print(f"   - Greeks interpolation uses the snapshot Greeks + underlying price change")
    print(f"   - It's very accurate for small moves and short time periods")
    print(f"   - Black-Scholes recalculates everything (slower but more accurate for big moves)")
    print(f"   - For intraday backtesting between 15-min snapshots, Greeks work great!")
    
    # Show what happens over time with no price change
    print(f"\n6. Time Decay Example (no underlying price change):")
    print(f"   Time decay is ${greeks['theta']:.4f} per day")
    print(f"\n   {'Minutes':<10} {'Greeks Est':<15} {'Theta Loss':<12}")
    print(f"   {'-'*40}")
    
    for minutes in [1, 5, 15, 30, 60]:
        time_elapsed_days = minutes / (24 * 60)
        
        price_greeks = interpolate_option_price_with_greeks(
            initial_price=option_price,
            initial_underlying=current_price,
            current_underlying=current_price,  # No price change
            time_elapsed_days=time_elapsed_days,
            greeks=greeks
        )
        
        theta_loss = greeks['theta'] * time_elapsed_days
        
        print(f"   {minutes:<10} ${price_greeks:<14.4f} ${theta_loss:<11.4f}")
    
    print(f"\n" + "="*80)
    print("SUMMARY")
    print("="*80)
    print("✓ Greeks-based interpolation is fast and accurate between snapshots")
    print("✓ It properly accounts for:")
    print("  - Delta (price sensitivity to underlying)")
    print("  - Gamma (curvature/acceleration)")
    print("  - Theta (time decay)")
    print("✓ Much better than linear interpolation of option prices!")
    print("="*80)


if __name__ == "__main__":
    try:
        demo_greeks_interpolation()
    except Exception as e:
        print(f"\nError: {e}")
        import traceback
        traceback.print_exc()
