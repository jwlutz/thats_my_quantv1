#!/usr/bin/env python3
"""
SPY Tick Data Collector using TWS API (Interactive Brokers)

Streams true tick-by-tick trade data for SPY during market hours.
This replaces the Finnhub polling approach with real streaming ticks.

Requirements:
    pip install ibapi

Setup:
    1. Open TWS (Trader Workstation) or IB Gateway
    2. Enable API access: Configure > API > Settings
       - Check "Enable ActiveX and Socket Clients"
       - Socket port: 7497 (paper) or 7496 (live)
       - Check "Allow connections from localhost only"
    3. Run this script while TWS/Gateway is open

Usage:
    python collect_spy_ticks_tws.py                    # Default settings
    python collect_spy_ticks_tws.py --port 7496        # Live trading port
    python collect_spy_ticks_tws.py --symbols SPY QQQ  # Multiple symbols
    python collect_spy_ticks_tws.py --include-bidask    # Also collect bid/ask quotes
"""

import argparse
import csv
import os
import signal
import sys
import threading
import time
from datetime import datetime, date, time as dt_time
from pathlib import Path

from ibapi.client import EClient
from ibapi.wrapper import EWrapper
from ibapi.contract import Contract
from ibapi.common import TickerId


# =============================================================================
# CONFIGURATION
# =============================================================================

# TWS Connection
TWS_HOST = '127.0.0.1'
TWS_PORT = 7497          # 7497 = paper trading, 7496 = live
CLIENT_ID = 10            # Unique client ID (avoid conflicts with other connections)

# Data directory — same structure as your existing collectors
DATA_DIR = Path('/Users/nate/SPY_data/ticks')

# Market hours (Pacific Time)
MARKET_OPEN_PT = dt_time(6, 30)    # 9:30 AM ET
MARKET_CLOSE_PT = dt_time(13, 0)   # 4:00 PM ET

# Log file
LOG_FILE = Path('/Users/nate/spy_tick_collector.log')

# How often to flush data to disk (seconds)
FLUSH_INTERVAL = 30

# How often to print status to console (seconds)
STATUS_INTERVAL = 10


# =============================================================================
# LOGGING
# =============================================================================

def log(message):
    """Log message to both console and file."""
    timestamp = datetime.now().strftime('%Y-%m-%d %H:%M:%S.%f')[:-3]
    log_message = f"[{timestamp}] {message}"
    print(log_message)
    try:
        with open(LOG_FILE, 'a') as f:
            f.write(log_message + '\n')
    except Exception:
        pass


# =============================================================================
# TWS TICK COLLECTOR
# =============================================================================

