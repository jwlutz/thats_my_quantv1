"""
Black-Scholes option pricing and Greeks calculation.
Used for interpolating option prices between snapshots using Greeks.
"""

import numpy as np
from scipy.stats import norm
from typing import Tuple, Dict


def black_scholes_price(
    S: float,
    K: float,
    T: float,
    r: float,
    sigma: float,
    option_type: str = 'C'
) -> float:
    """
    Calculate Black-Scholes option price.
    
    Args:
        S: Current stock price
        K: Strike price
        T: Time to expiration in years
        r: Risk-free rate (annualized)
        sigma: Implied volatility (annualized)
        option_type: 'C' for call, 'P' for put
    
    Returns:
        Option price
    """
    if T <= 0:
        # At expiration, return intrinsic value
        if option_type == 'C':
            return max(0, S - K)
        else:
            return max(0, K - S)
    
    d1 = (np.log(S / K) + (r + 0.5 * sigma**2) * T) / (sigma * np.sqrt(T))
    d2 = d1 - sigma * np.sqrt(T)
    
    if option_type == 'C':
        price = S * norm.cdf(d1) - K * np.exp(-r * T) * norm.cdf(d2)
    else:  # Put
        price = K * np.exp(-r * T) * norm.cdf(-d2) - S * norm.cdf(-d1)
    
    return price


def calculate_greeks(
    S: float,
    K: float,
    T: float,
    r: float,
    sigma: float,
    option_type: str = 'C'
) -> Dict[str, float]:
    """
    Calculate option Greeks using Black-Scholes.
    
    Args:
        S: Current stock price
        K: Strike price
        T: Time to expiration in years
        r: Risk-free rate (annualized)
        sigma: Implied volatility (annualized)
        option_type: 'C' for call, 'P' for put
    
    Returns:
        Dictionary with delta, gamma, vega, theta, rho
    """
    if T <= 0:
        # At expiration
        if option_type == 'C':
            delta = 1.0 if S > K else 0.0
        else:
            delta = -1.0 if S < K else 0.0
        return {
            'delta': delta,
            'gamma': 0.0,
            'vega': 0.0,
            'theta': 0.0,
            'rho': 0.0
        }
    
    d1 = (np.log(S / K) + (r + 0.5 * sigma**2) * T) / (sigma * np.sqrt(T))
    d2 = d1 - sigma * np.sqrt(T)
    
    # Delta
    if option_type == 'C':
        delta = norm.cdf(d1)
    else:
        delta = norm.cdf(d1) - 1
    
    # Gamma (same for calls and puts)
    gamma = norm.pdf(d1) / (S * sigma * np.sqrt(T))
    
    # Vega (same for calls and puts) - per 1% change in volatility
    vega = S * norm.pdf(d1) * np.sqrt(T) / 100
    
    # Theta - per day
    if option_type == 'C':
        theta = (
            -S * norm.pdf(d1) * sigma / (2 * np.sqrt(T))
            - r * K * np.exp(-r * T) * norm.cdf(d2)
        ) / 365
    else:
        theta = (
            -S * norm.pdf(d1) * sigma / (2 * np.sqrt(T))
            + r * K * np.exp(-r * T) * norm.cdf(-d2)
        ) / 365
    
    # Rho - per 1% change in interest rate
    if option_type == 'C':
        rho = K * T * np.exp(-r * T) * norm.cdf(d2) / 100
    else:
        rho = -K * T * np.exp(-r * T) * norm.cdf(-d2) / 100
    
    return {
        'delta': delta,
        'gamma': gamma,
        'vega': vega,
        'theta': theta,
        'rho': rho
    }


def interpolate_option_price_with_greeks(
    initial_price: float,
    initial_underlying: float,
    current_underlying: float,
    time_elapsed_days: float,
    greeks: Dict[str, float]
) -> float:
    """
    Interpolate option price between snapshots using Greeks.
    
    This uses a first-order Taylor expansion:
    ΔPrice ≈ delta * ΔS + 0.5 * gamma * (ΔS)² + theta * Δt + vega * Δσ
    
    We ignore vega (volatility change) since we don't have real-time IV updates.
    
    Args:
        initial_price: Option price at snapshot
        initial_underlying: Underlying price at snapshot
        current_underlying: Current underlying price
        time_elapsed_days: Days elapsed since snapshot
        greeks: Dictionary with delta, gamma, theta from snapshot
    
    Returns:
        Interpolated option price
    """
    delta_S = current_underlying - initial_underlying
    
    # Price change components
    delta_contribution = greeks['delta'] * delta_S
    gamma_contribution = 0.5 * greeks['gamma'] * delta_S**2
    theta_contribution = greeks['theta'] * time_elapsed_days
    
    # Total price change
    price_change = delta_contribution + gamma_contribution + theta_contribution
    
    new_price = initial_price + price_change
    
    # Option prices can't be negative
    return max(0.0, new_price)


