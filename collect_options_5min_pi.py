#!/home/pi/quant_collector/venv/bin/python3
"""
Options Data Collector - Raspberry Pi Version

Collects 0-DTE options data with Greeks every 5 minutes during market hours.

Adapted for Raspberry Pi with:
- Virtual environment Python path
- Raspberry Pi directory structure
- Standalone script (doesn't require backtester package structure)
"""

import os
import sys
from pathlib import Path
from datetime import datetime, timedelta
import numpy as np
import pandas as pd
import yfinance as yf

# Add backtester directory to path to import black_scholes
sys.path.insert(0, str(Path.home() / 'quant_collector'))
from backtester.black_scholes import calculate_greeks

# =============================================================================
# CONFIGURATION
# =============================================================================

SYMBOL = 'SPY'
DATA_DIR = Path.home() / 'quant_collector' / 'data' / 'options'
DATA_DIR.mkdir(parents=True, exist_ok=True)

RISK_FREE_RATE = 0.045  # 4.5%

# Trading hours (EST) - only collect during market hours
MARKET_OPEN_HOUR = 10  # 10:00 AM EST
MARKET_CLOSE_HOUR = 15  # 3:00 PM EST
MARKET_CLOSE_MINUTE = 30  # 3:30 PM EST

LOG_FILE = Path.home() / 'quant_collector' / 'options_collector.log'

# =============================================================================
# FUNCTIONS
# =============================================================================

def log(message):
    """Log message to both console and file."""
    timestamp = datetime.now().strftime('%Y-%m-%d %H:%M:%S')
    log_message = f"[{timestamp}] {message}"
    print(log_message)
    
    try:
        with open(LOG_FILE, 'a') as f:
            f.write(log_message + '\n')
    except Exception:
        pass

def is_market_hours():
    """Check if current time is within market hours (10 AM - 3:30 PM EST)."""
    # Get current time in EST
    est_now = pd.Timestamp.now(tz='America/New_York')
    hour = est_now.hour
    minute = est_now.minute
    
    # Before 10 AM
    if hour < MARKET_OPEN_HOUR:
        return False
    
    # After 3:30 PM
    if hour > MARKET_CLOSE_HOUR or (hour == MARKET_CLOSE_HOUR and minute > MARKET_CLOSE_MINUTE):
        return False
    
    # Between 10 AM and 3:30 PM
    return True

