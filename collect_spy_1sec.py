#!/opt/miniconda3/bin/python
"""
SPY 1-Second Data Collector using Finnhub API

Collects SPY price data every second during market hours (6:30 AM - 1:00 PM PT)
and saves to CSV file organized by date.

Setup:
1. Get free API key from https://finnhub.io/register
2. Set FINNHUB_API_KEY environment variable or edit line 21
3. Run manually or via launchd during market hours
"""

import finnhub
import time
from datetime import datetime, time as dt_time
import pandas as pd
import os
from pathlib import Path

# =============================================================================
# CONFIGURATION
# =============================================================================

# Get API key from environment or set it here
FINNHUB_API_KEY = os.environ.get('FINNHUB_API_KEY', 'YOUR_API_KEY_HERE')

# Data directory
DATA_DIR = Path('/Users/nate/SPY_data/1sec')
DATA_DIR.mkdir(parents=True, exist_ok=True)

# Market hours (PT)
MARKET_OPEN = dt_time(6, 30)   # 9:30 AM ET
MARKET_CLOSE = dt_time(13, 0)  # 4:00 PM ET

# Collection interval (seconds)
INTERVAL = 1

# Log file
LOG_FILE = Path('/Users/nate/spy_1sec_collector.log')

# =============================================================================
# FUNCTIONS
# =============================================================================

def log(message):
    """Log message to both console and file."""
    timestamp = datetime.now().strftime('%Y-%m-%d %H:%M:%S')
    log_message = f"[{timestamp}] {message}"
    print(log_message)
    
    with open(LOG_FILE, 'a') as f:
        f.write(log_message + '\n')

def is_market_hours():
    """Check if currently within market hours (PT)."""
    now = datetime.now().time()
    return MARKET_OPEN <= now <= MARKET_CLOSE

def get_output_file():
    """Get output CSV file path for today."""
    today = datetime.now().strftime('%Y-%m-%d')
    return DATA_DIR / f'spy_1sec_{today}.csv'

def collect_data():
    """Main data collection loop."""
    log("="*80)
    log("SPY 1-Second Data Collector Starting")
    log("="*80)
    log(f"API Key: {'***' + FINNHUB_API_KEY[-4:] if len(FINNHUB_API_KEY) > 4 else 'NOT SET'}")
    log(f"Data Directory: {DATA_DIR}")
    log(f"Market Hours: {MARKET_OPEN} - {MARKET_CLOSE} PT")
    log(f"Collection Interval: {INTERVAL} second(s)")
    log("="*80)
    
    # Initialize Finnhub client
    try:
        finnhub_client = finnhub.Client(api_key=FINNHUB_API_KEY)
        log("✓ Finnhub client initialized")
    except Exception as e:
        log(f"✗ ERROR: Failed to initialize Finnhub client: {e}")
        log("   Please check your API key at https://finnhub.io/dashboard")
        return
    
    # Check if we're in market hours
    if not is_market_hours():
        log(f"⚠ Outside market hours ({MARKET_OPEN} - {MARKET_CLOSE} PT)")
        log("  Collection will start when market opens")
        
        # Wait until market opens (if running early)
        while not is_market_hours():
            time.sleep(60)  # Check every minute
    
    log("\n🟢 Market is open - Starting data collection")
    log("   Press Ctrl+C to stop\n")
    
    data_points = []
    last_price = None
    error_count = 0
    max_errors = 10
    
    try:
        while is_market_hours():
            try:
                # Get quote
                quote = finnhub_client.quote('SPY')
                current_time = datetime.now()
                current_price = quote['c']  # Current price
                
                # Store data point
                data_point = {
                    'timestamp': current_time,
                    'price': current_price,
                    'open': quote['o'],
                    'high': quote['h'],
                    'low': quote['l'],
                    'prev_close': quote['pc'],
                    'change': current_price - quote['pc'] if quote['pc'] else 0,
                    'change_pct': ((current_price - quote['pc']) / quote['pc'] * 100) if quote['pc'] else 0
                }
                
                data_points.append(data_point)
                
                # Log every 10 seconds
                if len(data_points) % 10 == 0:
                    change_str = f"{data_point['change']:+.2f}" if last_price else "+0.00"
                    log(f"[{len(data_points):,} points] {current_time.strftime('%H:%M:%S')} | "
                        f"SPY: ${current_price:.2f} ({change_str}, {data_point['change_pct']:+.2f}%)")
                
                last_price = current_price
                error_count = 0  # Reset error count on success
                
                # Save every 100 points
                if len(data_points) % 100 == 0:
                    save_data(data_points)
                
                # Wait for next interval
                time.sleep(INTERVAL)
                
            except Exception as e:
                error_count += 1
                log(f"⚠ Error collecting data ({error_count}/{max_errors}): {e}")
                
                if error_count >= max_errors:
                    log(f"✗ Too many errors ({max_errors}). Stopping collection.")
                    break
                
                time.sleep(5)  # Wait before retry
        
        # Market closed
        log("\n🔴 Market closed - Stopping collection")
        
    except KeyboardInterrupt:
        log("\n⚠ Collection stopped by user (Ctrl+C)")
    
    finally:
        # Save final data
        if data_points:
            save_data(data_points)
            log(f"\n✓ Collection complete: {len(data_points):,} data points collected")
        else:
            log("\n⚠ No data points collected")

def save_data(data_points):
    """Save data points to CSV file."""
    if not data_points:
        return
    
    output_file = get_output_file()
    
    try:
        df = pd.DataFrame(data_points)
        
        # If file exists, append; otherwise create new
        if output_file.exists():
            df.to_csv(output_file, mode='a', header=False, index=False)
        else:
            df.to_csv(output_file, index=False)
        
        log(f"   Saved {len(data_points)} points to {output_file.name}")
        
    except Exception as e:
        log(f"✗ ERROR saving data: {e}")

# =============================================================================
# MAIN
# =============================================================================

if __name__ == '__main__':
    # Check if API key is set
    if FINNHUB_API_KEY == 'YOUR_API_KEY_HERE':
        print("\n" + "="*80)
        print("ERROR: Finnhub API key not set!")
        print("="*80)
        print("\nPlease do one of the following:")
        print("\n1. Set environment variable:")
        print("   export FINNHUB_API_KEY='your_key_here'")
        print("\n2. Edit this file and replace 'YOUR_API_KEY_HERE' with your key")
        print("\n3. Get free API key from: https://finnhub.io/register")
        print("="*80 + "\n")
        exit(1)
    
    collect_data()