class TickCollector(EWrapper, EClient):
    """
    Streams tick-by-tick data from TWS and writes to CSV files.
    
    Two data streams per symbol:
    - Trades (AllLast): every trade print with price, size, exchange
    - BidAsk (optional): every bid/ask quote update
    """

    def __init__(self, symbols, data_dir, include_bidask=False):
        EClient.__init__(self, self)
        EWrapper.__init__(self)
        
        self.symbols = [s.upper() for s in symbols]
        self.data_dir = Path(data_dir)
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self.include_bidask = include_bidask
        
        # Request ID tracking
        self.next_req_id = 1000
        self.req_id_map = {}  # req_id -> (symbol, type)
        
        # Data buffers (flush periodically to reduce I/O)
        self.trade_buffers = {}   # symbol -> list of trade rows
        self.quote_buffers = {}   # symbol -> list of quote rows
        self.buffer_lock = threading.Lock()
        
        # CSV writers
        self.trade_files = {}     # symbol -> (file_handle, csv_writer)
        self.quote_files = {}     # symbol -> (file_handle, csv_writer)
        
        # Counters
        self.trade_counts = {}
        self.quote_counts = {}
        self.error_count = 0
        
        # State
        self.connected = False
        self.running = True
        self.connection_event = threading.Event()
        
        for sym in self.symbols:
            self.trade_buffers[sym] = []
            self.quote_buffers[sym] = []
            self.trade_counts[sym] = 0
            self.quote_counts[sym] = 0

    # -----------------------------------------------------------------
    # EWrapper callbacks
    # -----------------------------------------------------------------

    def connectAck(self):
        """Called when connection is acknowledged."""
        log("✓ Connection acknowledged by TWS")

    def nextValidId(self, orderId: int):
        """Called when TWS is ready. This is our 'connected' signal."""
        self.next_req_id = orderId
        self.connected = True
        self.connection_event.set()
        log(f"✓ Connected to TWS (next valid ID: {orderId})")

    def error(self, reqId: TickerId, errorCode: int, errorString: str,
              advancedOrderRejectJson=""):
        """Handle errors from TWS."""
        # Filter out non-critical messages
        # 2104/2106/2158 = market data farm connection messages (informational)
        # 2103/2105/2157 = market data farm disconnected (will auto-reconnect)
        # 10167 = delayed market data (informational)
        informational_codes = {2104, 2106, 2158, 2103, 2105, 2157, 10167}
        
        if errorCode in informational_codes:
            log(f"  [INFO {errorCode}] {errorString}")
        elif errorCode == 10197:
            # No market data during market hours — possible permissions issue
            log(f"  ⚠ [WARN {errorCode}] {errorString}")
            log(f"    Check: Do you have market data permissions for this symbol?")
        elif errorCode == 504:
            log(f"  ✗ [ERROR {errorCode}] Not connected to TWS/Gateway")
            self.error_count += 1
        elif errorCode == 502:
            log(f"  ✗ [ERROR {errorCode}] Could not connect — is TWS/Gateway running?")
            self.error_count += 1
        else:
            log(f"  ⚠ [ERROR {errorCode}] reqId={reqId}: {errorString}")
            self.error_count += 1

    def tickByTickAllLast(self, reqId: int, tickType: int, time_val: int,
                          price: float, size: int, tickAttribLast, exchange: str,
                          specialConditions: str):
        """
        Called for every trade tick.
        
        tickType: 1 = Last, 2 = AllLast (includes outside regular hours)
        time_val: unix timestamp of the trade
        """
        if reqId not in self.req_id_map:
            return
            
        symbol, _ = self.req_id_map[reqId]
        
        trade_time = datetime.fromtimestamp(time_val)
        
        row = {
            'timestamp': trade_time.strftime('%Y-%m-%d %H:%M:%S.%f')[:-3],
            'price': price,
            'size': size,
            'exchange': exchange,
            'conditions': specialConditions or '',
        }
        
        with self.buffer_lock:
            self.trade_buffers[symbol].append(row)
            self.trade_counts[symbol] += 1

    def tickByTickBidAsk(self, reqId: int, time_val: int, bidPrice: float,
                         askPrice: float, bidSize: int, askSize: int,
                         tickAttribBidAsk):
        """Called for every bid/ask quote update."""
        if reqId not in self.req_id_map:
            return
            
        symbol, _ = self.req_id_map[reqId]
        
        quote_time = datetime.fromtimestamp(time_val)
        
        row = {
            'timestamp': quote_time.strftime('%Y-%m-%d %H:%M:%S.%f')[:-3],
            'bid': bidPrice,
            'ask': askPrice,
            'bid_size': bidSize,
            'ask_size': askSize,
            'spread': round(askPrice - bidPrice, 4),
        }
        
        with self.buffer_lock:
            self.quote_buffers[symbol].append(row)
            self.quote_counts[symbol] += 1

    def connectionClosed(self):
        """Called when connection is lost."""
        log("✗ Connection to TWS closed")
        self.connected = False

    # -----------------------------------------------------------------
    # Contract helpers
    # -----------------------------------------------------------------

    def make_stock_contract(self, symbol):
        """Create a US stock contract."""
        contract = Contract()
        contract.symbol = symbol
        contract.secType = 'STK'
        contract.exchange = 'SMART'
        contract.currency = 'USD'
        contract.primaryExchange = 'ARCA'  # SPY primary exchange
        return contract

    # -----------------------------------------------------------------
    # Data stream management
    # -----------------------------------------------------------------

    def start_tick_streams(self):
        """Subscribe to tick-by-tick data for all symbols."""
        for symbol in self.symbols:
            contract = self.make_stock_contract(symbol)
            
            # Request trade ticks (AllLast = includes pre/post market)
            trade_req_id = self.next_req_id
            self.next_req_id += 1
            self.req_id_map[trade_req_id] = (symbol, 'trade')
            
            log(f"  Subscribing to {symbol} trades (reqId={trade_req_id})")
            self.reqTickByTickData(trade_req_id, contract, "AllLast", 0, False)
            
            # Optionally request bid/ask ticks
            if self.include_bidask:
                quote_req_id = self.next_req_id
                self.next_req_id += 1
                self.req_id_map[quote_req_id] = (symbol, 'quote')
                
                log(f"  Subscribing to {symbol} bid/ask (reqId={quote_req_id})")
                self.reqTickByTickData(quote_req_id, contract, "BidAsk", 0, False)
            
            time.sleep(0.5)  # Small delay between requests

    def stop_tick_streams(self):
        """Unsubscribe from all tick data."""
        for req_id in list(self.req_id_map.keys()):
            try:
                self.cancelTickByTickData(req_id)
            except Exception:
                pass
        log("  Unsubscribed from all tick streams")

    # -----------------------------------------------------------------
    # CSV file management
    # -----------------------------------------------------------------

    def open_csv_files(self):
        """Open CSV files for today's data."""
        today_str = date.today().strftime('%Y-%m-%d')
        
        for symbol in self.symbols:
            # Trade file
            trade_path = self.data_dir / f'{symbol}_trades_{today_str}.csv'
            is_new_trade = not trade_path.exists()
            trade_fh = open(trade_path, 'a', newline='')
            trade_writer = csv.DictWriter(
                trade_fh,
                fieldnames=['timestamp', 'price', 'size', 'exchange', 'conditions']
            )
            if is_new_trade:
                trade_writer.writeheader()
            self.trade_files[symbol] = (trade_fh, trade_writer)
            log(f"  Trade file: {trade_path}")
            
            # Quote file (if collecting bid/ask)
            if self.include_bidask:
                quote_path = self.data_dir / f'{symbol}_quotes_{today_str}.csv'
                is_new_quote = not quote_path.exists()
                quote_fh = open(quote_path, 'a', newline='')
                quote_writer = csv.DictWriter(
                    quote_fh,
                    fieldnames=['timestamp', 'bid', 'ask', 'bid_size', 'ask_size', 'spread']
                )
                if is_new_quote:
                    quote_writer.writeheader()
                self.quote_files[symbol] = (quote_fh, quote_writer)
                log(f"  Quote file: {quote_path}")

    def flush_buffers(self):
        """Write buffered data to CSV files."""
        with self.buffer_lock:
            for symbol in self.symbols:
                # Flush trades
                if self.trade_buffers[symbol] and symbol in self.trade_files:
                    fh, writer = self.trade_files[symbol]
                    for row in self.trade_buffers[symbol]:
                        writer.writerow(row)
                    fh.flush()
                    self.trade_buffers[symbol] = []
                
                # Flush quotes
                if self.quote_buffers[symbol] and symbol in self.quote_files:
                    fh, writer = self.quote_files[symbol]
                    for row in self.quote_buffers[symbol]:
                        writer.writerow(row)
                    fh.flush()
                    self.quote_buffers[symbol] = []

    def close_csv_files(self):
        """Flush and close all CSV files."""
        self.flush_buffers()
        for symbol in self.symbols:
            if symbol in self.trade_files:
                self.trade_files[symbol][0].close()
            if symbol in self.quote_files:
                self.quote_files[symbol][0].close()
        log("  CSV files closed")

    # -----------------------------------------------------------------
    # Status reporting
    # -----------------------------------------------------------------

    def print_status(self):
        """Print current collection status."""
        now = datetime.now().strftime('%H:%M:%S')
        parts = []
        for symbol in self.symbols:
            t_count = self.trade_counts[symbol]
            q_count = self.quote_counts[symbol]
            if self.include_bidask:
                parts.append(f"{symbol}: {t_count:,} trades / {q_count:,} quotes")
            else:
                parts.append(f"{symbol}: {t_count:,} trades")
        
        status = " | ".join(parts)
        log(f"[{now}] {status}")