def fetch_options_with_greeks(symbol: str, max_expirations: int = 3) -> pd.DataFrame:
    """
    Fetch options data with Greeks for 0-DTE options.
    
    Returns DataFrame with columns: 
        symbol, date, expiration, strike, type, bid, ask, close, 
        implied_volatility, delta, gamma, vega, theta, rho
    """
    
    log(f"Fetching options for {symbol}...")
    
    t = yf.Ticker(symbol)
    exps = list(t.options or [])
    
    if not exps:
        log(f"No expirations found for {symbol}")
        return pd.DataFrame()
    
    exps = exps[:max_expirations]
    
    # Use NY market date for the snapshot
    ny_now = pd.Timestamp.now(tz="America/New_York")
    snap_date = pd.Timestamp(ny_now.date())
    
    # Get current underlying price
    underlying_price = None
    try:
        hist = t.history(period="1d", interval="1m")
        if not hist.empty:
            underlying_price = float(hist["Close"].iloc[-1])
            log(f"Underlying price: ${underlying_price:.2f}")
    except Exception as e:
        log(f"WARNING: Could not get underlying price: {e}")
        return pd.DataFrame()
    
    if underlying_price is None:
        log("ERROR: No underlying price available")
        return pd.DataFrame()
    
    rows = []
    total_options = 0
    
    for exp in exps:
        try:
            chain = t.option_chain(exp)
            
            # Set expiration to 4pm ET (market close)
            expiration_date = pd.to_datetime(f"{exp} 16:00:00").tz_localize('America/New_York')
            
            # Calculate time to expiration in years
            time_to_exp = (expiration_date - ny_now).total_seconds() / (365 * 24 * 3600)
            
            # Skip if already expired
            if time_to_exp <= 0:
                continue
            
            # Process CALLS
            calls = chain.calls.copy()
            if not calls.empty:
                calls["mid"] = np.where(
                    calls["bid"].notna() & calls["ask"].notna(),
                    (calls["bid"] + calls["ask"]) / 2.0,
                    np.nan,
                )
                price = calls["mid"].fillna(calls["lastPrice"])
                
                for idx, row in calls.iterrows():
                    try:
                        strike = float(row["strike"])
                        iv = float(row["impliedVolatility"])
                        bid = float(row["bid"]) if pd.notna(row["bid"]) else 0.0
                        ask = float(row["ask"]) if pd.notna(row["ask"]) else 0.0
                        close_price = float(price.iloc[idx])
                        
                        # Calculate Greeks
                        greeks = {'delta': np.nan, 'gamma': np.nan, 'vega': np.nan, 
                                 'theta': np.nan, 'rho': np.nan}
                        
                        if iv > 0 and time_to_exp > 0:
                            try:
                                greeks = calculate_greeks(
                                    S=underlying_price,
                                    K=strike,
                                    T=time_to_exp,
                                    r=RISK_FREE_RATE,
                                    sigma=iv,
                                    option_type='C'
                                )
                            except Exception:
                                pass
                        
                        rows.append({
                            'symbol': symbol,
                            'date': snap_date,
                            'expiration': expiration_date.tz_localize(None),
                            'strike': strike,
                            'type': 'C',
                            'bid': bid,
                            'ask': ask,
                            'close': close_price,
                            'implied_volatility': iv,
                            'delta': greeks['delta'],
                            'gamma': greeks['gamma'],
                            'vega': greeks['vega'],
                            'theta': greeks['theta'],
                            'rho': greeks['rho']
                        })
                        total_options += 1
                        
                    except Exception as e:
                        continue
            
            # Process PUTS
            puts = chain.puts.copy()
            if not puts.empty:
                puts["mid"] = np.where(
                    puts["bid"].notna() & puts["ask"].notna(),
                    (puts["bid"] + puts["ask"]) / 2.0,
                    np.nan,
                )
                price = puts["mid"].fillna(puts["lastPrice"])
                
                for idx, row in puts.iterrows():
                    try:
                        strike = float(row["strike"])
                        iv = float(row["impliedVolatility"])
                        bid = float(row["bid"]) if pd.notna(row["bid"]) else 0.0
                        ask = float(row["ask"]) if pd.notna(row["ask"]) else 0.0
                        close_price = float(price.iloc[idx])
                        
                        # Calculate Greeks
                        greeks = {'delta': np.nan, 'gamma': np.nan, 'vega': np.nan,
                                 'theta': np.nan, 'rho': np.nan}
                        
                        if iv > 0 and time_to_exp > 0:
                            try:
                                greeks = calculate_greeks(
                                    S=underlying_price,
                                    K=strike,
                                    T=time_to_exp,
                                    r=RISK_FREE_RATE,
                                    sigma=iv,
                                    option_type='P'
                                )
                            except Exception:
                                pass
                        
                        rows.append({
                            'symbol': symbol,
                            'date': snap_date,
                            'expiration': expiration_date.tz_localize(None),
                            'strike': strike,
                            'type': 'P',
                            'bid': bid,
                            'ask': ask,
                            'close': close_price,
                            'implied_volatility': iv,
                            'delta': greeks['delta'],
                            'gamma': greeks['gamma'],
                            'vega': greeks['vega'],
                            'theta': greeks['theta'],
                            'rho': greeks['rho']
                        })
                        total_options += 1
                        
                    except Exception as e:
                        continue
                        
        except Exception as e:
            log(f"ERROR processing expiration {exp}: {e}")
            continue
    
    if not rows:
        log("No options data collected")
        return pd.DataFrame()
    
    df = pd.DataFrame(rows)
    log(f"Collected {total_options} options across {len(exps)} expirations")
    return df

def save_snapshot(df: pd.DataFrame):
    """Save options snapshot to CSV file."""
    if df.empty:
        log("No data to save")
        return False
    
    # Create timestamp-based directory structure
    now = datetime.now()
    date_str = now.strftime('%Y-%m-%d')
    time_str = now.strftime('%H%M')
    
    # Create directory: data/options/HHMM/YYYY-MM-DD/
    save_dir = DATA_DIR / time_str / date_str
    save_dir.mkdir(parents=True, exist_ok=True)
    
    # Filename: SPY_options_YYYYMMDD_HHMM.csv
    filename = f"{SYMBOL}_options_{date_str.replace('-', '')}_{time_str}.csv"
    filepath = save_dir / filename
    
    try:
        df.to_csv(filepath, index=False)
        log(f"Saved snapshot: {filepath}")
        log(f"File size: {filepath.stat().st_size / 1024:.1f} KB")
        return True
    except Exception as e:
        log(f"ERROR saving file: {e}")
        return False

# =============================================================================
# MAIN
# =============================================================================

def main():
    """Main collection function."""
    
    log("=" * 60)
    log("Options Data Collector Started (Raspberry Pi)")
    log(f"Symbol: {SYMBOL}")
    log(f"Data directory: {DATA_DIR}")
    log("=" * 60)
    
    # Check if it's a weekday
    if datetime.now().weekday() >= 5:
        log("Not a weekday. Exiting.")
        return
    
    # Check if within market hours
    if not is_market_hours():
        log("Outside market hours (10:00 AM - 3:30 PM EST). Exiting.")
        return
    
    # Fetch and save options data
    try:
        df = fetch_options_with_greeks(SYMBOL)
        
        if not df.empty:
            success = save_snapshot(df)
            if success:
                log("Snapshot completed successfully")
            else:
                log("ERROR: Failed to save snapshot")
        else:
            log("ERROR: No options data retrieved")
            
    except Exception as e:
        log(f"ERROR: Collection failed: {e}")
    
    log("=" * 60)

if __name__ == '__main__':
    main()
