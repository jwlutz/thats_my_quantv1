"""
Download Historical 1-Second Bars from IBKR

Uses reqHistoricalData() to download pre-aggregated 1-second OHLCV bars
for SPY (or other symbols). Much faster than downloading individual ticks.

IBKR limits 1-second bar requests to 1800 seconds (30 min) per request,
so a full trading day (6.5 hours) requires ~13 requests — takes under a minute.

Output format (identical to spy_1min_*.csv but at 1-second resolution):
    Datetime,Open,High,Low,Close,Volume,Dividends,Stock Splits,Capital Gains
    2026-02-04 09:30:00-05:00,690.35,690.47,689.74,689.90,2063232,0.0,0.0,0.0

Requirements:
    pip install ibapi pandas

Usage:
    # Download a single day
    python download_historical_ticks.py --date 2026-02-04

    # Download a date range
    python download_historical_ticks.py --start 2026-01-27 --end 2026-02-04

    # Different symbol
    python download_historical_ticks.py --date 2026-02-04 --symbol QQQ

    # Use IB Gateway paper (port 4002) instead of TWS paper (7497)
    python download_historical_ticks.py --date 2026-02-04 --port 4002
"""

import argparse
import sys
import time
import threading
from datetime import datetime, timedelta
from pathlib import Path

import pandas as pd

from ibapi.client import EClient
from ibapi.wrapper import EWrapper
from ibapi.contract import Contract


# =============================================================================
# CONFIGURATION
# =============================================================================

# Where to save the 1-second bar CSVs
OUTPUT_DIR = Path('/Users/nate/quant/thats_my_quantv1/1_month_data')

# TWS connection
DEFAULT_HOST = '127.0.0.1'
DEFAULT_PORT = 7497  # 7497 = TWS paper, 7496 = TWS live, 4001 = GW paper
DEFAULT_CLIENT_ID = 20

# Market hours in Eastern Time
MARKET_OPEN = '09:30:00'
MARKET_CLOSE = '16:00:00'

# IBKR limits: 1-sec bars max 1800 seconds (30 min) per request
# We use 1800 S duration, requesting in 30-min windows across the day
CHUNK_SECONDS = 1800  # 30 minutes per request

# Rate limit between requests (IBKR pacing)
# IBKR allows max 60 historical data requests per 10 minutes
# With 1-sec bars, they may throttle more aggressively
REQUEST_DELAY = 3.0


# =============================================================================
# IBKR CLIENT
# =============================================================================

class BarDownloader(EWrapper, EClient):
    """Downloads historical bars from IBKR using reqHistoricalData."""

    def __init__(self):
        EClient.__init__(self, self)

        # State
        self.connected = False
        self.bars = []
        self.request_done = threading.Event()
        self.next_valid_order_id = None
        self.error_occurred = False
        self.error_message = ''

    def connect_and_run(self, host, port, client_id):
        """Connect to TWS/Gateway and start the message loop."""
        self.connect(host, port, client_id)
        thread = threading.Thread(target=self.run, daemon=True)
        thread.start()

        # Wait for connection
        timeout = 10
        start = time.time()
        while not self.connected and time.time() - start < timeout:
            time.sleep(0.1)

        if not self.connected:
            raise ConnectionError(
                f"Could not connect to TWS/Gateway at {host}:{port}. "
                f"Make sure TWS or IB Gateway is running."
            )

    # -- EWrapper callbacks --

    def nextValidId(self, orderId):
        self.next_valid_order_id = orderId
        self.connected = True

    def error(self, reqId, errorCode, errorString, advancedOrderRejectJson=''):
        # Ignore informational messages
        if errorCode in (2104, 2106, 2108, 2158, 2119, 2174, 2176):
            return
        if errorCode == 162:
            # "Historical Market Data Service error"
            print(f"  ⚠ IBKR: {errorString}")
            self.error_occurred = True
            self.error_message = errorString
            self.request_done.set()
            return
        if errorCode == 200:
            # "No security definition has been found"
            print(f"  ⚠ Contract error: {errorString}")
            self.error_occurred = True
            self.error_message = errorString
            self.request_done.set()
            return
        print(f"  Error {errorCode}: {errorString}")

    def historicalData(self, reqId, bar):
        """Called for each bar received."""
        self.bars.append({
            'datetime': bar.date,
            'open': bar.open,
            'high': bar.high,
            'low': bar.low,
            'close': bar.close,
            'volume': bar.volume,
        })

    def historicalDataEnd(self, reqId, start, end):
        """Called when all bars for a request have been received."""
        self.request_done.set()