# =============================================================================
# MARKET HOURS CHECK
# =============================================================================

def is_market_hours():
    """Check if currently within market hours (Pacific Time)."""
    now = datetime.now().time()
    return MARKET_OPEN_PT <= now <= MARKET_CLOSE_PT

def is_weekday():
    """Check if today is a weekday."""
    return datetime.now().weekday() < 5


# =============================================================================
# MAIN COLLECTION LOOP
# =============================================================================

def run_collector(symbols, port, include_bidask, data_dir, client_id=None):
    """Main entry point for the tick collector."""
    
    if client_id is None:
        client_id = CLIENT_ID
    
    log("=" * 80)
    log("SPY Tick Data Collector (TWS API)")
    log("=" * 80)
    log(f"Symbols:      {', '.join(symbols)}")
    log(f"TWS Port:     {port}")
    log(f"Bid/Ask:      {'Yes' if include_bidask else 'No (trades only)'}")
    log(f"Data Dir:     {data_dir}")
    log(f"Market Hours: {MARKET_OPEN_PT} - {MARKET_CLOSE_PT} PT")
    log(f"Flush Every:  {FLUSH_INTERVAL}s")
    log("=" * 80)
    
    # Check if it's a weekday
    if not is_weekday():
        log("⚠ Today is a weekend — markets are closed")
        log("  Exiting. Schedule this to run on weekdays only.")
        return
    
    # Wait for market hours if needed
    if not is_market_hours():
        now = datetime.now().time()
        if now < MARKET_OPEN_PT:
            log(f"⏳ Market hasn't opened yet (current: {now.strftime('%H:%M')} PT)")
            log(f"   Waiting for market open at {MARKET_OPEN_PT.strftime('%H:%M')} PT...")
            while not is_market_hours():
                time.sleep(30)
        else:
            log(f"⚠ Market is closed for today (closes at {MARKET_CLOSE_PT.strftime('%H:%M')} PT)")
            return
    
    # Create collector
    collector = TickCollector(symbols, data_dir, include_bidask)
    
    # Handle Ctrl+C gracefully
    def signal_handler(sig, frame):
        log("\n⚠ Shutdown signal received (Ctrl+C)")
        collector.running = False
    
    signal.signal(signal.SIGINT, signal_handler)
    signal.signal(signal.SIGTERM, signal_handler)
    
    # Connect to TWS
    log("\n🔌 Connecting to TWS...")
    try:
        collector.connect(TWS_HOST, port, client_id)
    except Exception as e:
        log(f"✗ Failed to connect to TWS at {TWS_HOST}:{port}")
        log(f"  Error: {e}")
        log(f"\n  Make sure TWS or IB Gateway is running and API is enabled:")
        log(f"  TWS: Configure > API > Settings > Enable ActiveX and Socket Clients")
        log(f"  Port should be {port}")
        return
    
    # Start the message processing thread
    api_thread = threading.Thread(target=collector.run, daemon=True)
    api_thread.start()
    
    # Wait for connection
    log("  Waiting for TWS to respond...")
    if not collector.connection_event.wait(timeout=15):
        log("✗ Timed out waiting for TWS connection")
        log("  Check that TWS is running and API is enabled")
        collector.disconnect()
        return
    
    # Open CSV files
    log("\n📁 Opening CSV files...")
    collector.open_csv_files()
    
    # Start streaming
    log("\n📡 Starting tick streams...")
    collector.start_tick_streams()
    
    log("\n🟢 Collection active — streaming ticks")
    log("   Press Ctrl+C to stop\n")
    
    # Main loop: flush data and print status periodically
    last_flush = time.time()
    last_status = time.time()
    
    try:
        while collector.running and collector.connected and is_market_hours():
            time.sleep(1)
            
            now = time.time()
            
            # Flush buffers to disk
            if now - last_flush >= FLUSH_INTERVAL:
                collector.flush_buffers()
                last_flush = now
            
            # Print status
            if now - last_status >= STATUS_INTERVAL:
                collector.print_status()
                last_status = now
            
            # Check for too many errors
            if collector.error_count > 20:
                log("✗ Too many errors — stopping collection")
                break
    
    except Exception as e:
        log(f"✗ Unexpected error in main loop: {e}")
    
    finally:
        # Cleanup
        log("\n🔴 Stopping collection...")
        collector.stop_tick_streams()
        collector.close_csv_files()
        
        # Print final summary
        log("\n" + "=" * 80)
        log("COLLECTION SUMMARY")
        log("=" * 80)
        for symbol in symbols:
            t_count = collector.trade_counts[symbol]
            q_count = collector.quote_counts[symbol]
            log(f"  {symbol}: {t_count:,} trades collected", )
            if include_bidask:
                log(f"  {symbol}: {q_count:,} bid/ask quotes collected")
            
            # Estimate file size
            trade_path = data_dir / f'{symbol}_trades_{date.today().strftime("%Y-%m-%d")}.csv'
            if trade_path.exists():
                size_mb = trade_path.stat().st_size / (1024 * 1024)
                log(f"  {symbol}: Trade file size: {size_mb:.1f} MB")
        log("=" * 80)
        
        # Disconnect from TWS
        try:
            collector.disconnect()
        except Exception:
            pass
        
        log("✓ Collector shut down cleanly")


