#!/usr/bin/env python3
"""Helper function to find best ATM option, falling back to later expirations if 0-DTE is too cheap."""
import pandas as pd
import numpy as np

def find_atm_option_with_fallback(options_df, current_price, option_type, max_strikes_otm=2, min_price=0.50, prefer_dte=0):
    """
    Find the ATM option with filters. If 0-DTE option is < min_price, try next expiration.
    
    Args:
        options_df: DataFrame with columns: symbol, date, expiration, strike, type, bid, ask, close
        current_price: Current underlying price
        option_type: 'C' for call, 'P' for put
        max_strikes_otm: Maximum strikes out of the money
        min_price: Minimum bid price
        prefer_dte: Preferred days to expiration (0 for same-day)
    
    Returns:
        (bid_price, strike, strikes_otm, expiration_date) or (None, None, None, None)
    """
    if options_df is None or len(options_df) == 0:
        return None, None, None, None

    # Defensive: ensure expected columns exist
    if 'type' not in options_df.columns:
        return None, None, None, None

    # Filter by option type
    options_df = options_df[options_df['type'] == option_type].copy()
    
    if len(options_df) == 0:
        return None, None, None, None
    
    # Normalize dates
    options_df['expiration'] = pd.to_datetime(options_df['expiration'])
    options_df['date'] = pd.to_datetime(options_df['date'])
    options_df['expiration_date'] = options_df['expiration'].dt.date
    options_df['trade_date'] = options_df['date'].dt.date
    
    # Calculate DTE (days to expiration)
    options_df['dte'] = (options_df['expiration_date'] - options_df['trade_date']).apply(lambda x: x.days if pd.notna(x) else None)
    
    # Get unique expirations sorted by DTE
    expirations = options_df.sort_values('dte')['expiration_date'].unique()
    
    # Try each expiration starting with 0-DTE
    for exp_date in expirations:
        exp_opts = options_df[options_df['expiration_date'] == exp_date].copy()
        
        if len(exp_opts) == 0:
            continue
        
        # Calculate distance to ATM
        exp_opts['distance'] = abs(exp_opts['strike'] - current_price)
        
        # Find ATM option
        atm_idx = exp_opts['distance'].idxmin()
        atm_option = exp_opts.loc[atm_idx]
        
        # Calculate strike interval
        strikes = sorted(exp_opts['strike'].unique())
        if len(strikes) >= 2:
            strike_interval = strikes[1] - strikes[0]
        else:
            strike_interval = 1.0
        
        # Calculate strikes OTM
        if option_type == 'C':
            strikes_otm = max(0, (atm_option['strike'] - current_price) / strike_interval)
        else:  # PUT
            strikes_otm = max(0, (current_price - atm_option['strike']) / strike_interval)
        
        # Check OTM filter
        if strikes_otm > max_strikes_otm:
            continue
        
        # Check price filter
        bid = atm_option.get('bid', np.nan)
        if pd.isna(bid) or bid < min_price:
            # This expiration too cheap, try next
            continue
        
        # Found valid option
        return bid, atm_option['strike'], strikes_otm, exp_date
    
    # No valid option found at any expiration
    return None, None, None, None