def estimate_option_price_with_bs(
    S: float,
    K: float,
    T: float,
    r: float,
    sigma: float,
    option_type: str = 'C',
    snapshot_price: float = None,
    snapshot_underlying: float = None,
    snapshot_greeks: Dict[str, float] = None,
    time_since_snapshot_days: float = 0.0,
    use_greeks_interpolation: bool = True
) -> Tuple[float, Dict[str, float]]:
    """
    Estimate option price using either:
    1. Greeks-based interpolation from last snapshot (preferred)
    2. Direct Black-Scholes calculation (fallback)
    
    Args:
        S: Current underlying price
        K: Strike price
        T: Time to expiration in years
        r: Risk-free rate
        sigma: Implied volatility from snapshot
        option_type: 'C' or 'P'
        snapshot_price: Option price at last snapshot
        snapshot_underlying: Underlying price at last snapshot
        snapshot_greeks: Greeks calculated at last snapshot
        time_since_snapshot_days: Days since last snapshot
        use_greeks_interpolation: If True and snapshot data available, use Greeks
    
    Returns:
        Tuple of (estimated_price, current_greeks)
    """
    # Calculate current Greeks for reference
    current_greeks = calculate_greeks(S, K, T, r, sigma, option_type)
    
    # If we have snapshot data and want to use Greeks interpolation
    if (use_greeks_interpolation and 
        snapshot_price is not None and 
        snapshot_underlying is not None and 
        snapshot_greeks is not None):
        
        estimated_price = interpolate_option_price_with_greeks(
            initial_price=snapshot_price,
            initial_underlying=snapshot_underlying,
            current_underlying=S,
            time_elapsed_days=time_since_snapshot_days,
            greeks=snapshot_greeks
        )
    else:
        # Fallback to direct BS calculation
        estimated_price = black_scholes_price(S, K, T, r, sigma, option_type)
    
    return estimated_price, current_greeks


# Example usage and testing
if __name__ == "__main__":
    print("="*80)
    print("Black-Scholes Greeks-Based Option Price Interpolation")
    print("="*80)
    
    # Example: SPY option
    S0 = 600.0  # Initial underlying price
    K = 600.0   # Strike (ATM)
    T = 1/365   # 0-DTE (1 day to expiration)
    r = 0.05    # 5% risk-free rate
    sigma = 0.15  # 15% IV
    option_type = 'C'
    
    # At snapshot time
    print(f"\n1. At Snapshot Time:")
    print(f"   Underlying: ${S0:.2f}")
    print(f"   Strike: ${K:.2f}")
    print(f"   Time to exp: {T*365:.1f} days")
    print(f"   IV: {sigma*100:.1f}%")
    
    price_snapshot = black_scholes_price(S0, K, T, r, sigma, option_type)
    greeks_snapshot = calculate_greeks(S0, K, T, r, sigma, option_type)
    
    print(f"   Option Price: ${price_snapshot:.4f}")
    print(f"   Delta: {greeks_snapshot['delta']:.4f}")
    print(f"   Gamma: {greeks_snapshot['gamma']:.4f}")
    print(f"   Theta: ${greeks_snapshot['theta']:.4f} per day")
    print(f"   Vega: ${greeks_snapshot['vega']:.4f} per 1% IV")
    
    # 15 minutes later, underlying moved
    print(f"\n2. 15 Minutes Later (between snapshots):")
    S_new = 600.50  # Underlying up $0.50
    T_new = T - 15/(365*24*60)  # 15 minutes less time
    time_elapsed = 15/(24*60)  # In days
    
    print(f"   Underlying: ${S_new:.2f} (moved ${S_new-S0:+.2f})")
    print(f"   Time elapsed: {time_elapsed*24*60:.1f} minutes")
    
    # Method 1: Greeks interpolation
    price_greeks = interpolate_option_price_with_greeks(
        price_snapshot, S0, S_new, time_elapsed, greeks_snapshot
    )
    
    # Method 2: Direct BS (for comparison)
    price_bs = black_scholes_price(S_new, K, T_new, r, sigma, option_type)
    
    print(f"\n   Greeks Interpolation: ${price_greeks:.4f}")
    print(f"   Direct Black-Scholes: ${price_bs:.4f}")
    print(f"   Difference: ${abs(price_greeks - price_bs):.4f}")
    print(f"   % Difference: {abs(price_greeks - price_bs)/price_bs*100:.2f}%")
    
    # Show contribution breakdown
    delta_S = S_new - S0
    delta_contrib = greeks_snapshot['delta'] * delta_S
    gamma_contrib = 0.5 * greeks_snapshot['gamma'] * delta_S**2
    theta_contrib = greeks_snapshot['theta'] * time_elapsed
    
    print(f"\n   Price Change Breakdown:")
    print(f"   Delta contribution: ${delta_contrib:+.4f}")
    print(f"   Gamma contribution: ${gamma_contrib:+.4f}")
    print(f"   Theta contribution: ${theta_contrib:+.4f}")
    print(f"   Total change: ${delta_contrib + gamma_contrib + theta_contrib:+.4f}")