# =============================================================================
# CLI
# =============================================================================

def main():
    parser = argparse.ArgumentParser(
        description='Collect tick-by-tick data from Interactive Brokers TWS API',
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Examples:
  python collect_spy_ticks_tws.py                         # SPY trades only
  python collect_spy_ticks_tws.py --include-bidask        # SPY trades + bid/ask
  python collect_spy_ticks_tws.py --symbols SPY QQQ AAPL  # Multiple symbols
  python collect_spy_ticks_tws.py --port 7496             # Live account
  python collect_spy_ticks_tws.py --data-dir /tmp/ticks   # Custom output dir

Prerequisites:
  1. pip install ibapi
  2. TWS or IB Gateway must be running
  3. API enabled in TWS: Configure > API > Settings
  4. Free IBKR account gets non-consolidated SPY data (Cboe One + IEX)
        """
    )
    
    parser.add_argument(
        '--symbols', nargs='+', default=['SPY'],
        help='Symbols to collect (default: SPY)'
    )
    parser.add_argument(
        '--port', type=int, default=TWS_PORT,
        help=f'TWS API port (default: {TWS_PORT}, live: 7496)'
    )
    parser.add_argument(
        '--include-bidask', action='store_true',
        help='Also collect bid/ask quote updates (doubles data volume)'
    )
    parser.add_argument(
        '--data-dir', type=str, default=str(DATA_DIR),
        help=f'Directory to save CSV files (default: {DATA_DIR})'
    )
    parser.add_argument(
        '--client-id', type=int, default=CLIENT_ID,
        help=f'TWS client ID (default: {CLIENT_ID})'
    )
    
    args = parser.parse_args()
    
    data_dir = Path(args.data_dir)
    data_dir.mkdir(parents=True, exist_ok=True)
    
    run_collector(
        symbols=args.symbols,
        port=args.port,
        include_bidask=args.include_bidask,
        data_dir=data_dir,
        client_id=args.client_id,
    )


if __name__ == '__main__':
    main()
