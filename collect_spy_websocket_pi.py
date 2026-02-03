#!/home/pi/quant_collector/venv/bin/python3
"""
SPY WebSocket Data Collector - Raspberry Pi Version

Collects real-time SPY tick data via Finnhub WebSocket during market hours.
Aggregates ticks to 1-second OHLCV bars and saves to CSV.

This replaces the polling-based collector that was getting stale cached quotes.
WebSocket provides real tick-by-tick trade data with no rate limit issues.
"""

import websocket
import json
import time
from datetime import datetime, time as dt_time
import pandas as pd
import os
from pathlib import Path
from collections import defaultdict
import threading

# =============================================================================
# CONFIGURATION
# =============================================================================

# Get API key from environment variable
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

# Log file
LOG_FILE = Path.home() / 'quant_collector' / 'spy_websocket.log'

# Tick buffer - stores all ticks for current second
tick_buffer = defaultdict(list)
tick_lock = threading.Lock()

# Stats
stats = {
    'ticks_received': 0,
    'bars_created': 0,
    'last_price': None,
    'connection_time': None
}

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

def aggregate_ticks_to_bars():
    """
    Aggregate tick buffer to 1-second OHLCV bars and save.
    Runs every second in a separate thread.
    """
    global tick_buffer, stats
    
    date_str = datetime.now().strftime('%Y-%m-%d')
    filepath = DATA_DIR / f'spy_1sec_{date_str}.csv'
    
    while is_market_hours():
        time.sleep(1)  # Wait 1 second
        
        # Get current second (previous second's data)
        current_time = datetime.now()
        prev_second = current_time.replace(microsecond=0) - pd.Timedelta(seconds=1)
        second_key = prev_second.strftime('%Y-%m-%d %H:%M:%S')
        
        with tick_lock:
            if second_key in tick_buffer and tick_buffer[second_key]:
                ticks = tick_buffer[second_key]
                
                # Create OHLCV bar from ticks
                prices = [t['price'] for t in ticks]
                volumes = [t['volume'] for t in ticks]
                
                bar = {
                    'timestamp': second_key,
                    'open': prices[0],
                    'high': max(prices),
                    'low': min(prices),
                    'close': prices[-1],
                    'volume': sum(volumes),
                    'num_trades': len(ticks)
                }
                
                # Save to CSV
                df = pd.DataFrame([bar])
                if filepath.exists():
                    df.to_csv(filepath, mode='a', header=False, index=False)
                else:
                    df.to_csv(filepath, index=False)
                
                stats['bars_created'] += 1
                
                # Log progress every 60 bars (1 minute)
                if stats['bars_created'] % 60 == 0:
                    log(f"Processed {stats['bars_created']} bars | "
                        f"Total ticks: {stats['ticks_received']} | "
                        f"Last price: ${bar['close']:.2f}")
                
                # Clear processed ticks
                del tick_buffer[second_key]

def on_message(ws, message):
    """Handle incoming WebSocket messages."""
    global stats
    
    try:
        data = json.loads(message)
        
        # Handle trade data
        if data.get('type') == 'trade':
            for trade in data.get('data', []):
                # Extract trade info
                price = trade['p']
                volume = trade['v']
                timestamp_ms = trade['t']
                
                # Convert to datetime
                dt = datetime.fromtimestamp(timestamp_ms / 1000.0)
                second_key = dt.strftime('%Y-%m-%d %H:%M:%S')
                
                # Add to buffer
                with tick_lock:
                    tick_buffer[second_key].append({
                        'price': price,
                        'volume': volume,
                        'timestamp_ms': timestamp_ms
                    })
                
                stats['ticks_received'] += 1
                stats['last_price'] = price
                
    except Exception as e:
        log(f"ERROR processing message: {e}")

def on_error(ws, error):
    """Handle WebSocket errors."""
    log(f"WebSocket ERROR: {error}")

def on_close(ws, close_status_code, close_msg):
    """Handle WebSocket close."""
    log(f"WebSocket CLOSED: {close_status_code} - {close_msg}")
    log(f"Final stats: {stats['bars_created']} bars created, "
        f"{stats['ticks_received']} ticks received")

def on_open(ws):
    """Handle WebSocket open - subscribe to SPY."""
    log("WebSocket connection OPENED")
    stats['connection_time'] = datetime.now()
    
    # Subscribe to SPY trades
    ws.send(json.dumps({'type': 'subscribe', 'symbol': 'SPY'}))
    log("Subscribed to SPY trades")

# =============================================================================
# MAIN
# =============================================================================

def main():
    """Main entry point."""
    
    log("=" * 60)
    log("SPY WebSocket Collector Started (Raspberry Pi)")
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
    
    # Start aggregation thread
    log("Starting tick aggregation thread...")
    agg_thread = threading.Thread(target=aggregate_ticks_to_bars, daemon=True)
    agg_thread.start()
    
    # Connect to WebSocket
    ws_url = f"wss://ws.finnhub.io?token={FINNHUB_API_KEY}"
    
    log(f"Connecting to Finnhub WebSocket...")
    
    ws = websocket.WebSocketApp(
        ws_url,
        on_message=on_message,
        on_error=on_error,
        on_close=on_close,
        on_open=on_open
    )
    
    # Run WebSocket (blocks until closed or market closes)
    try:
        ws.run_forever()
    except KeyboardInterrupt:
        log("Interrupted by user. Closing connection...")
        ws.close()
    except Exception as e:
        log(f"ERROR in WebSocket loop: {e}")
    
    # Wait for aggregation thread to finish current work
    time.sleep(2)
    
    log("=" * 60)
    log("Collection ended")
    log(f"Total bars created: {stats['bars_created']}")
    log(f"Total ticks received: {stats['ticks_received']}")
    log("=" * 60)

if __name__ == '__main__':
    main()