def make_contract(symbol='SPY'):
    """Create a stock contract."""
    contract = Contract()
    contract.symbol = symbol
    contract.secType = 'STK'
    contract.exchange = 'SMART'
    contract.currency = 'USD'
    contract.primaryExchange = 'ARCA'
    return contract


def download_day_bars(client, target_date, symbol='SPY'):
    """
    Download 1-second bars for a full trading day by requesting
    30-minute chunks from market open to close.

    IBKR allows max 1800 seconds of 1-sec data per request, so we
    break the 6.5-hour day into ~13 requests of 30 minutes each.

    Args:
        client: Connected BarDownloader instance
        target_date: date object for the day to download
        symbol: Stock symbol

    Returns:
        pandas DataFrame with 1-second OHLCV bars
    """
    contract = make_contract(symbol)

    # Build 30-minute windows across the trading day
    open_time = datetime.strptime(MARKET_OPEN, '%H:%M:%S').time()
    close_time = datetime.strptime(MARKET_CLOSE, '%H:%M:%S').time()
    day_open = datetime.combine(target_date, open_time)
    day_close = datetime.combine(target_date, close_time)

    # Generate end times for each 30-min chunk
    # reqHistoricalData uses endDateTime, so we request backwards from each chunk end
    windows = []
    chunk_end = day_open + timedelta(seconds=CHUNK_SECONDS)
    while chunk_end <= day_close:
        windows.append(chunk_end)
        chunk_end += timedelta(seconds=CHUNK_SECONDS)
    # Add final partial window if needed
    if windows[-1] < day_close:
        windows.append(day_close)

    all_bars = []
    total_windows = len(windows)
    chunk_results = []  # Track success/fail per chunk for diagnostics

    print(f"  Downloading 1-sec bars in {total_windows} chunks of {CHUNK_SECONDS // 60} min...")

    consecutive_empty = 0  # Track consecutive empty chunks to detect holidays

    for i, window_end in enumerate(windows):
        window_start = window_end - timedelta(seconds=CHUNK_SECONDS)

        # Format: "YYYYMMDD HH:MM:SS US/Eastern" (space-separated for reqHistoricalData)
        end_str = window_end.strftime('%Y%m%d %H:%M:%S') + ' US/Eastern'
        duration = f'{CHUNK_SECONDS} S'

        # Clear state
        client.bars = []
        client.request_done.clear()
        client.error_occurred = False
        client.error_message = ''

        req_id = 2000 + i
        client.reqHistoricalData(
            req_id,
            contract,
            end_str,       # endDateTime
            duration,      # durationStr (e.g., "1800 S")
            '1 secs',     # barSizeSetting
            'TRADES',      # whatToShow
            1,             # useRTH (regular trading hours only)
            1,             # formatDate (1 = string format)
            False,         # keepUpToDate
            []             # chartOptions
        )

        # Wait for response
        if not client.request_done.wait(timeout=60):
            print(f"    [{i + 1}/{total_windows}] {window_start.strftime('%H:%M')}–{window_end.strftime('%H:%M')}: "
                  f"⚠ TIMEOUT (60s)")
            chunk_results.append(('timeout', 0))
            consecutive_empty += 1
            continue

        if client.error_occurred:
            error_lower = client.error_message.lower()
            print(f"    [{i + 1}/{total_windows}] {window_start.strftime('%H:%M')}–{window_end.strftime('%H:%M')}: "
                  f"⚠ {client.error_message}")
            chunk_results.append(('error', 0))
            consecutive_empty += 1

            # Only abort if ALL chunks so far returned no data (likely a holiday)
            if consecutive_empty >= 3 and len(all_bars) == 0:
                print(f"  ⚠ 3 consecutive failures with no data — likely a holiday, stopping")
                break
            continue

        bar_count = len(client.bars)
        all_bars.extend(client.bars)
        chunk_results.append(('ok', bar_count))
        consecutive_empty = 0  # Reset on success

        print(f"    [{i + 1}/{total_windows}] {window_start.strftime('%H:%M')}–{window_end.strftime('%H:%M')}: "
              f"{bar_count:,} bars ✓")

        # Rate limit between requests
        if i < total_windows - 1:
            # Extra pause every 6 requests to avoid IBKR pacing violations
            if (i + 1) % 6 == 0:
                print(f"    (pacing pause — 10s)")
                time.sleep(10)
            else:
                time.sleep(REQUEST_DELAY)

    # Print chunk summary
    ok_chunks = sum(1 for status, _ in chunk_results if status == 'ok')
    fail_chunks = sum(1 for status, _ in chunk_results if status != 'ok')
    if fail_chunks > 0:
        print(f"\n  ⚠ Chunk summary: {ok_chunks}/{total_windows} succeeded, {fail_chunks} failed")
        for i, (status, count) in enumerate(chunk_results):
            if status != 'ok':
                w_end = windows[i]
                w_start = w_end - timedelta(seconds=CHUNK_SECONDS)
                print(f"    FAILED chunk {i + 1}: {w_start.strftime('%H:%M')}–{w_end.strftime('%H:%M')} ({status})")

    if len(all_bars) == 0:
        print(f"  ⚠ No bars downloaded for {target_date}")
        return pd.DataFrame()

    # Build DataFrame
    df = pd.DataFrame(all_bars)

    # Parse datetime and handle timezone
    # NOTE: IBKR's historicalData callback returns timestamps in the LOCAL
    # timezone of the machine (e.g., PST if on a Mac in Pacific time), NOT
    # in the timezone specified in endDateTime. We detect and convert.
    df['datetime'] = pd.to_datetime(df['datetime'])

    if df['datetime'].dt.tz is None:
        # IBKR returns naive timestamps in the local machine's timezone.
        # Localize to local time first, then convert to Eastern.
        local_tz_name = time.tzname[0]  # e.g., 'PST', 'EST'
        tz_map = {
            'PST': 'America/Los_Angeles',
            'PDT': 'America/Los_Angeles',
            'MST': 'America/Denver',
            'MDT': 'America/Denver',
            'CST': 'America/Chicago',
            'CDT': 'America/Chicago',
            'EST': 'America/New_York',
            'EDT': 'America/New_York',
        }
        local_tz = tz_map.get(local_tz_name, 'America/New_York')
        df['datetime'] = df['datetime'].dt.tz_localize(local_tz)
        if local_tz != 'America/New_York':
            df['datetime'] = df['datetime'].dt.tz_convert('America/New_York')
    else:
        df['datetime'] = df['datetime'].dt.tz_convert('America/New_York')

    df.set_index('datetime', inplace=True)
    df.sort_index(inplace=True)

    # Remove duplicates (overlapping chunk boundaries)
    df = df[~df.index.duplicated(keep='first')]

    # Filter to market hours
    df = df.between_time(MARKET_OPEN, MARKET_CLOSE)

    # Rename columns to match yfinance format
    df.columns = [c.capitalize() for c in df.columns]

    # Add yfinance-compatible columns
    df['Dividends'] = 0.0
    df['Stock Splits'] = 0.0
    df['Capital Gains'] = 0.0

    df.index.name = 'Datetime'

    print(f"  ✓ Total: {len(df):,} 1-second bars")
    return df


