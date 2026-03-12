#!/home/andrewcopeland/quant_collector/venv/bin/python3
"""
SPY Tick Data Collector - Raspberry Pi Version (TWS/IB Gateway API)

Replaces the Finnhub-based collectors with true tick-by-tick streaming
from Interactive Brokers via IB Gateway running locally on the Pi.

This gives you:
- Every single trade print (not 1-per-second polling)
- Bid/ask quote updates (optional)
- No rate limits, no missed data
- No dependency on Finnhub (which was spotty)

Requirements:
    pip install ibapi

Setup:
    1. Install IB Gateway (ARM64 Linux) on the Pi
    2. Configure IBC for auto-login (see IBKR_PI_DEPLOYMENT.md)
    3. This script connects to IB Gateway on localhost
"""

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

# IB Gateway connection (runs locally on the Pi)
GW_HOST = '127.0.0.1'
GW_PORT = 4002            # 4002 = IB Gateway paper, 4001 = live
CLIENT_ID = 10

# Data directory — matches existing Pi structure
DATA_DIR = Path.home() / 'quant_collector' / 'data' / 'spy_ticks'

# Log file
LOG_FILE = Path.home() / 'quant_collector' / 'spy_ticks_tws.log'

# Market hours (Pacific Time — Pi clock should be set to PT)
MARKET_OPEN_PT = dt_time(6, 30)    # 9:30 AM ET
MARKET_CLOSE_PT = dt_time(13, 0)   # 4:00 PM ET

# How often to flush data to disk (seconds)
FLUSH_INTERVAL = 30

# How often to print status to log (seconds)
STATUS_INTERVAL = 60

# Symbols to collect
SYMBOLS = ['SPY']

# Whether to also collect bid/ask quotes (doubles data volume)
INCLUDE_BIDASK = False

# Max reconnection attempts before giving up
MAX_RECONNECT_ATTEMPTS = 5
RECONNECT_DELAY = 30  # seconds between reconnect attempts


# =============================================================================
# LOGGING
# =============================================================================

def log(message):
    """Log message to both console and file."""
    timestamp = datetime.now().strftime('%Y-%m-%d %H:%M:%S.%f')[:-3]
    log_message = f"[{timestamp}] {message}"
    print(log_message, flush=True)
    try:
        with open(LOG_FILE, 'a') as f:
            f.write(log_message + '\n')
    except Exception:
        pass


# =============================================================================
# TWS TICK COLLECTOR
# =============================================================================

