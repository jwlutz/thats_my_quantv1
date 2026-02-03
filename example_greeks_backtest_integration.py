#!/usr/bin/env python
"""
Example: Integrating Greeks-based interpolation into options backtest.
This shows how to modify backtest_real_options.py to use Greeks.
"""

import pandas as pd
import numpy as np
from datetime import datetime
import sys
sys.path.insert(0, '/Users/nate/quant/thats_my_quantv1')

from backtester.black_scholes import (
    calculate_greeks,
    interpolate_option_price_with_greeks
)


class OptionsSnapshotInterpolator:
    """
    Helper class to interpolate option prices between snapshots using Greeks.
    
    Usage:
        interpolator = OptionsSnapshotInterpolator(snapshots_df, underlying_df)
        price = interpolator.get_option_price(timestamp, strike, expiration, option_type)
    """
    
    def __init__(self, snapshots_df, underlying_df, risk_free_rate=0.045):
        """
        Args:
            snapshots_df: DataFrame with options snapshots including Greeks
                Columns: date, strike, expiration, type, close, 
                        delta, gamma, theta, implied_volatility, underlying_price
            underlying_df: DataFrame with 1-minute underlying prices
                Index: timestamps, Columns: close
            risk_free_rate: Risk-free rate for calculating Greeks
        """
        self.snapshots = snapshots_df.copy()
        self.underlying = underlying_df.copy()
        self.risk_free_rate = risk_free_rate
        
        # Ensure timestamps are datetime
        self.snapshots['date'] = pd.to_datetime(self.snapshots['date'])
        self.underlying.index = pd.to_datetime(self.underlying.index)
        
        # Sort by date
        self.snapshots = self.snapshots.sort_values('date')
        
        # Create a lookup dict for fast access
        self._create_snapshot_lookup()
    
    def _create_snapshot_lookup(self):
        """Create dictionary for fast snapshot lookup."""
        self.snapshot_lookup = {}
        for _, row in self.snapshots.iterrows():
            key = (row['strike'], row['expiration'], row['type'])
            if key not in self.snapshot_lookup:
                self.snapshot_lookup[key] = []
            self.snapshot_lookup[key].append(row)
    
    def _find_most_recent_snapshot(self, timestamp, strike, expiration, option_type):
        """Find the most recent snapshot before or at timestamp."""
        key = (strike, expiration, option_type)
        if key not in self.snapshot_lookup:
            return None
        
        snapshots = self.snapshot_lookup[key]
        
        # Find most recent snapshot <= timestamp
        valid_snapshots = [s for s in snapshots if s['date'] <= timestamp]
        if not valid_snapshots:
            return None
        
        return max(valid_snapshots, key=lambda x: x['date'])
    
    def get_option_price(self, timestamp, strike, expiration, option_type='C', 
                        method='greeks'):
        """
        Get option price at any timestamp using interpolation.
        
        Args:
            timestamp: Timestamp to get price for
            strike: Strike price
            expiration: Expiration date
            option_type: 'C' for call, 'P' for put
            method: 'greeks' (interpolation) or 'snapshot' (last known price)
        
        Returns:
            Interpolated option price or None if not available
        """
        # Find most recent snapshot
        snapshot = self._find_most_recent_snapshot(
            timestamp, strike, expiration, option_type
        )
        
        if snapshot is None:
            return None
        
        # If method is 'snapshot', just return the snapshot price
        if method == 'snapshot':
            return snapshot['close']
        
        # Get current underlying price
        if timestamp not in self.underlying.index:
            # Find nearest underlying price
            idx = self.underlying.index.get_indexer([timestamp], method='nearest')[0]
            if idx == -1:
                return None
            current_underlying = self.underlying.iloc[idx]['close']
        else:
            current_underlying = self.underlying.loc[timestamp, 'close']
        
        # Calculate time elapsed since snapshot
        time_elapsed_seconds = (timestamp - snapshot['date']).total_seconds()
        time_elapsed_days = time_elapsed_seconds / (24 * 3600)
        
        # Check if we have Greeks in the snapshot
        has_greeks = all(k in snapshot for k in ['delta', 'gamma', 'theta'])
        
        if not has_greeks:
            # If no Greeks, calculate them now using snapshot IV
            if 'implied_volatility' not in snapshot or snapshot['implied_volatility'] <= 0:
                return snapshot['close']  # Fallback to snapshot price
            
            time_to_exp = (pd.to_datetime(expiration) - timestamp).total_seconds() / (365 * 24 * 3600)
            if time_to_exp <= 0:
                # Expired option, return intrinsic value
                if option_type == 'C':
                    return max(0, current_underlying - strike)
                else:
                    return max(0, strike - current_underlying)
            
            greeks = calculate_greeks(
                S=snapshot.get('underlying_price', current_underlying),
                K=strike,
                T=time_to_exp,
                r=self.risk_free_rate,
                sigma=snapshot['implied_volatility'],
                option_type=option_type
            )
        else:
            # Use Greeks from snapshot
            greeks = {
                'delta': snapshot['delta'],
                'gamma': snapshot['gamma'],
                'theta': snapshot['theta'],
                'vega': snapshot.get('vega', 0),
                'rho': snapshot.get('rho', 0)
            }
        
        # Interpolate price using Greeks
        interpolated_price = interpolate_option_price_with_greeks(
            initial_price=snapshot['close'],
            initial_underlying=snapshot.get('underlying_price', snapshot['close']),
            current_underlying=current_underlying,
            time_elapsed_days=time_elapsed_days,
            greeks=greeks
        )
        
        return interpolated_price


