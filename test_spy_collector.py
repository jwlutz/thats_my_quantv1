#!/opt/miniconda3/bin/python
"""
TEST VERSION - SPY 1-Second Data Collector

This version runs ANYTIME (not just market hours) for testing purposes.
Use this to verify your API key works and data is being collected correctly.
"""

import finnhub
import time
from datetime import datetime
import pandas as pd
import os
from pathlib import Path

# =============================================================================
# CONFIGURATION
# =============================================================================

# Get API key from environment or set it here
FINNHUB_API_KEY = os.environ.get('FINNHUB_API_KEY', 'YOUR_API_KEY_HERE')

# Data directory
DATA_DIR = Path('/Users/nate/SPY_data/1sec_test')
DATA_DIR.mkdir(parents=True, exist_ok=True)

# Test duration (seconds)
TEST_DURATION = 30  # Collect for 30 seconds

# Collection interval (seconds)
INTERVAL = 1

# =============================================================================
# MAIN
# =============================================================================

print("="*80)
print("SPY 1-Second Data Collector - TEST MODE")
print("="*80)
print(f"API Key: {'***' + FINNHUB_API_KEY[-4:] if len(FINNHUB_API_KEY) > 4 else 'NOT SET'}")
print(f"Test Duration: {TEST_DURATION} seconds")
print(f"Data will be saved to: {DATA_DIR}")
print("="*80)

# Check if API key is set
if FINNHUB_API_KEY == 'YOUR_API_KEY_HERE':
    print("\n❌ ERROR: Finnhub API key not set!")
    print("\nPlease set your API key:")
    print("  export FINNHUB_API_KEY='your_key_here'")
    print("\nOr edit line 17 of this script.")
    print("\nGet free API key from: https://finnhub.io/register")
    exit(1)

# Initialize Finnhub client
try:
    finnhub_client = finnhub.Client(api_key=FINNHUB_API_KEY)
    print("\n✓ Finnhub client initialized")
except Exception as e:
    print(f"\n❌ ERROR: Failed to initialize Finnhub client: {e}")
    print("   Please check your API key at https://finnhub.io/dashboard")
    exit(1)

# Test API connection
print("✓ Testing API connection...")
try:
    test_quote = finnhub_client.quote('SPY')
    print(f"✓ API is working! Current SPY price: ${test_quote['c']:.2f}")
except Exception as e:
    print(f"\n❌ ERROR: API test failed: {e}")
    print("   Check your API key and internet connection")
    exit(1)

print(f"\n🟢 Starting {TEST_DURATION}-second test collection")
print("   (This works even outside market hours)\n")

data_points = []
start_time = time.time()

try:
    while time.time() - start_time < TEST_DURATION:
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
            
            # Display
            elapsed = int(time.time() - start_time)
            remaining = TEST_DURATION - elapsed
            print(f"[{elapsed:2d}s] SPY: ${current_price:.2f} | "
                  f"Change: {data_point['change']:+.2f} ({data_point['change_pct']:+.2f}%) | "
                  f"{remaining}s remaining")
            
            # Wait for next interval
            time.sleep(INTERVAL)
            
        except Exception as e:
            print(f"⚠ Error: {e}")
            time.sleep(1)

except KeyboardInterrupt:
    print("\n\n⚠ Test stopped by user (Ctrl+C)")

# Save data
if data_points:
    output_file = DATA_DIR / f'spy_1sec_test_{datetime.now().strftime("%Y%m%d_%H%M%S")}.csv'
    df = pd.DataFrame(data_points)
    df.to_csv(output_file, index=False)
    
    print("\n" + "="*80)
    print("✅ TEST COMPLETE!")
    print("="*80)
    print(f"Collected: {len(data_points)} data points")
    print(f"Saved to: {output_file}")
    print(f"\nFirst 5 rows:")
    print(df.head())
    print(f"\nFile size: {output_file.stat().st_size:,} bytes")
    print("="*80)
    print("\n✅ Your setup is working correctly!")
    print("   The main collector (collect_spy_1sec.py) will run automatically")
    print("   during market hours (6:30 AM - 1:00 PM PT).")
else:
    print("\n⚠ No data points collected")