class TickCollector(EWrapper, EClient):
    """Streams tick-by-tick data from IB Gateway and writes to CSV files."""

    def __init__(self, symbols, data_dir, include_bidask=False):
        EClient.__init__(self, self)
        EWrapper.__init__(self)
        
        self.symbols = [s.upper() for s in symbols]
        self.data_dir = Path(data_dir)
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self.include_bidask = include_bidask
        
        # Request ID tracking
        self.next_req_id = 1000
        self.req_id_map = {}
        
        # Data buffers
        self.trade_buffers = {}
        self.quote_buffers = {}
        self.buffer_lock = threading.Lock()
        
        # CSV file handles
        self.trade_files = {}
        self.quote_files = {}
        
        # Counters
        self.trade_counts = {}
        self.quote_counts = {}
        self.error_count = 0
        
        # State
        self.connected = False
        self.running = True
        self.connection_event = threading.Event()
        self.current_date = date.today().strftime('%Y-%m-%d')
        
        for sym in self.symbols:
            self.trade_buffers[sym] = []
            self.quote_buffers[sym] = []
            self.trade_counts[sym] = 0
            self.quote_counts[sym] = 0

    # -----------------------------------------------------------------
    # EWrapper callbacks
    # -----------------------------------------------------------------

    def connectAck(self):
        log("✓ Connection acknowledged by IB Gateway")

    def nextValidId(self, orderId: int):
        self.next_req_id = orderId
        self.connected = True
        self.connection_event.set()
        log(f"✓ Connected to IB Gateway (next valid ID: {orderId})")

    def error(self, reqId: TickerId, errorCode: int, errorString: str,
              advancedOrderRejectJson=""):
        # Filter informational messages
        informational = {2104, 2106, 2158, 2103, 2105, 2157, 10167}
        if errorCode in informational:
            log(f"  [INFO {errorCode}] {errorString}")
        elif errorCode == 10197:
            log(f"  ⚠ [WARN {errorCode}] {errorString}")
        elif errorCode in (504, 502, 1100):
            log(f"  ✗ [ERROR {errorCode}] {errorString}")
            self.connected = False
            self.error_count += 1
        else:
            log(f"  ⚠ [ERROR {errorCode}] reqId={reqId}: {errorString}")
            self.error_count += 1

    def tickByTickAllLast(self, reqId, tickType, time_val, price, size,
                          tickAttribLast, exchange, specialConditions):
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

    def tickByTickBidAsk(self, reqId, time_val, bidPrice, askPrice,
                         bidSize, askSize, tickAttribBidAsk):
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
        log("✗ Connection to IB Gateway closed")
        self.connected = False

    # -----------------------------------------------------------------
    # Contract / stream management
    # -----------------------------------------------------------------

    def make_stock_contract(self, symbol):
        contract = Contract()
        contract.symbol = symbol
        contract.secType = 'STK'
        contract.exchange = 'SMART'
        contract.currency = 'USD'
        contract.primaryExchange = 'ARCA'
        return contract

    def start_tick_streams(self):
        for symbol in self.symbols:
            contract = self.make_stock_contract(symbol)
            
            trade_req_id = self.next_req_id
            self.next_req_id += 1
            self.req_id_map[trade_req_id] = (symbol, 'trade')
            log(f"  Subscribing to {symbol} trades (reqId={trade_req_id})")
            self.reqTickByTickData(trade_req_id, contract, "AllLast", 0, False)
            
            if self.include_bidask:
                quote_req_id = self.next_req_id
                self.next_req_id += 1
                self.req_id_map[quote_req_id] = (symbol, 'quote')
                log(f"  Subscribing to {symbol} bid/ask (reqId={quote_req_id})")
                self.reqTickByTickData(quote_req_id, contract, "BidAsk", 0, False)
            
            time.sleep(0.5)

    def stop_tick_streams(self):
        for req_id in list(self.req_id_map.keys()):
            try:
                self.cancelTickByTickData(req_id)
            except Exception:
                pass

    # -----------------------------------------------------------------
    # CSV file management
    # -----------------------------------------------------------------

    def open_csv_files(self):
        today_str = date.today().strftime('%Y-%m-%d')
        self.current_date = today_str
        
        for symbol in self.symbols:
            trade_path = self.data_dir / f'{symbol}_trades_{today_str}.csv'
            is_new = not trade_path.exists()
            fh = open(trade_path, 'a', newline='')
            writer = csv.DictWriter(
                fh, fieldnames=['timestamp', 'price', 'size', 'exchange', 'conditions']
            )
            if is_new:
                writer.writeheader()
            self.trade_files[symbol] = (fh, writer)
            log(f"  Trade file: {trade_path}")
            
            if self.include_bidask:
                quote_path = self.data_dir / f'{symbol}_quotes_{today_str}.csv'
                is_new_q = not quote_path.exists()
                fh_q = open(quote_path, 'a', newline='')
                writer_q = csv.DictWriter(
                    fh_q, fieldnames=['timestamp', 'bid', 'ask', 'bid_size', 'ask_size', 'spread']
                )
                if is_new_q:
                    writer_q.writeheader()
                self.quote_files[symbol] = (fh_q, writer_q)

    def flush_buffers(self):
        with self.buffer_lock:
            for symbol in self.symbols:
                if self.trade_buffers[symbol] and symbol in self.trade_files:
                    fh, writer = self.trade_files[symbol]
                    for row in self.trade_buffers[symbol]:
                        writer.writerow(row)
                    fh.flush()
                    self.trade_buffers[symbol] = []
                
                if self.quote_buffers[symbol] and symbol in self.quote_files:
                    fh, writer = self.quote_files[symbol]
                    for row in self.quote_buffers[symbol]:
                        writer.writerow(row)
                    fh.flush()
                    self.quote_buffers[symbol] = []

    def close_csv_files(self):
        self.flush_buffers()
        for symbol in self.symbols:
            if symbol in self.trade_files:
                self.trade_files[symbol][0].close()
            if symbol in self.quote_files:
                self.quote_files[symbol][0].close()

    def print_status(self):
        parts = []
        for symbol in self.symbols:
            t = self.trade_counts[symbol]
            q = self.quote_counts[symbol]
            if self.include_bidask:
                parts.append(f"{symbol}: {t:,} trades / {q:,} quotes")
            else:
                parts.append(f"{symbol}: {t:,} trades")
        log(f"[STATUS] {' | '.join(parts)}")


# =============================================================================
# MARKET HOURS
# =============================================================================

def is_market_hours():
    now = datetime.now().time()
    return MARKET_OPEN_PT <= now <= MARKET_CLOSE_PT

def is_weekday():
    return datetime.now().weekday() < 5


# =============================================================================
# MAIN COLLECTION LOOP (with reconnection)
# =============================================================================