def example_usage():
    """Example of how to use the interpolator in a backtest."""
    
    print("="*80)
    print("Greeks-Based Interpolation - Backtest Integration Example")
    print("="*80)
    
    # Load your data (example paths)
    # In real use, these would be your actual data files
    
    print("\n1. Loading data...")
    print("   - Options snapshots (with Greeks)")
    print("   - SPY 1-minute bars")
    
    # Example: Load options snapshots
    # snapshots = pd.read_csv('data/options_snapshots/2026-01-29/options_SPY_2026-01-29.csv')
    
    # Example: Load underlying 1-minute data
    # underlying = pd.read_csv('1_month_data/spy_1min_30days.csv', index_col=0, parse_dates=True)
    
    # For this example, create dummy data
    dates = pd.date_range('2026-01-29 09:30', periods=10, freq='15min')
    snapshots = pd.DataFrame({
        'date': dates,
        'strike': 600.0,
        'expiration': '2026-01-30',
        'type': 'C',
        'close': [2.00, 2.10, 2.05, 2.15, 2.20, 2.18, 2.25, 2.30, 2.28, 2.35],
        'delta': [0.50] * 10,
        'gamma': [0.15] * 10,
        'theta': [-1.5] * 10,
        'implied_volatility': [0.12] * 10,
        'underlying_price': [600.0, 600.2, 600.1, 600.3, 600.4, 600.35, 600.5, 600.6, 600.55, 600.7],
    })
    
    underlying_index = pd.date_range('2026-01-29 09:30', periods=100, freq='1min')
    underlying = pd.DataFrame({
        'close': np.linspace(600.0, 600.7, 100)
    }, index=underlying_index)
    
    print("   ✓ Data loaded")
    
    # Create interpolator
    print("\n2. Creating interpolator...")
    interpolator = OptionsSnapshotInterpolator(
        snapshots_df=snapshots,
        underlying_df=underlying
    )
    print("   ✓ Interpolator ready")
    
    # Example: Get prices at different timestamps
    print("\n3. Getting option prices at 1-minute intervals...")
    print(f"\n   {'Time':<20} {'Method':<12} {'Price':<10} {'Notes'}")
    print(f"   {'-'*65}")
    
    test_times = [
        '2026-01-29 09:30',  # Exact snapshot time
        '2026-01-29 09:37',  # 7 min after snapshot
        '2026-01-29 09:45',  # Exact snapshot time
        '2026-01-29 09:52',  # 7 min after snapshot
    ]
    
    for ts_str in test_times:
        ts = pd.Timestamp(ts_str)
        
        # Method 1: Snapshot only (old way)
        price_snapshot = interpolator.get_option_price(
            ts, strike=600.0, expiration='2026-01-30', 
            option_type='C', method='snapshot'
        )
        
        # Method 2: Greeks interpolation (new way)
        price_greeks = interpolator.get_option_price(
            ts, strike=600.0, expiration='2026-01-30', 
            option_type='C', method='greeks'
        )
        
        is_snapshot = any(abs((ts - snap_ts).total_seconds()) < 1 
                         for snap_ts in snapshots['date'])
        note = "Exact snapshot" if is_snapshot else "Interpolated"
        
        print(f"   {ts_str:<20} {'Snapshot':<12} ${price_snapshot:<9.4f} {note}")
        print(f"   {ts_str:<20} {'Greeks':<12} ${price_greeks:<9.4f} {note}")
        print(f"   {' '*20} {'Difference':<12} ${abs(price_greeks-price_snapshot):<9.4f}")
        print()
    
    print("="*80)
    print("INTEGRATION NOTES:")
    print("="*80)
    print("""
To integrate into your backtest:

1. Replace direct snapshot lookups:
   OLD: option_price = snapshots[snapshots['date'] == entry_time]['close']
   NEW: option_price = interpolator.get_option_price(entry_time, strike, exp, 'C')

2. Entry and exit prices now accurate to the minute:
   entry_price = interpolator.get_option_price(entry_time, ...)
   exit_price = interpolator.get_option_price(exit_time, ...)

3. Benefits:
   ✓ Accounts for time decay (theta) between snapshots
   ✓ Accounts for underlying price moves (delta, gamma)
   ✓ Much more accurate P&L calculations
   ✓ Can see exactly when trades went profitable/unprofitable

4. Performance:
   - Fast! No iterative solving
   - Pre-calculated Greeks at snapshot time
   - Simple linear interpolation with Greeks
    """)


if __name__ == "__main__":
    example_usage()
