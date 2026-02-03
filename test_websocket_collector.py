#!/usr/bin/env python3
"""
SPY WebSocket Data Collector - Local Test Version

Test the WebSocket collector locally before deploying to Raspberry Pi.
This version runs for 2 minutes then stops automatically.
"""

import websocket
import json
import time
from datetime import datetime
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
    print("ERROR: FINNHUB_API_KEY not set.")
    print("Run: export FINNHUB_API_KEY='your_key'")
    exit(1)

# Data directory (local path)
DATA_DIR = Path.home() / 'SPY_data' / '1sec_websocket'
DATA_DIR.mkdir(parents=True, exist_ok=True)

# Test duration (2 minutes)
TEST_DURATION = 120

# Tick buffer
tick_buffer = defaultdict(list)
tick_lock = threading.Lock()

# Stats
stats = {
    'ticks_received': 0,
    'bars_created': 0,
    'last_price': None,
    'start_time': None
}

# Control flag
should_stop = False

# =============================================================================
# FUNCTIONS
# =============================================================================

def aggregate_ticks_to_bars():
    """Aggregate tick buffer to 1-second OHLCV bars and save."""
    global tick_buffer, stats, should_stop
    
    date_str = datetime.now().strftime('%Y-%m-%d')
    filepath = DATA_DIR / f'spy_1sec_websocket_test_{date_str}.csv'
    
    print(f"\n💾 Saving data to: {filepath}\n")
    
    while not should_stop:
        time.sleep(1)
        
        current_time = datetime.now()
        prev_second = current_time.replace(microsecond=0) - pd.Timedelta(seconds=1)
        second_key = prev_second.strftime('%Y-%m-%d %H:%M:%S')
        
        with tick_lock:
            if second_key in tick_buffer and tick_buffer[second_key]:
                ticks = tick_buffer[second_key]
                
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
                
                df = pd.DataFrame([bar])
                if filepath.exists():
                    df.to_csv(filepath, mode='a', header=False, index=False)
                else:
                    df.to_csv(filepath, index=False)
                
                stats['bars_created'] += 1
                
                print(f"📊 Bar {stats['bars_created']:3d} | "
                      f"Time: {second_key.split()[1]} | "
                      f"Price: ${bar['close']:7.2f} | "
                      f"Ticks: {len(ticks):3d} | "
                      f"Volume: {bar['volume']:6.0f}")
                
                del tick_buffer[second_key]

def on_message(ws, message):
    """Handle incoming WebSocket messages."""
    global stats
    
    try:
        data = json.loads(message)
        
        if data.get('type') == 'trade':
            for trade in data.get('data', []):
                price = trade['p']
                volume = trade['v']
                timestamp_ms = trade['t']
                
                dt = datetime.fromtimestamp(timestamp_ms / 1000.0)
                second_key = dt.strftime('%Y-%m-%d %H:%M:%S')
                
                with tick_lock:
                    tick_buffer[second_key].append({
                        'price': price,
                        'volume': volume,
                        'timestamp_ms': timestamp_ms
                    })
                
                stats['ticks_received'] += 1
                stats['last_price'] = price
                
                # Show first few ticks
                if stats['ticks_received'] <= 5:
                    print(f"  ✓ Tick #{stats['ticks_received']}: ${price:.2f} @ {dt.strftime('%H:%M:%S.%f')[:-3]} (vol: {volume})")
                
    except Exception as e:
        print(f"❌ ERROR processing message: {e}")

def on_error(ws, error):
    """Handle WebSocket errors."""
    print(f"❌ WebSocket ERROR: {error}")

def on_close(ws, close_status_code, close_msg):
    """Handle WebSocket close."""
    print(f"\n🔌 WebSocket CLOSED: {close_status_code} - {close_msg}")

def on_open(ws):
    """Handle WebSocket open - subscribe to SPY."""
    print("✅ WebSocket connection OPENED")
    stats['start_time'] = datetime.now()
    
    ws.send(json.dumps({'type': 'subscribe', 'symbol': 'SPY'}))
    print("📡 Subscribed to SPY trades")
    print("\n" + "="*70)
    print("Receiving live tick data... (will run for 2 minutes)")
    print("="*70 + "\n")

def stop_after_duration(ws, duration):
    """Stop WebSocket after specified duration."""
    global should_stop
    time.sleep(duration)
    print(f"\n⏰ Test duration ({duration}s) reached. Stopping...")
    should_stop = True
    ws.close()

# =============================================================================
# MAIN
# =============================================================================

def main():
    """Main entry point."""
    
    print("\n" + "="*70)
    print("🚀 SPY WebSocket Collector - TEST MODE")
    print("="*70)
    print(f"📁 Data directory: {DATA_DIR}")
    print(f"⏱️  Test duration: {TEST_DURATION} seconds (2 minutes)")
    print(f"🔑 API Key: {'*' * (len(FINNHUB_API_KEY) - 4) + FINNHUB_API_KEY[-4:]}")
    print("="*70 + "\n")
    
    # Install websocket-client if not available
    try:
        import websocket
    except ImportError:
        print("❌ websocket-client not installed!")
        print("Run: pip install websocket-client")
        return
    
    # Start aggregation thread
    print("🔧 Starting tick aggregation thread...")
    agg_thread = threading.Thread(target=aggregate_ticks_to_bars, daemon=True)
    agg_thread.start()
    
    # Connect to WebSocket
    ws_url = f"wss://ws.finnhub.io?token={FINNHUB_API_KEY}"
    
    print("🔌 Connecting to Finnhub WebSocket...\n")
    
    ws = websocket.WebSocketApp(
        ws_url,
        on_message=on_message,
        on_error=on_error,
        on_close=on_close,
        on_open=on_open
    )
    
    # Start timer to stop after test duration
    timer_thread = threading.Thread(target=stop_after_duration, args=(ws, TEST_DURATION), daemon=True)
    timer_thread.start()
    
    # Run WebSocket
    try:
        ws.run_forever()
    except KeyboardInterrupt:
        print("\n\n⚠️  Interrupted by user. Closing connection...")
        ws.close()
    except Exception as e:
        print(f"\n❌ ERROR in WebSocket loop: {e}")
    
    # Wait for aggregation to finish
    time.sleep(2)
    
    # Print summary
    print("\n" + "="*70)
    print("📊 COLLECTION SUMMARY")
    print("="*70)
    print(f"✅ Bars created: {stats['bars_created']}")
    print(f"✅ Ticks received: {stats['ticks_received']}")
    if stats['bars_created'] > 0:
        print(f"✅ Avg ticks per bar: {stats['ticks_received'] / stats['bars_created']:.1f}")
    if stats['last_price']:
        print(f"✅ Last price: ${stats['last_price']:.2f}")
    
    elapsed = (datetime.now() - stats['start_time']).total_seconds() if stats['start_time'] else 0
    print(f"✅ Duration: {elapsed:.1f} seconds")
    print("="*70 + "\n")
    
    # Show sample of data
    date_str = datetime.now().strftime('%Y-%m-%d')
    filepath = DATA_DIR / f'spy_1sec_websocket_test_{date_str}.csv'
    if filepath.exists():
        df = pd.read_csv(filepath)
        print(f"📄 Sample of collected data ({len(df)} rows):\n")
        print(df.head(10))
        print("\n✅ Data saved successfully!")

if __name__ == '__main__':
    main()