def run_collector():
    """Main entry point — runs collection with automatic reconnection."""
    
    log("=" * 70)
    log("SPY Tick Collector (TWS/IB Gateway) — Raspberry Pi")
    log("=" * 70)
    log(f"Symbols:      {', '.join(SYMBOLS)}")
    log(f"Gateway Port: {GW_PORT}")
    log(f"Bid/Ask:      {'Yes' if INCLUDE_BIDASK else 'No (trades only)'}")
    log(f"Data Dir:     {DATA_DIR}")
    log(f"Market Hours: {MARKET_OPEN_PT} - {MARKET_CLOSE_PT} PT")
    log("=" * 70)
    
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    
    if not is_weekday():
        log("⚠ Weekend — markets closed. Exiting.")
        return
    
    # Wait for market open
    if not is_market_hours():
        now = datetime.now().time()
        if now < MARKET_OPEN_PT:
            log(f"⏳ Waiting for market open ({MARKET_OPEN_PT.strftime('%H:%M')} PT)...")
            while not is_market_hours() and datetime.now().time() < MARKET_CLOSE_PT:
                time.sleep(30)
            if not is_market_hours():
                log("⚠ Market window passed. Exiting.")
                return
        else:
            log(f"⚠ Market closed for today. Exiting.")
            return
    
    # Reconnection loop
    reconnect_attempts = 0
    
    while is_market_hours() and reconnect_attempts < MAX_RECONNECT_ATTEMPTS:
        collector = TickCollector(SYMBOLS, DATA_DIR, INCLUDE_BIDASK)
        
        # Signal handling
        def signal_handler(sig, frame):
            log("\n⚠ Shutdown signal received")
            collector.running = False
        signal.signal(signal.SIGINT, signal_handler)
        signal.signal(signal.SIGTERM, signal_handler)
        
        # Connect
        log(f"\n🔌 Connecting to IB Gateway (attempt {reconnect_attempts + 1})...")
        try:
            collector.connect(GW_HOST, GW_PORT, CLIENT_ID)
        except Exception as e:
            log(f"✗ Connection failed: {e}")
            reconnect_attempts += 1
            if reconnect_attempts < MAX_RECONNECT_ATTEMPTS:
                log(f"  Retrying in {RECONNECT_DELAY}s...")
                time.sleep(RECONNECT_DELAY)
            continue
        
        # Start message thread
        api_thread = threading.Thread(target=collector.run, daemon=True)
        api_thread.start()
        
        # Wait for handshake
        if not collector.connection_event.wait(timeout=15):
            log("✗ Timed out waiting for IB Gateway")
            try:
                collector.disconnect()
            except Exception:
                pass
            reconnect_attempts += 1
            if reconnect_attempts < MAX_RECONNECT_ATTEMPTS:
                log(f"  Retrying in {RECONNECT_DELAY}s...")
                time.sleep(RECONNECT_DELAY)
            continue
        
        # Connected successfully — reset counter
        reconnect_attempts = 0
        
        # Open files and start streaming
        collector.open_csv_files()
        collector.start_tick_streams()
        
        log("\n🟢 Collection active — streaming ticks")
        
        last_flush = time.time()
        last_status = time.time()
        
        try:
            while collector.running and collector.connected and is_market_hours():
                time.sleep(1)
                now = time.time()
                
                if now - last_flush >= FLUSH_INTERVAL:
                    collector.flush_buffers()
                    last_flush = now
                
                if now - last_status >= STATUS_INTERVAL:
                    collector.print_status()
                    last_status = now
                    
        except Exception as e:
            log(f"✗ Error in main loop: {e}")
        
        # Cleanup this session
        collector.stop_tick_streams()
        collector.close_csv_files()
        
        try:
            collector.disconnect()
        except Exception:
            pass
        
        # If market is still open and we disconnected unexpectedly, reconnect
        if is_market_hours() and not collector.running:
            # User requested stop
            break
        elif is_market_hours():
            reconnect_attempts += 1
            log(f"⚠ Lost connection. Reconnecting in {RECONNECT_DELAY}s...")
            time.sleep(RECONNECT_DELAY)
    
    # Final summary
    log("\n" + "=" * 70)
    log("COLLECTION COMPLETE")
    log("=" * 70)
    for sym in SYMBOLS:
        trade_path = DATA_DIR / f'{sym}_trades_{date.today().strftime("%Y-%m-%d")}.csv'
        if trade_path.exists():
            size_mb = trade_path.stat().st_size / (1024 * 1024)
            log(f"  {sym}: {trade_path.name} ({size_mb:.1f} MB)")
    log("=" * 70)


if __name__ == '__main__':
    run_collector()