def save_bars_csv(bars_df, target_date, symbol, output_dir):
    """Save 1-second bars to CSV in yfinance format."""
    if len(bars_df) == 0:
        print(f"  ⚠ No bars to save for {target_date}")
        return None

    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)

    # Filename matches existing convention: spy_1sec_feb04.csv
    date_str = target_date.strftime('%b%d').lower()
    filename = f'{symbol.lower()}_1sec_{date_str}.csv'
    filepath = output_dir / filename

    bars_df.to_csv(filepath)

    # Stats
    duration_hours = (bars_df.index[-1] - bars_df.index[0]).total_seconds() / 3600
    print(f"  ✓ Saved {len(bars_df):,} bars to {filepath.name}")
    print(f"    Time: {bars_df.index[0].strftime('%H:%M:%S')} – {bars_df.index[-1].strftime('%H:%M:%S')} ET")
    print(f"    Duration: {duration_hours:.1f} hours")
    print(f"    Price: ${bars_df['Close'].min():.2f} – ${bars_df['Close'].max():.2f}")
    print(f"    Volume: {bars_df['Volume'].sum():,.0f} shares")
    print(f"    Size: {filepath.stat().st_size / 1024:.1f} KB")

    return filepath


# =============================================================================
# MAIN
# =============================================================================

