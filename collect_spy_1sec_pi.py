#!/home/pi/quant_collector/venv/bin/python3
"""
SPY 1-Second Data Collector - Raspberry Pi Version

Collects SPY price data every second during market hours (6:30 AM - 1:00 PM PT)
and saves to CSV file organized by date.

Adapted for Raspberry Pi with:
- Virtual environment Python path
- Raspberry Pi directory structure
- Enhanced error handling for reliability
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

# Get API key from environment variable (set in ~/.bashrc)
FINNHUB_API_KEY = os.environ.get('FINNHUB_API_KEY', '')
if not FINNHUB_API_KEY:
    print("ERROR: FINNHUB_API_KEY not set. Add to ~/.bashrc: export FINNHUB_API_KEY='your_key'")
    exit(1)

# Data directory (Raspberry Pi path)
DATA_DIR = Path.home() / 'quant_collector' / 'data' / 'spy_1sec'
DATA_DIR.mkdir(parents=True, exist_ok=True)

# Market hours (PT)
MARKET_OPEN = dt_time(6, 30)   # 9:30 AM ET
MARKET_CLOSE = dt_time(13, 0)  # 4:00 PM ET

# Collection interval (seconds)
INTERVAL = 1

# Log file
LOG_FILE = Path.home() / 'quant_collector' / 'spy_collector.log'

# Error handling
MAX_ERRORS = 10
ERROR_SLEEP = 5  # seconds to wait after error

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
    except Exception as e:
        print(f"Warning: Could not write to log file: {e}")

def is_market_hours():
    """Check if current time is within market hours (PT)."""
    now = datetime.now().time()
    return MARKET_OPEN <= now <= MARKET_CLOSE

def is_weekday():
    """Check if today is a weekday (Mon-Fri)."""
    return datetime.now().weekday() < 5

def get_spy_quote(client):
    """Fetch current SPY quote from Finnhub."""
    try:
        quote = client.quote('SPY')
        return {
            'timestamp': datetime.now(),
            'price': quote['c'],  # current price
            'change': quote['d'],  # change
            'percent_change': quote['dp'],  # percent change
            'high': quote['h'],
            'low': quote['l'],
            'open': quote['o'],
            'previous_close': quote['pc']
        }
    except Exception as e:
        raise Exception(f"Failed to fetch quote: {e}")

def save_data(df, date_str):
    """Save DataFrame to CSV file."""
    filepath = DATA_DIR / f'spy_1sec_{date_str}.csv'
    
    try:
        # If file exists, append. Otherwise create new.
        if filepath.exists():
            df.to_csv(filepath, mode='a', header=False, index=False)
        else:
            df.to_csv(filepath, index=False)
        return True
    except Exception as e:
        log(f"ERROR saving data: {e}")
        return False

# =============================================================================
# MAIN COLLECTION LOOP
# =============================================================================

def main():
    """Main collection loop."""
    
    log("=" * 60)
    log("SPY 1-Second Collector Started (Raspberry Pi)")
    log(f"Data directory: {DATA_DIR}")
    log(f"Market hours: {MARKET_OPEN} - {MARKET_CLOSE} PT")
    log("=" * 60)
    
    # Check if it's a weekday
    if not is_weekday():
        log("Not a weekday. Exiting.")
        return
    
    # Check if within market hours
    if not is_market_hours():
        log("Outside market hours. Exiting.")
        return
    
    # Initialize Finnhub client
    try:
        client = finnhub.Client(api_key=FINNHUB_API_KEY)
        log("Finnhub client initialized successfully")
    except Exception as e:
        log(f"ERROR: Failed to initialize Finnhub client: {e}")
        return
    
    # Data collection setup
    data_buffer = []
    date_str = datetime.now().strftime('%Y-%m-%d')
    error_count = 0
    last_price = None
    point_count = 0
    
    log(f"Starting collection for {date_str}")
    
    while is_market_hours() and error_count < MAX_ERRORS:
        try:
            # Fetch quote
            quote = get_spy_quote(client)
            data_buffer.append(quote)
            point_count += 1
            
            # Reset error count on success
            if error_count > 0:
                log(f"Recovered from errors (had {error_count} errors)")
                error_count = 0
            
            # Log progress every 10 points
            if point_count % 10 == 0:
                price_info = f"SPY: ${quote['price']:.2f} ({quote['change']:+.2f}, {quote['percent_change']:+.2f}%)"
                log(f"[{point_count} points] {price_info}")
            
            # Save every 100 points (roughly every 100 seconds)
            if len(data_buffer) >= 100:
                df = pd.DataFrame(data_buffer)
                if save_data(df, date_str):
                    log(f"Saved {len(data_buffer)} points to disk")
                    data_buffer = []  # Clear buffer after successful save
                else:
                    log("WARNING: Failed to save data, keeping in buffer")
            
            # Wait for next interval
            time.sleep(INTERVAL)
            
        except KeyboardInterrupt:
            log("Interrupted by user. Saving remaining data...")
            break
            
        except Exception as e:
            error_count += 1
            log(f"ERROR {error_count}/{MAX_ERRORS}: {e}")
            
            if error_count >= MAX_ERRORS:
                log("Max errors reached. Stopping collection.")
                break
            
            # Wait before retry
            time.sleep(ERROR_SLEEP)
    
    # Save any remaining data
    if data_buffer:
        df = pd.DataFrame(data_buffer)
        if save_data(df, date_str):
            log(f"Saved final {len(data_buffer)} points")
    
    # Final summary
    log("=" * 60)
    log(f"Collection ended. Total points: {point_count}")
    if not is_market_hours():
        log("Reason: Market closed")
    elif error_count >= MAX_ERRORS:
        log("Reason: Too many errors")
    log("=" * 60)

if __name__ == '__main__':
    main()