def parse_args():
    parser = argparse.ArgumentParser(
        description='Download historical 1-second bars from IBKR'
    )
    parser.add_argument('--date', type=str, help='Single date (YYYY-MM-DD)')
    parser.add_argument('--start', type=str, help='Start date for range (YYYY-MM-DD)')
    parser.add_argument('--end', type=str, help='End date for range (YYYY-MM-DD)')
    parser.add_argument('--symbol', type=str, default='SPY', help='Symbol (default: SPY)')
    parser.add_argument('--host', type=str, default=DEFAULT_HOST)
    parser.add_argument('--port', type=int, default=DEFAULT_PORT)
    parser.add_argument('--client-id', type=int, default=DEFAULT_CLIENT_ID)
    parser.add_argument('--output-dir', type=str, default=str(OUTPUT_DIR))
    return parser.parse_args()


def get_trading_days(start_date, end_date):
    """Generate list of weekdays between start and end (inclusive)."""
    days = []
    current = start_date
    while current <= end_date:
        if current.weekday() < 5:  # Monday=0 .. Friday=4
            days.append(current)
        current += timedelta(days=1)
    return days


def main():
    args = parse_args()

    # Determine dates to download
    if args.date:
        dates = [datetime.strptime(args.date, '%Y-%m-%d').date()]
    elif args.start and args.end:
        start = datetime.strptime(args.start, '%Y-%m-%d').date()
        end = datetime.strptime(args.end, '%Y-%m-%d').date()
        dates = get_trading_days(start, end)
    else:
        print("Error: Specify --date or --start/--end")
        print("  python download_historical_ticks.py --date 2026-02-04")
        print("  python download_historical_ticks.py --start 2026-01-27 --end 2026-02-04")
        sys.exit(1)

    print(f"{'=' * 60}")
    print(f"  IBKR Historical 1-Second Bar Downloader")
    print(f"{'=' * 60}")
    print(f"  Symbol:  {args.symbol}")
    print(f"  Dates:   {dates[0]} → {dates[-1]} ({len(dates)} trading day{'s' if len(dates) > 1 else ''})")
    print(f"  Output:  {args.output_dir}")
    print(f"  Connect: {args.host}:{args.port}")
    print(f"{'=' * 60}")
    print()

    # Connect
    print("Connecting to TWS/Gateway...")
    client = BarDownloader()
    try:
        client.connect_and_run(args.host, args.port, args.client_id)
    except ConnectionError as e:
        print(f"ERROR: {e}")
        sys.exit(1)
    print(f"✓ Connected (client ID: {args.client_id})")
    print()

    # Download each day
    total_bars = 0
    saved_files = []

    for i, target_date in enumerate(dates):
        day_name = target_date.strftime('%A')
        print(f"[{i + 1}/{len(dates)}] {target_date} ({day_name})")
        print(f"  {'-' * 50}")

        bars_df = download_day_bars(client, target_date, args.symbol)

        if len(bars_df) == 0:
            print(f"  ⚠ No data — skipping (holiday?)")
            print()
            continue

        total_bars += len(bars_df)

        filepath = save_bars_csv(bars_df, target_date, args.symbol, args.output_dir)
        if filepath:
            saved_files.append(filepath)

        print()

        # Pause between days to avoid pacing violations
        if i < len(dates) - 1:
            time.sleep(5)

    # Summary
    print(f"{'=' * 60}")
    print(f"  DOWNLOAD COMPLETE")
    print(f"{'=' * 60}")
    print(f"  Days:       {len(dates)}")
    print(f"  Total bars: {total_bars:,}")
    print(f"  Files:      {len(saved_files)}")
    for f in saved_files:
        print(f"    • {f.name}")
    print(f"{'=' * 60}")

    client.disconnect()


if __name__ == '__main__':
    main()
