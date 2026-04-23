#!/usr/bin/env python3
"""
Live Paper Trading Bot — 15-Minute SPY Options Scalper (Hybrid IBKR + Webull)

HYBRID ARCHITECTURE:
    - IBKR: Market data (SPY/QQQ/XLF streaming, options chain greeks/IV)
    - Webull: Order execution (place/cancel options) + position P&L monitoring

Connects to TWS/IB Gateway for real-time data and signal generation,
then executes trades via Webull's OpenAPI for order management.

Data & Signal Flow (IBKR):
    1. Stream real-time SPY/QQQ/XLF prices via reqMktData
    2. Poll live options chain every 60 seconds for greeks + contract selection
    3. Compute multi-factor signal + ATR/MACD indicator boost + regime filters

Execution & Monitoring Flow (Webull):
    4. Submit market orders via Webull place_option API
    5. Receive fill notifications via Webull gRPC event stream
    6. Monitor position P&L via Webull account positions API
    7. Submit exit orders via Webull when exit conditions trigger

Requirements:
    pip install ibapi pandas numpy scipy requests

Environment Variables (required for paper trading):
    WEBULL_USERNAME      — Webull login email or phone
    WEBULL_PASSWORD      — Webull account password
    WEBULL_TRADE_PIN     — 6-digit trading PIN
    WEBULL_DID           — Device ID (optional, from browser; auto-generated if empty)

Usage:
    # Paper trading (IBKR data + Webull execution)
    python3 paper_trader_webull.py

    # IB Gateway paper (port 4002)
    python3 paper_trader_webull.py --port 4002

    # Dry-run mode (signals only, no orders — Webull not needed)
    python3 paper_trader_webull.py --dry-run

    # Custom sizing
    python3 paper_trader_webull.py --min-size 5 --max-size 10
"""

import argparse
import csv
import json
import os
import sys
import threading
import time
from collections import deque
from datetime import datetime, date, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

import hashlib
import pickle
import uuid

import numpy as np
import pandas as pd
import requests as http_requests  # For Webull paper trading API calls
from scipy import signal as sci_signal  # For Welch PSD / coherence

from ibapi.client import EClient
from ibapi.wrapper import EWrapper
from ibapi.contract import Contract
from ibapi.order import Order
from ibapi.common import TickerId, BarData

sys.path.append(str(Path(__file__).resolve().parent))
from backtest_multi_factor_weighted import calculate_multi_factor_signal
from backtester.indicators import compute_indicators


# =============================================================================
# CONFIGURATION
# =============================================================================

# Connection (IBKR — used for market data only)
DEFAULT_HOST = '127.0.0.1'
DEFAULT_PORT = 7497        # 7497=TWS paper, 7496=TWS live, 4002=GW paper
DEFAULT_CLIENT_ID = 50     # Unique — don't collide with collector (10) or downloader (20)

# Webull Paper Trading API (order execution + position monitoring)
# Uses the paper-trading-only endpoints — cannot place live orders
# Auth: login with username/password to get access_token, then trade PIN for t_token
WEBULL_USERNAME = os.environ.get('WEBULL_USERNAME', '')      # Email or phone
WEBULL_PASSWORD = os.environ.get('WEBULL_PASSWORD', '')      # Account password
WEBULL_TRADE_PIN = os.environ.get('WEBULL_TRADE_PIN', '')    # 6-digit trading PIN
WEBULL_ACCESS_TOKEN = os.environ.get('WEBULL_ACCESS_TOKEN', '')  # Browser token (skips login)
WEBULL_DID = os.environ.get('WEBULL_DID', '')                # Device ID (from browser)
WEBULL_POSITION_POLL_SEC = 2  # How often to poll Webull for position mark price

# Webull paper trading base URLs
_WEBULL_PAPER_URL = 'https://act.webullfintech.com/webull-paper-center/api'
_WEBULL_TRADE_URL = 'https://tradeapi.webullfintech.com/api/trade'
_WEBULL_USER_URL = 'https://u1suser.webullfintech.com/api'
_WEBULL_OPTION_URL = 'https://quotes-gw.webullfintech.com/api'

# Strategy parameters (identical to backtest)
HOLD_SECONDS = 900         # 15 minutes max hold
COOLDOWN_SECONDS = 60      # 60s between trades
TARGET_DELTA_MIN = 0.60
TARGET_DELTA_MAX = 0.80
MIN_SIGNAL_THRESHOLD = 0.70
PROFIT_TARGET_PCT = 30.0
STOP_LOSS_PCT = 5.0
STOP_LOSS_DELAY_SEC = 45   # Delay stop-loss activation to avoid gamma-noise whipsaws
TRAILING_STOP_PCT = 5.0    # Trailing stop: exit if price drops 5% from peak
MIN_POSITION_PCT = 5.0
MAX_POSITION_PCT = 10.0
MOMENTUM_LOOKBACK = 360    # 6 minutes of 1-sec bars

# DTE selection: delta/mark ratio filter
# As 0DTE options approach expiration, time value collapses but delta stays ~0.70.
# This means delta/mark ratio spikes — a tiny SPY move causes a huge % premium loss,
# triggering stops on noise rather than directional errors.
# Data (Mar 10-11): Δ/Mark = 0.21-0.24 in morning, 0.35-0.59 in afternoon.
# At Δ/Mk > 0.33, 0DTE trades net -$315 across 42 trades; below it, +$456 across 69.
# When 0DTE's Δ/Mk exceeds this cap, we prefer 1+DTE contracts instead.
MAX_DELTA_MARK_RATIO = 0.33  # Above this, prefer 1+DTE over 0DTE

# Regime filter: σ + EMA slope — distinguish trending (allow) from choppy (block)
# High σ alone blocked ALL trades on Mar 4-5 (strong selloff days the strategy
# should have participated in). Now: high σ is only blocked when EMA slope is
# flat (choppy). If there's a strong directional trend, high σ is expected & fine.
VOLATILITY_LOOKBACK = 300  # 5 minutes of 1-sec bars for σ calculation
MAX_VOLATILITY_BP = 0.60   # basis points — triggers regime check when exceeded
                            # (below this, always allow regardless of EMA slope)

# EMA slope: measures trend strength/direction from 1-sec price data
# Slope is computed as: (EMA_now - EMA_prev) / EMA_prev * 1e4 → basis points/sec
# When σ > MAX_VOLATILITY_BP, we require |slope| > MIN_TREND_SLOPE_BP on at least
# one period to confirm it's a trend (not chop)
EMA_PERIODS = [20, 50, 200]          # seconds: fast, mid, slow
MIN_TREND_SLOPE_BP = 0.03            # min |slope| in bp/sec to call it trending
                                     # ~0.03bp/sec ≈ $0.02/sec on $670 SPY
                                     # tune up to be stricter, down to loosen

# Coherence filter: skip entries when SPY↔QQQ coherence is too high
# Apr data: QQQ ≤ 0.25 → 305 trades, 48.5% WR, +$685 (vs +$44 unfiltered)
# High QQQ coherence = correlated broad moves = bad for momentum scalps
COHERENCE_LOOKBACK = 300   # 5 minutes of 1-sec bars
MAX_QQQ_COHERENCE = 0.25   # Skip if SPY↔QQQ mean coherence above this
COHERENCE_NPERSEG = 60     # 1-min Welch segments
COHERENCE_NOVERLAP = 30    # 50% overlap

# XLF coherence filter: skip when SPY↔XLF coherence spikes
# Strongest single filter: XLF ≤ 0.20 → 83 trades, 51.8% WR, +$7,379 (p=0.048)
# Low XLF coupling = normal, high = broad risk regime = bad for momentum
MAX_XLF_COHERENCE = 0.20   # Skip if SPY↔XLF mean coherence above this

# Trading window (Eastern Time)
TRADING_START_HOUR_ET = 10  # 10:30 AM ET = 7:30 AM PT
TRADING_START_MIN_ET = 30   # Skip first 30 min of open to avoid whipsaws
TRADING_END_HOUR_ET = 15    # 3:00 PM ET
TRADING_END_MIN_ET = 0

# Options chain refresh
OPTIONS_REFRESH_SECONDS = 30  # How often to re-request options chain

# Auto-reconnect
MAX_RECONNECT_ATTEMPTS = 10   # Max reconnect attempts before giving up
RECONNECT_DELAY_SECONDS = 30  # Wait between reconnect attempts

# Logging
LOG_DIR = Path(__file__).resolve().parent / 'paper_trading_logs'
LOG_DIR.mkdir(parents=True, exist_ok=True)


# =============================================================================
# LOGGING
# =============================================================================

class TradeLogger:
    """Logs all signals, orders, fills, and P&L to CSV + console."""

    def __init__(self, log_dir: Path):
        self.log_dir = log_dir
        today = date.today().strftime('%Y-%m-%d')

        # Trade log (one row per completed trade)
        self.trade_file = log_dir / f'trades_{today}.csv'
        self.trade_fields = [
            'entry_time', 'exit_time', 'hold_seconds', 'direction',
            'spy_entry', 'spy_exit', 'strike', 'expiration',
            'entry_bid', 'entry_ask', 'entry_mark', 'entry_fill',
            'exit_bid', 'exit_ask', 'exit_mark', 'exit_fill',
            'contracts', 'gross_pnl', 'net_pnl', 'pnl_pct',
            'signal_strength', 'entry_delta', 'entry_gamma', 'entry_iv',
            'entry_delta_mark_ratio',
            'exit_reason', 'slippage_entry', 'slippage_exit',
        ]
        if not self.trade_file.exists():
            with open(self.trade_file, 'w', newline='') as f:
                csv.DictWriter(f, fieldnames=self.trade_fields).writeheader()

        # Signal log (every signal evaluated, even those not traded)
        self.signal_file = log_dir / f'signals_{today}.csv'
        self.signal_fields = [
            'time', 'spy_price', 'direction', 'signal_strength',
            'delta_score', 'gamma_score', 'momentum_score',
            'spread_score', 'liquidity_score', 'iv_score',
            'indicator_boost', 'volatility_bp', 'ema_trend', 'ema_slopes',
            'coherence', 'xlf_coherence', 'action', 'reason',
        ]
        if not self.signal_file.exists():
            with open(self.signal_file, 'w', newline='') as f:
                csv.DictWriter(f, fieldnames=self.signal_fields).writeheader()

        # Console log
        self.console_file = log_dir / f'console_{today}.log'

    def log(self, msg: str):
        """Print + write to log file."""
        now = datetime.now().strftime('%H:%M:%S')
        line = f"[{now}] {msg}"
        print(line)
        with open(self.console_file, 'a') as f:
            f.write(line + '\n')

    def log_signal(self, row: dict):
        with open(self.signal_file, 'a', newline='') as f:
            csv.DictWriter(f, fieldnames=self.signal_fields).writerow(row)

    def log_trade(self, row: dict):
        with open(self.trade_file, 'a', newline='') as f:
            csv.DictWriter(f, fieldnames=self.trade_fields).writerow(row)


# =============================================================================
# PAPER TRADING BOT
# =============================================================================

class PaperTrader(EWrapper, EClient):
    """
    Hybrid IBKR + Webull trading bot using the same signal logic as the backtester.

    Data flow (IBKR):
        1. reqMktData(SPY) → streaming price, track 1-sec OHLC manually
        2. Every OPTIONS_REFRESH_SECONDS: scan options chain for greeks/delta
        3. Every second: evaluate signal → decide entry/exit

    Execution flow (Webull):
        4. Entry/exit orders placed via Webull place_option API
        5. Fill notifications via Webull gRPC trade events
        6. Position P&L monitored via Webull account positions API
    """

    def __init__(self, args):
        EClient.__init__(self, self)

        self.args = args
        self.logger = TradeLogger(LOG_DIR)

        # Connection state
        self.connected = False
        self._intentional_disconnect = False  # True when we initiate shutdown
        self._unexpected_disconnect = False    # True when Gateway drops us
        self.next_order_id = None

        # Market data
        self.spy_price = None
        self.spy_bid = None
        self.spy_ask = None
        self.spy_last_update = None

        # QQQ market data (for coherence filter)
        self.qqq_price = None
        self.qqq_last_update = None
        self._qqq_price_req_id = None
        self.qqq_bar_history = deque(maxlen=3600)  # QQQ 1-sec bars
        self._qqq_current_bar = None
        self._qqq_current_bar_second = None

        # XLF market data (for sector coherence filter)
        self.xlf_price = None
        self.xlf_last_update = None
        self._xlf_price_req_id = None
        self.xlf_bar_history = deque(maxlen=3600)  # XLF 1-sec bars
        self._xlf_current_bar = None
        self._xlf_current_bar_second = None

        # Regime/spectral filter state (cached, recomputed every N seconds)
        self._spectral_cache_time = None
        self._cached_ema_slopes = None     # list of (period, slope_bp) for EMA_PERIODS
        self._cached_trend_dir = None      # +1 up, -1 down, 0 mixed/flat
        self._cached_coherence = None
        self._cached_xlf_coherence = None
        self._spectral_skips = 0  # Count of trades skipped by spectral filters
        # Running EMA state: {period: current_ema_value}
        self._ema_state = {p: None for p in EMA_PERIODS}

        # 1-second bar history (for indicators + momentum)
        # Store as deque of dicts: {time, open, high, low, close, volume}
        self.bar_history = deque(maxlen=3600)  # Keep last hour
        self._current_bar = None  # Bar being built for current second
        self._current_bar_second = None

        # 1-minute resampled bars for indicators
        self.minute_bars = deque(maxlen=60)  # Last 60 minutes

        # Options chain
        self.options_chain = {}  # strike -> {bid, ask, delta, gamma, ...}
        self.options_last_refresh = None
        self._options_req_ids = {}  # req_id -> strike info
        self._pending_options = {}  # Accumulate during refresh
        self._options_lock = threading.Lock()

        # Best option tracking (refreshed from chain)
        self.best_call = None
        self.best_put = None

        # IV tracking
        self.recent_ivs = deque(maxlen=3600)

        # Position state
        self.in_trade = False
        self.position = None  # {direction, strike, expiration, contracts,
                              #  entry_time, entry_spy, entry_mark, entry_fill,
                              #  entry_bid, entry_ask, entry_delta, entry_gamma,
                              #  entry_iv, signal, order_id, contract}
        self.last_exit_time = None
        self.capital = float(args.capital)
        self.initial_capital = float(args.capital)

        # Order tracking
        self.pending_orders = {}  # order_id -> order info
        self.filled_orders = {}   # order_id -> fill info

        # Indicator state
        self.indicator_signal = 0  # 0 or 1 (ATR/MACD boost)

        # Stats
        self.total_trades = 0
        self.wins = 0
        self.losses = 0
        self.total_pnl = 0.0

        # Request IDs
        self._next_req_id = 100
        self._spy_price_req_id = None

        # Webull paper trading state
        self._wb_access_token = ''
        self._wb_trade_token = ''
        self._wb_did = WEBULL_DID or 'uo91aqjkr187mor51h7ss8t0jeua96fe'
        self._wb_account_id = None             # Paper account ID (fetched after login)
        self._wb_spy_stock_tid = None          # SPY stock ticker ID (for order URL path)
        self._wb_position_mark = None          # Last known mark from Webull position query
        self._wb_position_last_poll = None     # Timestamp of last position poll
        self._wb_headers = {
            'Accept': '*/*',
            'Accept-Encoding': 'gzip, deflate, br, zstd',
            'Accept-Language': 'en-US,en;q=0.9',
            'Content-Type': 'application/json',
            'User-Agent': 'Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/146.0.0.0 Safari/537.36',
            'app': 'global',
            'app-group': 'broker',
            'appid': 'wb_web_app',
            'device-type': 'Web',
            'hl': 'en',
            'os': 'web',
            'osv': 'i9zh',
            'ph': 'MacOS Chrome',
            'platform': 'web',
            'origin': 'https://app.webull.com',
            'referer': 'https://app.webull.com/',
            'tz': 'America/Los_Angeles',
            'ver': '6.4.4',
            'sec-ch-ua': '"Chromium";v="146", "Not-A.Brand";v="24", "Google Chrome";v="146"',
            'sec-ch-ua-mobile': '?0',
            'sec-ch-ua-platform': '"macOS"',
            'sec-fetch-dest': 'empty',
            'sec-fetch-mode': 'cors',
            'sec-fetch-site': 'cross-site',
        }

        # Debug: gate-hit counters (incremented each time _evaluate_signal exits at that gate)
        self._gate_counts = {
            'no_spy_price': 0,
            'outside_window': 0,
            'cooldown': 0,
            'spectral': 0,
            'not_enough_bars': 0,
            'no_option': 0,
            'below_threshold': 0,
            'zero_contracts': 0,
        }
        self._gate_debug_calls = 0  # How many times _evaluate_signal has been called

    def _get_req_id(self):
        rid = self._next_req_id
        self._next_req_id += 1
        return rid

    # =====================================================================
    # EWrapper Callbacks
    # =====================================================================

    def nextValidId(self, orderId):
        self.next_order_id = orderId
        self.connected = True
        self.logger.log(f"✓ Connected to TWS (next order ID: {orderId})")

    def error(self, reqId, errorCode, errorString, advancedOrderRejectJson=''):
        ignore = {2104, 2106, 2108, 2158, 2119, 2174, 2176, 10167}
        if errorCode in ignore:
            return
        if errorCode in (2103, 2105, 2157):
            self.logger.log(f"  ⚠ Data farm: {errorString}")
            return
        self.logger.log(f"  ERROR {errorCode} (req={reqId}): {errorString}")

    def connectionClosed(self):
        self.logger.log("✗ Connection closed")
        self.connected = False
        if not self._intentional_disconnect:
            self._unexpected_disconnect = True

    def marketDataType(self, reqId, marketDataType):
        """Called when market data type switches (1=live, 2=frozen, 3=delayed, 4=delayed-frozen)."""
        types = {1: 'LIVE', 2: 'FROZEN', 3: 'DELAYED', 4: 'DELAYED-FROZEN'}
        label = types.get(marketDataType, str(marketDataType))
        self.logger.log(f"  📡 Market data type for req {reqId}: {label}")

    # -- Market Data: SPY price streaming --

    def tickPrice(self, reqId, tickType, price, attrib):
        """Streaming price updates for SPY, QQQ, and options."""
        if reqId == self._spy_price_req_id:
            # tickType: 1=bid, 2=ask, 4=last, 6=high, 7=low, 9=close
            # Delayed equivalents: 66=delayed_bid, 67=delayed_ask, 68=delayed_last
            if tickType in (4, 68) and price > 0:  # Last price (live or delayed)
                self.spy_price = price
                self.spy_last_update = datetime.now()
                self._update_bar(price)
            elif tickType in (1, 66) and price > 0:  # Bid
                self.spy_bid = price
            elif tickType in (2, 67) and price > 0:  # Ask
                self.spy_ask = price
        elif reqId == self._qqq_price_req_id:
            # QQQ price updates (for coherence filter)
            if tickType in (4, 68) and price > 0:
                self.qqq_price = price
                self.qqq_last_update = datetime.now()
                self._update_qqq_bar(price)
        elif reqId == self._xlf_price_req_id:
            # XLF price updates (for sector coherence filter)
            if tickType in (4, 68) and price > 0:
                self.xlf_price = price
                self.xlf_last_update = datetime.now()
                self._update_xlf_bar(price)
        elif reqId in self._options_req_ids:
            # Options chain price update
            info = self._options_req_ids[reqId]
            strike = info['strike']
            opt_type = info['type']
            expiration = info['expiration']
            key = (strike, opt_type, expiration)
            with self._options_lock:
                if key not in self._pending_options:
                    self._pending_options[key] = {}
                if tickType in (1, 66):  # Bid
                    self._pending_options[key]['bid'] = price
                elif tickType in (2, 67):  # Ask
                    self._pending_options[key]['ask'] = price
                elif tickType in (4, 68):  # Last
                    self._pending_options[key]['last'] = price

    def tickSize(self, reqId, tickType, size):
        """Volume updates for options."""
        if reqId in self._options_req_ids:
            info = self._options_req_ids[reqId]
            key = (info['strike'], info['type'], info['expiration'])
            with self._options_lock:
                if key not in self._pending_options:
                    self._pending_options[key] = {}
                if tickType in (8, 74):  # Volume (live or delayed)
                    self._pending_options[key]['volume'] = size

    def tickOptionComputation(self, reqId, tickType, tickAttrib,
                               impliedVol, delta, optPrice, pvDividend,
                               gamma, vega, theta, undPrice):
        """Greeks computed by TWS for options."""
        if reqId in self._options_req_ids:
            info = self._options_req_ids[reqId]
            key = (info['strike'], info['type'], info['expiration'])
            # tickType 13 = model-based computation
            if tickType in (10, 11, 12, 13) and delta is not None:
                with self._options_lock:
                    if key not in self._pending_options:
                        self._pending_options[key] = {}
                    opt = self._pending_options[key]
                    if impliedVol is not None and impliedVol > 0:
                        opt['iv'] = impliedVol
                    if delta is not None and abs(delta) < 2:
                        opt['delta'] = delta
                    if gamma is not None:
                        opt['gamma'] = gamma
                    if vega is not None:
                        opt['vega'] = vega
                    if theta is not None:
                        opt['theta'] = theta

    # -- Order Callbacks --

    def orderStatus(self, orderId, status, filled, remaining, avgFillPrice,
                    permId, parentId, lastFillPrice, clientId, whyHeld, mktCapPrice):
        if orderId in self.pending_orders:
            info = self.pending_orders[orderId]
            if status == 'Filled':
                self.filled_orders[orderId] = {
                    'fill_price': avgFillPrice,
                    'filled': filled,
                    'time': datetime.now(),
                }
                self.logger.log(
                    f"  ✓ FILLED order {orderId}: {info['action']} {int(filled)} "
                    f"@ ${avgFillPrice:.2f} ({info['description']})"
                )
                self._on_fill(orderId, avgFillPrice, int(filled))
            elif status in ('Cancelled', 'ApiCancelled'):
                self.logger.log(f"  ✗ CANCELLED order {orderId}: {info['description']}")
                del self.pending_orders[orderId]

    def openOrder(self, orderId, contract, order, orderState):
        pass  # Handled in orderStatus

    # =====================================================================
    # Bar Building (1-second bars from streaming ticks)
    # =====================================================================

    def _update_bar(self, price):
        """Aggregate streaming prices into 1-second OHLC bars."""
        now = datetime.now()
        current_second = now.replace(microsecond=0)

        if self._current_bar_second != current_second:
            # Save completed bar
            if self._current_bar is not None:
                self.bar_history.append(self._current_bar)
                self._maybe_update_minute_bar(self._current_bar)

            # Start new bar
            self._current_bar = {
                'time': current_second,
                'open': price,
                'high': price,
                'low': price,
                'close': price,
                'volume': 0,
            }
            self._current_bar_second = current_second
        else:
            # Update current bar
            self._current_bar['high'] = max(self._current_bar['high'], price)
            self._current_bar['low'] = min(self._current_bar['low'], price)
            self._current_bar['close'] = price

    def _update_qqq_bar(self, price):
        """Aggregate QQQ streaming prices into 1-second OHLC bars (for coherence)."""
        now = datetime.now()
        current_second = now.replace(microsecond=0)

        if self._qqq_current_bar_second != current_second:
            if self._qqq_current_bar is not None:
                self.qqq_bar_history.append(self._qqq_current_bar)
            self._qqq_current_bar = {
                'time': current_second,
                'open': price, 'high': price, 'low': price, 'close': price,
            }
            self._qqq_current_bar_second = current_second
        else:
            self._qqq_current_bar['high'] = max(self._qqq_current_bar['high'], price)
            self._qqq_current_bar['low'] = min(self._qqq_current_bar['low'], price)
            self._qqq_current_bar['close'] = price

    def _update_xlf_bar(self, price):
        """Aggregate XLF streaming prices into 1-second OHLC bars (for sector coherence)."""
        now = datetime.now()
        current_second = now.replace(microsecond=0)

        if self._xlf_current_bar_second != current_second:
            if self._xlf_current_bar is not None:
                self.xlf_bar_history.append(self._xlf_current_bar)
            self._xlf_current_bar = {
                'time': current_second,
                'open': price, 'high': price, 'low': price, 'close': price,
            }
            self._xlf_current_bar_second = current_second
        else:
            self._xlf_current_bar['high'] = max(self._xlf_current_bar['high'], price)
            self._xlf_current_bar['low'] = min(self._xlf_current_bar['low'], price)
            self._xlf_current_bar['close'] = price

    def _maybe_update_minute_bar(self, bar):
        """Aggregate 1-second bars into 1-minute bars for indicator calculation."""
        bar_time = bar['time']
        minute_key = bar_time.replace(second=0, microsecond=0)

        if len(self.minute_bars) == 0 or self.minute_bars[-1]['time'] != minute_key:
            # New minute
            self.minute_bars.append({
                'time': minute_key,
                'open': bar['open'],
                'high': bar['high'],
                'low': bar['low'],
                'close': bar['close'],
                'volume': bar['volume'],
            })
        else:
            # Update current minute
            m = self.minute_bars[-1]
            m['high'] = max(m['high'], bar['high'])
            m['low'] = min(m['low'], bar['low'])
            m['close'] = bar['close']
            m['volume'] += bar['volume']

    # =====================================================================
    # Indicators (ATR/MACD on 1-minute bars)
    # =====================================================================

    def _compute_indicators(self):
        """Compute ATR-14 and MACD on accumulated 1-minute bars."""
        if len(self.minute_bars) < 30:  # Need enough bars
            return

        df = pd.DataFrame(list(self.minute_bars))
        df = df.set_index('time')
        df = compute_indicators(df, close_col='close')

        if len(df) < 2:
            return

        macd_signal_change = df['macd_signal'].diff().iloc[-1]
        atr_change = df['atr_14'].diff().iloc[-1]

        if pd.notna(macd_signal_change) and pd.notna(atr_change):
            if macd_signal_change > 0 and atr_change > 0:
                self.indicator_signal = 1
            else:
                self.indicator_signal = 0
        else:
            self.indicator_signal = 0

    # =====================================================================
    # Regime Filters (σ + EMA slope + SPY↔QQQ/XLF coherence)
    # =====================================================================

    def _compute_spectral_filters(self):
        """
        Compute volatility, EMA slopes, and coherence from recent 1-sec bars.
        Cached for 10 seconds to avoid recomputing on every tick.
        
        Returns: (volatility_bp, ema_slopes, trend_dir, coherence, xlf_coherence)
          ema_slopes = [(period, slope_bp), ...] for each EMA_PERIODS
          trend_dir  = +1 (up), -1 (down), 0 (flat/mixed)
        """
        now = datetime.now()
        
        # Use cache if fresh (< 10 seconds old)
        if (self._spectral_cache_time is not None and 
                (now - self._spectral_cache_time).total_seconds() < 10):
            return (self._cached_volatility, self._cached_ema_slopes,
                    self._cached_trend_dir, self._cached_coherence,
                    self._cached_xlf_coherence)
        
        # --- Volatility: std of SPY log returns over lookback ---
        volatility_bp = None
        if len(self.bar_history) >= VOLATILITY_LOOKBACK:
            closes = [b['close'] for b in list(self.bar_history)[-VOLATILITY_LOOKBACK:]]
            closes = np.array(closes, dtype=float)
            log_ret = np.diff(np.log(closes))
            log_ret = log_ret[np.isfinite(log_ret)]
            if len(log_ret) > 10:
                volatility_bp = np.std(log_ret) * 1e4  # basis points
        
        # --- EMA slopes: compute for each period ---
        ema_slopes = []
        trend_dir = 0
        if len(self.bar_history) >= max(EMA_PERIODS):
            all_closes = [b['close'] for b in self.bar_history]
            closes_arr = np.array(all_closes, dtype=float)
            
            signs = []  # Track sign of each slope
            for period in EMA_PERIODS:
                # Compute EMA over the full bar history
                alpha = 2.0 / (period + 1)
                # Use numpy for efficiency: recursive EMA from the start
                ema_vals = np.empty(len(closes_arr))
                ema_vals[0] = closes_arr[0]
                for i in range(1, len(closes_arr)):
                    ema_vals[i] = alpha * closes_arr[i] + (1 - alpha) * ema_vals[i - 1]
                
                # Slope: change in EMA over last `period` seconds, normalized
                # Use last value vs value `period` bars ago for a clean slope
                lookback = min(period, len(ema_vals) - 1)
                ema_now = ema_vals[-1]
                ema_prev = ema_vals[-1 - lookback]
                if ema_prev > 0:
                    slope_bp = (ema_now - ema_prev) / ema_prev * 1e4 / lookback  # bp per sec
                else:
                    slope_bp = 0.0
                
                ema_slopes.append((period, slope_bp))
                if abs(slope_bp) >= MIN_TREND_SLOPE_BP:
                    signs.append(1 if slope_bp > 0 else -1)
            
            # Determine trend direction from slopes that exceed threshold
            if len(signs) > 0:
                if all(s > 0 for s in signs):
                    trend_dir = 1   # All agreeing upward
                elif all(s < 0 for s in signs):
                    trend_dir = -1  # All agreeing downward
                # else: mixed or flat → 0
        
        # --- Coherence: SPY↔QQQ via Welch ---
        coherence_mean = None
        if (len(self.bar_history) >= COHERENCE_LOOKBACK and 
                len(self.qqq_bar_history) >= COHERENCE_LOOKBACK):
            spy_closes = [b['close'] for b in list(self.bar_history)[-COHERENCE_LOOKBACK:]]
            qqq_closes = [b['close'] for b in list(self.qqq_bar_history)[-COHERENCE_LOOKBACK:]]
            
            spy_arr = np.array(spy_closes, dtype=float)
            qqq_arr = np.array(qqq_closes, dtype=float)
            
            spy_ret = np.diff(np.log(spy_arr))
            qqq_ret = np.diff(np.log(qqq_arr))
            
            # Align lengths (bars may differ slightly)
            min_len = min(len(spy_ret), len(qqq_ret))
            if min_len >= COHERENCE_NPERSEG:
                spy_ret = spy_ret[-min_len:]
                qqq_ret = qqq_ret[-min_len:]
                
                # Remove non-finite
                valid = np.isfinite(spy_ret) & np.isfinite(qqq_ret)
                spy_ret = spy_ret[valid]
                qqq_ret = qqq_ret[valid]
                
                if len(spy_ret) >= COHERENCE_NPERSEG:
                    try:
                        freqs, coh = sci_signal.coherence(
                            spy_ret, qqq_ret, fs=1.0,
                            nperseg=COHERENCE_NPERSEG,
                            noverlap=COHERENCE_NOVERLAP,
                            window='hann'
                        )
                        # Mean coherence in tradeable frequency range
                        mask = (freqs > 0.001) & (freqs < 0.3)
                        if mask.sum() > 0:
                            coherence_mean = float(np.mean(coh[mask]))
                    except Exception:
                        pass  # Degenerate data, skip
        
        # --- Coherence: SPY↔XLF via Welch (sector coupling) ---
        xlf_coherence_mean = None
        if (len(self.bar_history) >= COHERENCE_LOOKBACK and
                len(self.xlf_bar_history) >= COHERENCE_LOOKBACK):
            spy_closes_xlf = [b['close'] for b in list(self.bar_history)[-COHERENCE_LOOKBACK:]]
            xlf_closes = [b['close'] for b in list(self.xlf_bar_history)[-COHERENCE_LOOKBACK:]]

            spy_arr_xlf = np.array(spy_closes_xlf, dtype=float)
            xlf_arr = np.array(xlf_closes, dtype=float)

            spy_ret_xlf = np.diff(np.log(spy_arr_xlf))
            xlf_ret = np.diff(np.log(xlf_arr))

            min_len_xlf = min(len(spy_ret_xlf), len(xlf_ret))
            if min_len_xlf >= COHERENCE_NPERSEG:
                spy_ret_xlf = spy_ret_xlf[-min_len_xlf:]
                xlf_ret = xlf_ret[-min_len_xlf:]

                valid_xlf = np.isfinite(spy_ret_xlf) & np.isfinite(xlf_ret)
                spy_ret_xlf = spy_ret_xlf[valid_xlf]
                xlf_ret = xlf_ret[valid_xlf]

                if len(spy_ret_xlf) >= COHERENCE_NPERSEG:
                    try:
                        freqs_xlf, coh_xlf = sci_signal.coherence(
                            spy_ret_xlf, xlf_ret, fs=1.0,
                            nperseg=COHERENCE_NPERSEG,
                            noverlap=COHERENCE_NOVERLAP,
                            window='hann'
                        )
                        mask_xlf = (freqs_xlf > 0.001) & (freqs_xlf < 0.3)
                        if mask_xlf.sum() > 0:
                            xlf_coherence_mean = float(np.mean(coh_xlf[mask_xlf]))
                    except Exception:
                        pass

        # Cache results
        self._spectral_cache_time = now
        self._cached_volatility = volatility_bp
        self._cached_ema_slopes = ema_slopes
        self._cached_trend_dir = trend_dir
        self._cached_coherence = coherence_mean
        self._cached_xlf_coherence = xlf_coherence_mean
        
        return (volatility_bp, ema_slopes, trend_dir, coherence_mean, xlf_coherence_mean)

    def _check_spectral_filters(self) -> tuple:
        """
        Check if current market conditions pass regime + coherence filters.
        
        Regime logic (σ + EMA slope):
          - Low σ (≤ MAX_VOLATILITY_BP)     → always ALLOW (calm market)
          - High σ + strong EMA trend       → ALLOW (trending, good for momentum)
          - High σ + flat/mixed EMA slopes  → BLOCK (choppy, bad for momentum)
        
        Returns: (pass_bool, reason_string)
          pass_bool = True  → OK to trade
          pass_bool = False → skip this entry
        """
        volatility_bp, ema_slopes, trend_dir, coherence_mean, xlf_coherence = \
            self._compute_spectral_filters()
        
        # Regime filter: σ + EMA slope compound check
        if volatility_bp is not None and volatility_bp > MAX_VOLATILITY_BP:
            # High volatility — only allow if there's a clear directional trend
            if trend_dir == 0:
                # No trend or mixed signals → choppy → block
                slopes_str = ", ".join(f"{p}s={s:.4f}" for p, s in ema_slopes) if ema_slopes else "N/A"
                return (False, f"Choppy: σ={volatility_bp:.2f}bp > {MAX_VOLATILITY_BP}bp but no trend "
                               f"(slopes: {slopes_str})")
            # trend_dir is +1 or -1 → trending, allow despite high σ
        
        # QQQ coherence filter (re-enabled Apr 23: Apr data shows QQQ>0.25 trades are net losers)
        if coherence_mean is not None and coherence_mean > MAX_QQQ_COHERENCE:
            return (False, f"High QQQ coherence: {coherence_mean:.3f} > {MAX_QQQ_COHERENCE}")

        # XLF coherence filter (SPY↔XLF: want LOW — high = risk-on/off regime)
        if xlf_coherence is not None and xlf_coherence > MAX_XLF_COHERENCE:
            return (False, f"High XLF coherence: {xlf_coherence:.3f} > {MAX_XLF_COHERENCE}")
        
        return (True, "")

    # =====================================================================
    # Options Chain Management
    # =====================================================================

    def _get_spy_options_contract(self, strike, opt_type, expiration):
        """Create an options contract for SPY."""
        contract = Contract()
        contract.symbol = 'SPY'
        contract.secType = 'OPT'
        contract.exchange = 'SMART'
        contract.currency = 'USD'
        contract.strike = float(strike)
        contract.right = 'C' if opt_type == 'call' else 'P'
        contract.multiplier = '100'
        # Use nearest 0DTE or 1DTE expiration
        contract.lastTradeDateOrContractMonth = expiration
        return contract

    def _get_expirations(self):
        """Get the next 3 trading-day expirations for SPY options.
        
        SPY has daily expirations Mon-Fri. We request 0DTE + next 2
        trading days to match what the backtester's snapshots contain,
        so find_best_option can pick the best delta across expirations.
        """
        today = date.today()
        expirations = []
        d = today
        for _ in range(10):  # Scan up to 10 calendar days
            if d.weekday() < 5:  # Mon-Fri
                expirations.append(d.strftime('%Y%m%d'))
            if len(expirations) >= 3:
                break
            d += timedelta(days=1)
        return expirations

    def _refresh_options_chain(self):
        """Request live options data for strikes near current SPY price.
        
        Requests multiple expirations (0DTE + next 2 trading days) so
        find_best_option can select the best delta match across all
        available expirations — matching backtester behavior.
        """
        if self.spy_price is None:
            return

        # Cancel old options subscriptions
        for req_id in list(self._options_req_ids.keys()):
            try:
                self.cancelMktData(req_id)
            except Exception:
                pass
        self._options_req_ids.clear()

        # Get next 3 trading-day expirations
        expirations = self._get_expirations()

        # Request strikes around current price
        # SPY has $1 strike increments
        # Use ±7 strikes to stay within 100 market data line limit:
        # 15 strikes × 2 sides × 3 expirations = 90 lines + 1 SPY = 91
        center = round(self.spy_price)
        strikes = range(center - 7, center + 8)  # ±$7

        with self._options_lock:
            self._pending_options.clear()

        for expiration in expirations:
            for strike in strikes:
                for opt_type in ['call', 'put']:
                    contract = self._get_spy_options_contract(strike, opt_type, expiration)
                    req_id = self._get_req_id()
                    self._options_req_ids[req_id] = {
                        'strike': strike,
                        'type': opt_type,
                        'expiration': expiration,
                    }
                    self.reqMktData(req_id, contract, '100,101,104,106', False, False, [])
                    # genericTickList: 100=optionVolume, 101=optionOI,
                    #                  104=historicalVol, 106=optionIV

        self.options_last_refresh = datetime.now()
        n_contracts = len(strikes) * 2 * len(expirations)
        exp_labels = ', '.join(expirations)
        self.logger.log(f"  📊 Refreshing options chain: {n_contracts} contracts "
                        f"around ${center} (exps: {exp_labels})")

    def _find_best_option(self, opt_type):
        """Find the best option using delta/mark ratio to choose expiration.

        Strategy:
        - Prefer 0DTE in the morning when time value is high (Δ/Mk low).
        - When 0DTE's Δ/Mk exceeds MAX_DELTA_MARK_RATIO (0.33), the contract
          is too fragile: a tiny SPY move causes outsized % premium loss.
          In that case, prefer 1+DTE which holds stable Δ/Mk all day.
        - Always fall back to whatever is available if the preferred DTE
          group has no candidates in the delta range.
        """
        with self._options_lock:
            candidates = []
            today_str = datetime.now().strftime('%Y%m%d')

            for (strike, otype, exp), data in self._pending_options.items():
                if otype != opt_type:
                    continue
                if 'delta' not in data or 'bid' not in data or 'ask' not in data:
                    continue
                if data['bid'] <= 0 or data['ask'] <= 0:
                    continue

                delta_abs = abs(data['delta'])
                mark = (data['bid'] + data['ask']) / 2

                if mark < 0.10:  # Skip near-worthless options
                    continue

                delta_mark_ratio = delta_abs / mark if mark > 0 else 999.0

                candidates.append({
                    'strike': strike,
                    'expiration': exp,
                    'bid': data['bid'],
                    'ask': data['ask'],
                    'mark': mark,
                    'delta': data['delta'],
                    'gamma': data.get('gamma', 0),
                    'vega': data.get('vega', 0),
                    'theta': data.get('theta', 0),
                    'iv': data.get('iv', 0),
                    'volume': data.get('volume', 0),
                    'delta_abs': delta_abs,
                    'delta_mark_ratio': delta_mark_ratio,
                    'is_0dte': (exp == today_str),
                })

            if not candidates:
                return None

            target_mid = (TARGET_DELTA_MIN + TARGET_DELTA_MAX) / 2

            def _best_in_group(group):
                """Return best delta-range match from a group of candidates."""
                in_range = [c for c in group
                            if TARGET_DELTA_MIN <= c['delta_abs'] <= TARGET_DELTA_MAX]
                if in_range:
                    return min(in_range, key=lambda c: abs(c['delta_abs'] - target_mid))
                return None

            # Split into 0DTE and 1+DTE groups
            dte0 = [c for c in candidates if c['is_0dte']]
            dte1 = [c for c in candidates if not c['is_0dte']]

            best_0dte = _best_in_group(dte0)
            best_1dte = _best_in_group(dte1)

            # Decision logic: check 0DTE's delta/mark ratio
            if best_0dte:
                ratio = best_0dte['delta_mark_ratio']
                if ratio <= MAX_DELTA_MARK_RATIO:
                    # 0DTE is healthy — use it (morning / high time value)
                    self.logger.log(f"  📅 0DTE selected: Δ/Mk={ratio:.3f} ≤ {MAX_DELTA_MARK_RATIO} "
                                    f"| mark=${best_0dte['mark']:.2f} δ={best_0dte['delta_abs']:.3f} "
                                    f"γ={best_0dte['gamma']:.4f}")
                    return best_0dte
                else:
                    # 0DTE is decaying — prefer 1+DTE if available
                    if best_1dte:
                        self.logger.log(f"  📅 1+DTE selected: 0DTE Δ/Mk={ratio:.3f} > {MAX_DELTA_MARK_RATIO} "
                                        f"→ switching to {best_1dte['expiration']} "
                                        f"| mark=${best_1dte['mark']:.2f} δ={best_1dte['delta_abs']:.3f} "
                                        f"Δ/Mk={best_1dte['delta_mark_ratio']:.3f}")
                        return best_1dte
                    else:
                        # No 1+DTE in delta range — reluctantly use 0DTE
                        self.logger.log(f"  📅 0DTE fallback: Δ/Mk={ratio:.3f} > {MAX_DELTA_MARK_RATIO} "
                                        f"but no 1+DTE in delta range — using 0DTE anyway")
                        return best_0dte
            elif best_1dte:
                # No 0DTE available at all — use 1+DTE
                self.logger.log(f"  📅 1+DTE only: no 0DTE candidates in delta range "
                                f"| mark=${best_1dte['mark']:.2f} δ={best_1dte['delta_abs']:.3f} "
                                f"Δ/Mk={best_1dte['delta_mark_ratio']:.3f}")
                return best_1dte
            else:
                # Nothing in delta range — fall back to closest delta across all
                best = min(candidates, key=lambda c: abs(c['delta_abs'] - target_mid))
                self.logger.log(f"  📅 Fallback (no delta-range match): "
                                f"exp={best['expiration']} δ={best['delta_abs']:.3f} "
                                f"Δ/Mk={best['delta_mark_ratio']:.3f}")
                return best

    def _find_option_for_position(self):
        """Look up the SAME contract (strike+type+expiration) we entered from the live chain.

        Unlike _find_best_option which picks whatever has the best delta,
        this returns current pricing for the exact contract in our position.
        """
        if not self.position:
            return None
        pos = self.position
        target_strike = pos['strike']
        opt_type = pos['direction']
        expiration = pos.get('expiration', '')

        with self._options_lock:
            key = (target_strike, opt_type, expiration)
            data = self._pending_options.get(key)
            if data is None:
                return None

            # Prefer bid/ask midpoint, fall back to 'last' trade price
            bid = data.get('bid', 0)
            ask = data.get('ask', 0)
            last = data.get('last', 0)

            if bid > 0 and ask > 0:
                mark = (bid + ask) / 2
            elif last > 0:
                # Streaming bid/ask dropped but we have a last trade
                mark = last
                bid = bid if bid > 0 else last
                ask = ask if ask > 0 else last
            else:
                return None

            return {
                'strike': target_strike,
                'expiration': expiration,
                'bid': bid,
                'ask': ask,
                'mark': mark,
                'delta': data.get('delta', 0),
                'gamma': data.get('gamma', 0),
                'vega': data.get('vega', 0),
                'theta': data.get('theta', 0),
                'iv': data.get('iv', 0),
                'volume': data.get('volume', 0),
            }

    # =====================================================================
    # Order Execution
    # =====================================================================

    def _submit_order(self, contract, action, quantity, description):
        """Submit a market order via Webull paper trading API.

        Uses paper-trading-only endpoints — cannot place live orders.
        Paper orders fill instantly (simulated), so we poll order status
        immediately after submission.
        """
        if self.args.dry_run:
            self.logger.log(f"  🔇 DRY RUN: Would {action} {quantity} {contract.symbol} "
                            f"${contract.strike} {contract.right} — {description}")
            return None

        # Map IBKR contract fields to Webull parameters
        option_type = 'CALL' if contract.right == 'C' else 'PUT'
        side = action  # 'BUY' or 'SELL'
        expiration = contract.lastTradeDateOrContractMonth  # YYYYMMDD format

        if self._wb_account_id is None:
            self.logger.log("  ✗ Webull paper account not initialized — cannot place order")
            return None

        # Try limit order first with wide buffer, fall back to market order.
        # Webull paper uses its own pricing which can differ from IBKR — wide
        # buffer helps but may still get "price deviation" on fast-moving 0DTE.
        current_option = (self.best_call if contract.right == 'C' else self.best_put)
        if current_option and current_option.get('mark', 0) > 0:
            mark = current_option['mark']
            ask = current_option.get('ask', mark)
            bid = current_option.get('bid', mark)
            if action == 'BUY':
                lmt_price = round(ask * 1.10, 2)  # 10% above ask
            else:
                lmt_price = round(bid * 0.90, 2)  # 10% below bid
        else:
            lmt_price = None

        result = None
        if lmt_price is not None:
            result = self._webull_place_option_order(
                symbol='SPY',
                strike=contract.strike,
                expiration=expiration,
                option_type=option_type,
                side=side,
                quantity=quantity,
                order_type='LMT',
                lmt_price=lmt_price
            )

        # Fallback: market order if limit was rejected or no mark price
        if result is None:
            self.logger.log(f"  ↻ Retrying as MKT order (paper trading)")
            result = self._webull_place_option_order(
                symbol='SPY',
                strike=contract.strike,
                expiration=expiration,
                option_type=option_type,
                side=side,
                quantity=quantity,
                order_type='MKT',
                lmt_price=None
            )

        if result is None:
            return None

        order_id = result.get('orderId') or result.get('data', {}).get('orderId') or str(uuid.uuid4().hex)

        # Track in pending_orders
        self.pending_orders[order_id] = {
            'action': action,
            'quantity': quantity,
            'contract': contract,
            'description': description,
            'time': datetime.now(),
        }

        # Poll for fill with timeout — cancel if not filled within 10 seconds
        fill_price = None
        cancel_timeout = 10  # seconds
        poll_interval = 0.5
        elapsed = 0

        while elapsed < cancel_timeout:
            time.sleep(poll_interval)
            elapsed += poll_interval
            fill_price = self._poll_paper_fill(order_id, contract, action)
            if fill_price and fill_price > 0:
                break

        if fill_price and fill_price > 0:
            self._on_fill(order_id, fill_price, quantity)
        else:
            # Cancel unfilled order
            self.logger.log(f"  ⚠ Order not filled within {cancel_timeout}s — cancelling")
            self._webull_cancel_order(order_id)
            self.pending_orders.pop(order_id, None)
            return None

        return order_id

    def _poll_paper_fill(self, order_id, contract, action):
        """Check paper account orders for fill price after order placement."""
        try:
            headers = self._wb_build_headers(include_trade_token=True, include_time=True)
            resp = http_requests.get(
                f'{_WEBULL_PAPER_URL}/paper/1/acc/{self._wb_account_id}',
                headers=headers,
                timeout=10
            )
            account = resp.json()

            # Check open orders for our order
            for order in account.get('openOrders', []):
                if str(order.get('orderId')) == str(order_id):
                    avg_price = float(order.get('avgFilledPrice', 0) or 0)
                    if avg_price > 0:
                        return avg_price

            # If not in open orders, check positions for the fill
            # (paper MKT orders fill instantly and move to positions)
            for pos in account.get('positions', []):
                ticker = pos.get('ticker', {})
                if (ticker.get('derivativeStatus') is not None and
                        abs(float(ticker.get('strikePrice', 0)) - float(contract.strike)) < 0.01):
                    cost = float(pos.get('costPrice', 0))
                    if cost > 0 and action == 'BUY':
                        self.logger.log(f"  ✅ Webull paper fill: ${cost:.2f}")
                        return cost

        except Exception as e:
            self.logger.log(f"  ⚠ Paper fill poll error: {e}")
        return None

    def _on_fill(self, order_id, fill_price, quantity):
        """Handle order fill — update position state."""
        info = self.pending_orders.get(order_id)
        if info is None:
            return

        if info['action'] == 'BUY' and not self.in_trade:
            # Entry fill
            self.in_trade = True
            opt_data = self.best_call if self.position and self.position.get('direction') == 'call' else self.best_put

            # Get current bid/ask for the option at fill time
            entry_bid = opt_data['bid'] if opt_data else fill_price
            entry_ask = opt_data['ask'] if opt_data else fill_price
            entry_mark = opt_data['mark'] if opt_data else fill_price

            self.position.update({
                'entry_fill': fill_price,
                'entry_bid': entry_bid,
                'entry_ask': entry_ask,
                'entry_mark': entry_mark,
                'contracts': quantity,
                'order_id': order_id,
            })
            self.logger.log(
                f"  ✅ POSITION OPEN: {self.position['direction'].upper()} "
                f"SPY ${self.position['strike']} | {quantity} contracts @ ${fill_price:.2f} "
                f"(mark=${entry_mark:.2f}, slip=${fill_price - entry_mark:+.2f})"
            )

        elif info['action'] == 'SELL' and self.in_trade:
            # Exit fill
            pos = self.position
            entry_fill = pos['entry_fill']
            exit_fill = fill_price
            contracts = pos['contracts']

            # Get current bid/ask for the same contract we traded
            opt = self._find_option_for_position()
            exit_bid = opt['bid'] if opt else fill_price
            exit_ask = opt['ask'] if opt else fill_price
            exit_mark = opt['mark'] if opt else fill_price

            pnl_pct = ((exit_fill - entry_fill) / entry_fill) * 100
            gross_pnl = (exit_fill - entry_fill) * 100 * contracts
            # Commission
            commission = 0.65 * contracts * 2  # Round trip
            net_pnl = gross_pnl - commission

            hold_seconds = (datetime.now() - pos['entry_time']).total_seconds()

            self.capital += net_pnl
            self.total_pnl += net_pnl
            self.total_trades += 1
            if net_pnl > 0:
                self.wins += 1
            else:
                self.losses += 1

            win_str = "✅ WIN" if net_pnl > 0 else "❌ LOSS"
            self.logger.log(
                f"  {win_str}: {pos['direction'].upper()} SPY ${pos['strike']} | "
                f"${entry_fill:.2f} → ${exit_fill:.2f} ({pnl_pct:+.1f}%) | "
                f"{contracts}x | Net P&L: ${net_pnl:+,.0f} | Hold: {hold_seconds:.0f}s | "
                f"{pos.get('exit_reason', '?')}"
            )
            self.logger.log(
                f"       Capital: ${self.capital:,.0f} | "
                f"Trades: {self.total_trades} | W/L: {self.wins}/{self.losses} | "
                f"Total P&L: ${self.total_pnl:+,.0f}"
            )

            # Log trade
            self.logger.log_trade({
                'entry_time': pos['entry_time'].strftime('%H:%M:%S'),
                'exit_time': datetime.now().strftime('%H:%M:%S'),
                'hold_seconds': hold_seconds,
                'direction': pos['direction'],
                'spy_entry': pos['entry_spy'],
                'spy_exit': self.spy_price,
                'strike': pos['strike'],
                'expiration': pos.get('expiration', ''),
                'entry_bid': pos['entry_bid'],
                'entry_ask': pos['entry_ask'],
                'entry_mark': pos['entry_mark'],
                'entry_fill': entry_fill,
                'exit_bid': exit_bid,
                'exit_ask': exit_ask,
                'exit_mark': exit_mark,
                'exit_fill': exit_fill,
                'contracts': contracts,
                'gross_pnl': f'{gross_pnl:.2f}',
                'net_pnl': f'{net_pnl:.2f}',
                'pnl_pct': f'{pnl_pct:.2f}',
                'signal_strength': f'{pos["signal"]:.3f}',
                'entry_delta': f'{pos["entry_delta"]:.4f}',
                'entry_gamma': f'{pos["entry_gamma"]:.4f}',
                'entry_iv': f'{pos["entry_iv"]:.4f}',
                'entry_delta_mark_ratio': f'{pos.get("entry_delta_mark_ratio", 0):.4f}',
                'exit_reason': pos.get('exit_reason', ''),
                'slippage_entry': f'{entry_fill - pos["entry_mark"]:.4f}',
                'slippage_exit': f'{exit_fill - exit_mark:.4f}',
            })

            self.in_trade = False
            self.last_exit_time = datetime.now()
            self.position = None

        del self.pending_orders[order_id]

    # =====================================================================
    # Signal Evaluation (runs every second)
    # =====================================================================

    def _evaluate_signal(self):
        """Core strategy loop — called every second."""
        self._gate_debug_calls += 1

        if self.spy_price is None:
            self._gate_counts['no_spy_price'] += 1
            return

        now = datetime.now()

        # Periodic gate diagnostic — dump every 60 calls (~60 seconds)
        if self._gate_debug_calls % 60 == 0:
            now_et = now.astimezone(ZoneInfo('America/New_York'))
            self.logger.log(
                f"  🔍 GATE DIAG (call #{self._gate_debug_calls}) | "
                f"ET={now_et.strftime('%H:%M:%S')} | "
                f"spy=${self.spy_price:.2f} | "
                f"bars={len(self.bar_history)}/{MOMENTUM_LOOKBACK} | "
                f"opts_pending={len(self._pending_options)} | "
                f"in_trade={self.in_trade} | "
                f"gates: {self._gate_counts}"
            )

        # ---- EXIT LOGIC ----
        if self.in_trade and self.position:
            pos = self.position

            # Check if we have a fill yet
            if 'entry_fill' not in pos:
                # Still waiting for entry fill
                # Timeout after 10 seconds
                if (now - pos['entry_time']).total_seconds() > 10:
                    self.logger.log("  ⚠ Entry order not filled in 10s, abandoning")
                    self.in_trade = False
                    self.position = None
                return

            seconds_held = (now - pos['entry_time']).total_seconds()

            # Get current mark price from Webull (primary) or IBKR (fallback)
            current_mark = None

            # Primary: poll Webull for live position mark
            if self._wb_account_id is not None and not self.args.dry_run:
                webull_mark = self._webull_get_position_mark()
                if webull_mark is not None and webull_mark > 0:
                    current_mark = webull_mark

            # Fallback: use IBKR options chain data (always available for greeks/scanning)
            if current_mark is None:
                current_option = self._find_option_for_position()
                if current_option is not None:
                    current_mark = current_option['mark']

            # Last resort: use cached mark
            if current_mark is None:
                last_mark = pos.get('last_known_mark')
                if last_mark is not None:
                    current_mark = last_mark
                else:
                    # Truly no pricing — can only enforce time limit
                    if seconds_held > HOLD_SECONDS:
                        pos['exit_reason'] = f"Time Limit ({HOLD_SECONDS}s) — no pricing"
                        self._exit_position()
                    return

            entry_fill = pos['entry_fill']
            pnl_pct = ((current_mark - entry_fill) / entry_fill) * 100

            # Track last known good mark for fallback
            pos['last_known_mark'] = current_mark

            # Update peak P&L for trailing stop
            peak = pos.get('peak_pnl_pct', 0.0)
            if pnl_pct > peak:
                pos['peak_pnl_pct'] = pnl_pct
                peak = pnl_pct

            # Check exit conditions
            if pnl_pct >= PROFIT_TARGET_PCT:
                pos['exit_reason'] = f"Profit Target ({pnl_pct:.1f}%)"
                self._exit_position()
            elif pnl_pct <= -STOP_LOSS_PCT and seconds_held >= STOP_LOSS_DELAY_SEC:
                pos['exit_reason'] = f"Stop Loss ({pnl_pct:.1f}%)"
                self._exit_position()
            elif peak >= TRAILING_STOP_PCT and (peak - pnl_pct) >= TRAILING_STOP_PCT:
                pos['exit_reason'] = f"Trailing Stop (peak {peak:+.1f}% -> {pnl_pct:+.1f}%)"
                self._exit_position()
            elif seconds_held >= HOLD_SECONDS:
                pos['exit_reason'] = f"Time Limit ({seconds_held:.0f}s, P&L {pnl_pct:+.1f}%)"
                self._exit_position()

            return  # Don't evaluate entries while in trade

        # ---- ENTRY LOGIC ----

        # Trading window check
        now_et = now.astimezone(ZoneInfo('America/New_York'))  # Approximate ET (UTC-5 = EST; EDT = UTC-4, off by 1hr during DST)
        if now_et.hour < TRADING_START_HOUR_ET or now_et.hour >= TRADING_END_HOUR_ET:
            self._gate_counts['outside_window'] += 1
            return
        if now_et.hour == TRADING_START_HOUR_ET and now_et.minute < TRADING_START_MIN_ET:
            self._gate_counts['outside_window'] += 1
            return

        # Cooldown
        if self.last_exit_time is not None:
            if (now - self.last_exit_time).total_seconds() < COOLDOWN_SECONDS:
                self._gate_counts['cooldown'] += 1
                return

        # Regime + coherence filters
        spectral_ok, spectral_reason = self._check_spectral_filters()
        if not spectral_ok:
            self._gate_counts['spectral'] += 1
            self._spectral_skips += 1
            # Log every 30th skip to avoid spam
            if self._spectral_skips % 30 == 1:
                vol_bp = self._cached_volatility
                coh = self._cached_coherence
                xlf_coh = self._cached_xlf_coherence
                slopes = self._cached_ema_slopes
                trend = self._cached_trend_dir
                slopes_str = ", ".join(f"{p}s={s:.4f}" for p, s in slopes) if slopes else "N/A"
                trend_str = {1: "↑UP", -1: "↓DN", 0: "—FLAT"}[trend] if trend is not None else "N/A"
                vol_str = f"σ={vol_bp:.2f}bp" if vol_bp is not None else "σ=N/A"
                self.logger.log(f"  🔬 Regime skip #{self._spectral_skips}: {spectral_reason} "
                                f"({vol_str}, trend={trend_str}, {slopes_str}, "
                                f"coh={coh if coh is not None else 'N/A'}, "
                                f"xlf_coh={xlf_coh if xlf_coh is not None else 'N/A'})")
            return

        # Need enough bars for momentum
        if len(self.bar_history) < MOMENTUM_LOOKBACK:
            self._gate_counts['not_enough_bars'] += 1
            return

        # Momentum calculation (6 min lookback, sample every 60s)
        recent_bars = list(self.bar_history)[-MOMENTUM_LOOKBACK:]
        recent_prices = [b['close'] for b in recent_bars]
        price_samples = recent_prices[::60]  # Every 60 seconds
        if len(price_samples) < 2:
            self._gate_counts['not_enough_bars'] += 1
            return

        roc = (price_samples[-1] - price_samples[0]) / price_samples[0] * 100
        direction = 'call' if roc >= 0 else 'put'

        # Find best option for this direction
        current_option = self._find_best_option(direction)
        if current_option is None:
            self._gate_counts['no_option'] += 1
            if self._gate_counts['no_option'] % 30 == 1:
                total_pending = len(self._pending_options)
                typed = sum(1 for (_, ot, _) in self._pending_options if ot == direction)
                with self._options_lock:
                    has_delta = sum(1 for v in self._pending_options.values() if 'delta' in v)
                self.logger.log(
                    f"  ⚠ _find_best_option('{direction}') returned None "
                    f"(total_pending={total_pending}, {direction}_contracts={typed}, "
                    f"have_delta={has_delta}, last_refresh="
                    f"{self.options_last_refresh.strftime('%H:%M:%S') if self.options_last_refresh else 'never'})"
                )
            return

        # Track IV
        if current_option.get('iv', 0) > 0:
            self.recent_ivs.append(current_option['iv'])

        recent_iv_low = min(self.recent_ivs) if self.recent_ivs else current_option.get('iv', 0.15)
        recent_iv_high = max(self.recent_ivs) if self.recent_ivs else current_option.get('iv', 0.15)

        # Estimate liquidity
        hour = now_et.hour
        if 10 <= hour < 15:
            volume = current_option.get('volume', 8000)
            open_interest = 15000
        else:
            volume = current_option.get('volume', 3000)
            open_interest = 8000

        # DTE
        exp_str = current_option.get('expiration', date.today().strftime('%Y%m%d'))
        exp_date = datetime.strptime(exp_str, '%Y%m%d')
        dte = max((exp_date - datetime.now()).total_seconds() / 86400, 0.01)

        # Multi-factor signal
        signal_strength, factors, calc_direction = calculate_multi_factor_signal(
            delta=current_option['delta'],
            gamma=current_option['gamma'],
            spot_price=self.spy_price,
            recent_prices=price_samples,
            bid=current_option['bid'],
            ask=current_option['ask'],
            mark=current_option['mark'],
            volume=volume,
            open_interest=open_interest,
            current_iv=current_option.get('iv', 0.15),
            recent_iv_low=recent_iv_low,
            recent_iv_high=recent_iv_high,
            dte=dte,
        )

        # Indicator boost
        self._compute_indicators()
        indicator_boosted = False
        if self.indicator_signal == 1:
            signal_strength = min(signal_strength * 1.15, 1.0)
            indicator_boosted = True

        # Log signal
        action = 'SKIP'
        reason = ''
        if signal_strength < MIN_SIGNAL_THRESHOLD:
            action = 'BELOW_THRESHOLD'
            reason = f'{signal_strength:.3f} < {MIN_SIGNAL_THRESHOLD}'
        else:
            action = 'ENTRY'
            reason = f'signal={signal_strength:.3f}'

        self.logger.log_signal({
            'time': now.strftime('%H:%M:%S'),
            'spy_price': f'{self.spy_price:.2f}',
            'direction': direction,
            'signal_strength': f'{signal_strength:.3f}',
            'delta_score': f'{factors["delta"]:.3f}',
            'gamma_score': f'{factors["gamma"]:.3f}',
            'momentum_score': f'{factors["momentum"]:.3f}',
            'spread_score': f'{factors["spread"]:.3f}',
            'liquidity_score': f'{factors["liquidity"]:.3f}',
            'iv_score': f'{factors["iv_expansion"]:.3f}',
            'indicator_boost': '1' if indicator_boosted else '0',
            'volatility_bp': f'{self._cached_volatility:.3f}' if self._cached_volatility is not None else '',
            'ema_trend': str(self._cached_trend_dir) if self._cached_trend_dir is not None else '',
            'ema_slopes': "|".join(f"{p}:{s:.4f}" for p, s in self._cached_ema_slopes) if self._cached_ema_slopes else '',
            'coherence': f'{self._cached_coherence:.3f}' if self._cached_coherence is not None else '',
            'xlf_coherence': f'{self._cached_xlf_coherence:.3f}' if self._cached_xlf_coherence is not None else '',
            'action': action,
            'reason': reason,
        })

        if signal_strength < MIN_SIGNAL_THRESHOLD:
            self._gate_counts['below_threshold'] += 1
            return

        # DTE selection is now handled in _find_best_option() via delta/mark ratio.
        # No separate signal gate for 1+DTE — the bot dynamically picks expiration
        # based on 0DTE contract health, not signal strength.

        # Position sizing
        signal_range = 1.0 - MIN_SIGNAL_THRESHOLD
        signal_normalized = (signal_strength - MIN_SIGNAL_THRESHOLD) / signal_range
        position_pct = MIN_POSITION_PCT + (MAX_POSITION_PCT - MIN_POSITION_PCT) * signal_normalized
        position_pct = min(position_pct, MAX_POSITION_PCT)

        position_value = self.capital * (position_pct / 100)
        contracts = int(position_value / (current_option['mark'] * 100))

        if contracts < 1:
            self._gate_counts['zero_contracts'] += 1
            self.logger.log(f"  ⚠ Signal {signal_strength:.3f} but 0 contracts "
                            f"(mark=${current_option['mark']:.2f}, "
                            f"alloc=${position_value:.0f})")
            return

        # Store best option reference for fill handler
        if direction == 'call':
            self.best_call = current_option
        else:
            self.best_put = current_option

        # Set up position (pre-fill)
        self.position = {
            'direction': direction,
            'strike': current_option['strike'],
            'expiration': current_option.get('expiration', ''),
            'entry_time': now,
            'entry_spy': self.spy_price,
            'entry_delta': current_option['delta'],
            'entry_gamma': current_option['gamma'],
            'entry_iv': current_option.get('iv', 0),
            'entry_delta_mark_ratio': current_option.get('delta_mark_ratio', 0),
            'signal': signal_strength,
        }

        # Build options contract for order
        opt_contract = self._get_spy_options_contract(
            current_option['strike'],
            direction,
            current_option.get('expiration', date.today().strftime('%Y%m%d'))
        )

        self.logger.log(
            f"  🎯 SIGNAL: {direction.upper()} | SPY ${self.spy_price:.2f} | "
            f"Strike ${current_option['strike']} | Exp {current_option.get('expiration', '?')} | "
            f"Signal {signal_strength:.3f} | "
            f"Delta {current_option['delta']:.2f} | Mark ${current_option['mark']:.2f} | "
            f"Δ/Mk {current_option.get('delta_mark_ratio', 0):.3f} | "
            f"{contracts} contracts | {'BOOST' if indicator_boosted else ''}"
        )

        if self.args.dry_run:
            # Simulate fill at mark for dry-run
            self.in_trade = True
            self.position.update({
                'entry_fill': current_option['mark'],
                'entry_bid': current_option['bid'],
                'entry_ask': current_option['ask'],
                'entry_mark': current_option['mark'],
                'contracts': contracts,
            })
        else:
            self._submit_order(opt_contract, 'BUY', contracts,
                               f"Entry {direction.upper()} ${current_option['strike']}")

    def _exit_position(self):
        """Submit exit order for current position."""
        if not self.in_trade or self.position is None:
            return

        pos = self.position
        self.logger.log(
            f"  🚪 EXIT: {pos.get('exit_reason', 'manual')} | "
            f"{pos['direction'].upper()} ${pos['strike']}"
        )

        if self.args.dry_run:
            # Simulate exit at current mark for the SAME contract we entered
            current_option = self._find_option_for_position()
            if current_option:
                exit_price = current_option['mark']
            elif pos.get('last_known_mark') is not None:
                exit_price = pos['last_known_mark']  # Use last good mark
                self.logger.log(f"  ⚠ No live pricing — using last known mark ${exit_price:.2f}")
            else:
                exit_price = pos['entry_fill']  # Truly no data — flat
                self.logger.log(f"  ⚠ No pricing at all — exiting flat at entry ${exit_price:.2f}")

            entry_fill = pos['entry_fill']
            contracts = pos['contracts']
            pnl_pct = ((exit_price - entry_fill) / entry_fill) * 100

            # Cap at targets like backtester
            if 'Profit Target' in pos.get('exit_reason', ''):
                pnl_pct = min(pnl_pct, PROFIT_TARGET_PCT)
                exit_price = entry_fill * (1 + PROFIT_TARGET_PCT / 100)
            elif 'Stop Loss' in pos.get('exit_reason', ''):
                pnl_pct = max(pnl_pct, -STOP_LOSS_PCT)
                exit_price = entry_fill * (1 - STOP_LOSS_PCT / 100)
            elif 'Trailing Stop' in pos.get('exit_reason', ''):
                # Exit at peak minus trailing stop distance
                peak = pos.get('peak_pnl_pct', 0.0)
                trailing_exit_pct = peak - TRAILING_STOP_PCT
                pnl_pct = trailing_exit_pct
                exit_price = entry_fill * (1 + trailing_exit_pct / 100)

            gross_pnl = (exit_price - entry_fill) * 100 * contracts
            commission = 0.65 * contracts * 2
            net_pnl = gross_pnl - commission

            self.capital += net_pnl
            self.total_pnl += net_pnl
            self.total_trades += 1
            if net_pnl > 0:
                self.wins += 1
            else:
                self.losses += 1

            hold_seconds = (datetime.now() - pos['entry_time']).total_seconds()
            win_str = "✅ WIN" if net_pnl > 0 else "❌ LOSS"
            self.logger.log(
                f"  {win_str}: ${entry_fill:.2f} → ${exit_price:.2f} ({pnl_pct:+.1f}%) | "
                f"{contracts}x | Net: ${net_pnl:+,.0f} | Hold: {hold_seconds:.0f}s"
            )
            self.logger.log(
                f"       Capital: ${self.capital:,.0f} | "
                f"Trades: {self.total_trades} | W/L: {self.wins}/{self.losses} | "
                f"Total P&L: ${self.total_pnl:+,.0f}"
            )

            # Log trade
            self.logger.log_trade({
                'entry_time': pos['entry_time'].strftime('%H:%M:%S'),
                'exit_time': datetime.now().strftime('%H:%M:%S'),
                'hold_seconds': hold_seconds,
                'direction': pos['direction'],
                'spy_entry': pos['entry_spy'],
                'spy_exit': self.spy_price,
                'strike': pos['strike'],
                'expiration': pos.get('expiration', ''),
                'entry_bid': pos['entry_bid'],
                'entry_ask': pos['entry_ask'],
                'entry_mark': pos['entry_mark'],
                'entry_fill': entry_fill,
                'exit_bid': current_option['bid'] if current_option else '',
                'exit_ask': current_option['ask'] if current_option else '',
                'exit_mark': current_option['mark'] if current_option else exit_price,
                'exit_fill': exit_price,
                'contracts': contracts,
                'gross_pnl': f'{gross_pnl:.2f}',
                'net_pnl': f'{net_pnl:.2f}',
                'pnl_pct': f'{pnl_pct:.2f}',
                'signal_strength': f'{pos["signal"]:.3f}',
                'entry_delta': f'{pos["entry_delta"]:.4f}',
                'entry_gamma': f'{pos["entry_gamma"]:.4f}',
                'entry_iv': f'{pos["entry_iv"]:.4f}',
                'entry_delta_mark_ratio': f'{pos.get("entry_delta_mark_ratio", 0):.4f}',
                'exit_reason': pos.get('exit_reason', ''),
                'slippage_entry': '0',
                'slippage_exit': '0',
            })

            self.in_trade = False
            self.last_exit_time = datetime.now()
            self.position = None
        else:
            # Real order
            opt_contract = self._get_spy_options_contract(
                pos['strike'],
                pos['direction'],
                pos.get('expiration', date.today().strftime('%Y%m%d'))
            )
            self._submit_order(opt_contract, 'SELL', pos['contracts'],
                               f"Exit {pos.get('exit_reason', '')}")

    # =====================================================================
    # Main Loop
    # =====================================================================

    def _is_within_trading_hours(self):
        """Check if we're still within the window where the bot should run.
        
        Returns True if current time (ET) is before TRADING_END_HOUR_ET.
        Used to decide whether to attempt reconnection after a disconnect.
        """
        now_et = datetime.now(ZoneInfo('America/New_York'))
        if now_et.hour >= TRADING_END_HOUR_ET:
            return False
        return True

    # =====================================================================
    # Webull Paper Trading Integration (REST API — no SDK needed)
    # =====================================================================

    def _wb_build_headers(self, include_trade_token=False, include_time=False):
        """Build request headers for Webull API calls."""
        headers = dict(self._wb_headers)
        headers['did'] = self._wb_did
        headers['access_token'] = self._wb_access_token
        headers['reqid'] = uuid.uuid4().hex
        if include_trade_token:
            headers['t_token'] = self._wb_trade_token
        if include_time:
            headers['t_time'] = str(round(time.time() * 1000))
        return headers

    def _init_webull(self):
        """Login to Webull and get paper trading account ID.

        Flow: login -> get trade token -> get paper account ID.
        Returns True if ready, False on failure.
        """
        # Step 1: Get access token — prefer browser token, fall back to login
        if WEBULL_ACCESS_TOKEN:
            self._wb_access_token = WEBULL_ACCESS_TOKEN
            self.logger.log("  ✓ Webull using browser access token")
        elif WEBULL_USERNAME and WEBULL_PASSWORD:
            try:
                password_hash = hashlib.md5(
                    ('wl_app-a&b@!423^' + WEBULL_PASSWORD).encode('utf-8')
                ).hexdigest()

                account_type = '2' if '@' in WEBULL_USERNAME else '1'

                login_data = {
                    'account': WEBULL_USERNAME,
                    'accountType': account_type,
                    'deviceId': self._wb_did,
                    'deviceName': 'paper_trader_bot',
                    'grade': 1,
                    'pwd': password_hash,
                    'regionId': 6,
                }

                resp = http_requests.post(
                    f'{_WEBULL_USER_URL}/user/v1/login/account/v2',
                    json=login_data,
                    headers=self._wb_build_headers(),
                    timeout=15
                )
                result = resp.json()

                if 'accessToken' not in result:
                    self.logger.log(f"  ✗ Webull login failed: {result.get('msg', result)}")
                    return False

                self._wb_access_token = result['accessToken']
                self.logger.log("  ✓ Webull login successful")

            except Exception as e:
                self.logger.log(f"  ✗ Webull login error: {e}")
                return False
        else:
            self.logger.log("  ⚠ Webull credentials not set — need WEBULL_ACCESS_TOKEN "
                           "(from browser) or WEBULL_USERNAME + WEBULL_PASSWORD")
            return False

        # Step 2: Trade token — skip for now (not needed for paper trading)
        # The trade token endpoints return 404 with current API version

        # Step 3: Get paper account ID
        try:
            headers = self._wb_build_headers()
            resp = http_requests.get(
                f'{_WEBULL_PAPER_URL}/myaccounts/true',
                headers=headers,
                timeout=15
            )
            result = resp.json()
            if result and len(result) > 0 and 'id' in result[0]:
                self._wb_account_id = result[0]['id']
                self.logger.log(f"  ✓ Webull paper account ID: {self._wb_account_id}")
            else:
                self.logger.log(f"  ✗ Could not get paper account ID: {result}")
                return False
        except Exception as e:
            self.logger.log(f"  ✗ Paper account error: {e}")
            return False

        # Step 4: Look up SPY stock ticker ID (needed in order placement URL)
        spy_tid = self._wb_get_ticker_id('SPY')
        if spy_tid:
            self._wb_spy_stock_tid = spy_tid
            self.logger.log(f"  ✓ SPY stock ticker ID: {self._wb_spy_stock_tid}")
        else:
            self.logger.log("  ⚠ Could not look up SPY ticker ID — orders will fail")
            return False

        return True

    def _wb_get_ticker_id(self, symbol):
        """Look up Webull's internal ticker ID for a symbol (e.g. 'SPY' -> 913243251)."""
        try:
            headers = self._wb_build_headers()
            resp = http_requests.get(
                f'{_WEBULL_OPTION_URL}/search/pc/tickers',
                params={'keyword': symbol, 'pageIndex': 1, 'pageSize': 1},
                headers=headers,
                timeout=10
            )
            result = resp.json()
            data = result.get('data', [])
            if data and len(data) > 0:
                return data[0].get('tickerId')
        except Exception as e:
            self.logger.log(f"  ⚠ Webull ticker lookup error: {e}")
        return None

    def _wb_get_option_id(self, symbol, strike, expiration, option_type):
        """Look up Webull's internal option ticker ID for a specific contract.

        Args:
            symbol: 'SPY'
            strike: float strike price
            expiration: str 'YYYYMMDD' or 'YYYY-MM-DD'
            option_type: 'CALL' or 'PUT' (or 'C'/'P')
        Returns:
            int tickerId for the option, or None
        """
        # Normalize expiration to YYYY-MM-DD
        if len(expiration) == 8 and '-' not in expiration:
            exp_date = f"{expiration[:4]}-{expiration[4:6]}-{expiration[6:]}"
        else:
            exp_date = expiration

        # Normalize option type
        direction = 'call' if option_type.upper() in ('CALL', 'C') else 'put'

        try:
            stock_tid = self._wb_get_ticker_id(symbol)
            if not stock_tid:
                return None

            headers = self._wb_build_headers()

            # Get options chain for this expiration
            data = {
                'count': -1,
                'direction': direction,
                'tickerId': stock_tid,
            }
            resp = http_requests.post(
                f'{_WEBULL_OPTION_URL}/quote/option/strategy/list',
                json=data,
                headers=headers,
                timeout=10
            )
            result = resp.json()

            # Search through expiration dates for matching contract
            for exp_entry in result.get('expireDateList', []):
                if str(exp_entry.get('from', {}).get('date', '')) == exp_date:
                    for opt in exp_entry.get('data', []):
                        if (abs(float(opt.get('strikePrice', 0)) - float(strike)) < 0.01 and
                                opt.get('direction', '').lower() == direction):
                            return opt.get('tickerId')

        except Exception as e:
            self.logger.log(f"  ⚠ Webull option ID lookup error: {e}")
        return None

    def _webull_place_option_order(self, symbol, strike, expiration, option_type,
                                    side, quantity, order_type='LMT', lmt_price=None):
        """Place an options order on Webull paper trading.

        Uses the paper-trading-only endpoint — cannot place live orders.

        Returns:
            dict with order response (including orderId), or None on failure.
        """
        if self._wb_account_id is None:
            self.logger.log("  ✗ Webull paper account not initialized")
            return None

        # Look up the option's Webull ticker ID
        option_tid = self._wb_get_option_id(symbol, strike, expiration, option_type)
        if option_tid is None:
            self.logger.log(f"  ✗ Could not find Webull ticker for SPY ${strike} "
                           f"{option_type} exp={expiration}")
            return None

        headers = self._wb_build_headers(include_trade_token=True, include_time=True)

        # Build order payload matching Webull paper trading format
        # (flat structure, not nested 'orders' array)
        data = {
            'tickerId': int(option_tid),
            'tickerType': 'OPTION',
            'shortSupport': True,
            'action': side,  # 'BUY' or 'SELL'
            'orderType': order_type,  # 'MKT' or 'LMT'
            'quantity': int(quantity),
            'timeInForce': 'DAY',
            'outsideRegularTradingHour': False,
            'comboType': 'NORMAL',
            'paperId': 1,
            'accountId': self._wb_account_id,
            'serialId': uuid.uuid4().hex,
            'checkOrPlace': 'PLACE',
        }

        # Add limit price if LMT order
        if order_type == 'LMT' and lmt_price is not None:
            data['lmtPrice'] = str(lmt_price)

        try:
            url = f'{_WEBULL_PAPER_URL}/paper/1/acc/{self._wb_account_id}/orderop/place/{self._wb_spy_stock_tid}'
            resp = http_requests.post(url, json=data, headers=headers, timeout=15)

            if resp.status_code != 200:
                self.logger.log(f"  ✗ Webull paper order failed: {resp.status_code} "
                               f"lmt=${lmt_price} tid={option_tid} | {resp.text[:200]}")
                return None

            result = resp.json()
            if not result.get('success', True) or result.get('code'):
                self.logger.log(f"  ✗ Webull paper order rejected: lmt=${lmt_price} | {result}")
                return None

            self.logger.log(f"  📤 Webull PAPER order: {side} {quantity}x SPY "
                           f"${strike} {option_type} @ ${lmt_price} (tid={option_tid})")
            return result

        except Exception as e:
            self.logger.log(f"  ✗ Webull paper order error: {e}")
            return None

    def _webull_get_position_mark(self):
        """Poll Webull paper account for current position mark price.

        Returns the market value per contract, or None.
        Rate limited to WEBULL_POSITION_POLL_SEC.
        """
        now = time.time()
        if (self._wb_position_last_poll is not None and
                now - self._wb_position_last_poll < WEBULL_POSITION_POLL_SEC):
            return self._wb_position_mark  # Return cached

        self._wb_position_last_poll = now

        if self._wb_account_id is None:
            return self._wb_position_mark

        try:
            headers = self._wb_build_headers()
            resp = http_requests.get(
                f'{_WEBULL_PAPER_URL}/paper/1/acc/{self._wb_account_id}',
                headers=headers,
                timeout=10
            )
            account_data = resp.json()

            # Find our option position
            positions = account_data.get('positions', [])
            for pos in positions:
                ticker = pos.get('ticker', {})
                if ticker.get('derivativeStatus') is not None:
                    # This is an options position
                    mark = float(pos.get('marketValue', 0)) / max(int(pos.get('position', 1)), 1) / 100
                    cost = float(pos.get('costPrice', 0))
                    last = float(pos.get('lastPrice', 0))
                    if last > 0:
                        self._wb_position_mark = last
                        return last
                    elif mark > 0:
                        self._wb_position_mark = mark
                        return mark

        except Exception as e:
            self.logger.log(f"  ⚠ Webull position poll error: {e}")

        return self._wb_position_mark

    def _webull_cancel_order(self, order_id):
        """Cancel a pending Webull paper order."""
        if self._wb_account_id is None:
            return
        try:
            headers = self._wb_build_headers()
            http_requests.post(
                f'{_WEBULL_PAPER_URL}/paper/1/acc/{self._wb_account_id}/orderop/cancel/{order_id}',
                headers=headers,
                timeout=10
            )
            self.logger.log(f"  🚫 Webull paper order cancelled: {order_id}")
        except Exception as e:
            self.logger.log(f"  ⚠ Webull cancel failed: {e}")

    # =====================================================================
    # IBKR Connection (market data only)
    # =====================================================================

    def _connect_and_subscribe(self):
        """Connect to TWS/Gateway, start API thread, subscribe to all market data.

        Returns True if connection + SPY price received successfully.
        Preserves all trading state (capital, P&L, bar history, etc.) across reconnects.
        """
        # Reset connection flags
        self._unexpected_disconnect = False
        self.connected = False

        # Connect
        try:
            self.connect(self.args.host, self.args.port, self.args.client_id)
        except Exception as e:
            self.logger.log(f"  ✗ Connection error: {e}")
            return False

        # Start message processing thread
        api_thread = threading.Thread(target=self.run, daemon=True)
        api_thread.start()

        # Wait for connection (nextValidId callback sets self.connected = True)
        timeout = 15
        t0 = time.time()
        while not self.connected and time.time() - t0 < timeout:
            time.sleep(0.1)

        if not self.connected:
            self.logger.log("  ✗ Timed out waiting for connection")
            return False

        # Request delayed-frozen data (auto-upgrades to live if subscribed)
        self.reqMarketDataType(4)

        # Subscribe to SPY price stream
        spy_contract = Contract()
        spy_contract.symbol = 'SPY'
        spy_contract.secType = 'STK'
        spy_contract.exchange = 'SMART'
        spy_contract.currency = 'USD'

        self._spy_price_req_id = self._get_req_id()
        self.reqMktData(self._spy_price_req_id, spy_contract, '', False, False, [])

        # Subscribe to QQQ price stream (for coherence filter)
        qqq_contract = Contract()
        qqq_contract.symbol = 'QQQ'
        qqq_contract.secType = 'STK'
        qqq_contract.exchange = 'SMART'
        qqq_contract.currency = 'USD'

        self._qqq_price_req_id = self._get_req_id()
        self.reqMktData(self._qqq_price_req_id, qqq_contract, '', False, False, [])

        # Subscribe to XLF price stream (for sector coherence filter)
        xlf_contract = Contract()
        xlf_contract.symbol = 'XLF'
        xlf_contract.secType = 'STK'
        xlf_contract.exchange = 'SMART'
        xlf_contract.currency = 'USD'

        self._xlf_price_req_id = self._get_req_id()
        self.reqMktData(self._xlf_price_req_id, xlf_contract, '', False, False, [])

        self.logger.log("  ✓ Subscribed to SPY, QQQ, XLF market data")

        # Wait for first SPY price (may already have one from before disconnect)
        old_price = self.spy_price
        self.spy_price = None  # Force fresh price
        waited = 0
        while self.spy_price is None and waited < 30:
            time.sleep(0.5)
            waited += 0.5
        if self.spy_price is None:
            # Restore old price if we had one — better than nothing
            self.spy_price = old_price
            if self.spy_price is None:
                self.logger.log("  ✗ No SPY price received after 30s")
                return False
            else:
                self.logger.log(f"  ⚠ Using last known SPY price: ${self.spy_price:.2f}")
        else:
            self.logger.log(f"  ✓ SPY: ${self.spy_price:.2f}")

        # Load options chain
        self._refresh_options_chain()
        time.sleep(3)  # Give time for Greeks to stream in

        return True

    def _reconnect(self):
        """Attempt to reconnect after an unexpected disconnect.
        
        Tries up to MAX_RECONNECT_ATTEMPTS times with RECONNECT_DELAY_SECONDS
        between attempts. Preserves all trading state.
        
        Returns True if reconnection succeeded.
        """
        for attempt in range(1, MAX_RECONNECT_ATTEMPTS + 1):
            # Check if we're still in trading hours
            if not self._is_within_trading_hours():
                self.logger.log("  ⏰ Past trading hours — not reconnecting")
                return False

            self.logger.log(f"  🔄 Reconnect attempt {attempt}/{MAX_RECONNECT_ATTEMPTS} "
                            f"in {RECONNECT_DELAY_SECONDS}s...")
            time.sleep(RECONNECT_DELAY_SECONDS)

            # Check again after sleeping
            if not self._is_within_trading_hours():
                self.logger.log("  ⏰ Past trading hours — not reconnecting")
                return False

            if self._connect_and_subscribe():
                self.logger.log(f"  ✓ Reconnected successfully (attempt {attempt})")
                return True
            else:
                self.logger.log(f"  ✗ Reconnect attempt {attempt} failed")

        self.logger.log(f"  ✗ All {MAX_RECONNECT_ATTEMPTS} reconnect attempts failed — giving up")
        return False

    def _cleanup_connection(self):
        """Cancel all market data subscriptions and disconnect cleanly."""
        self._intentional_disconnect = True
        try:
            if self._spy_price_req_id is not None:
                self.cancelMktData(self._spy_price_req_id)
            if self._qqq_price_req_id is not None:
                self.cancelMktData(self._qqq_price_req_id)
            if self._xlf_price_req_id is not None:
                self.cancelMktData(self._xlf_price_req_id)
            for req_id in list(self._options_req_ids.keys()):
                self.cancelMktData(req_id)
            self.disconnect()
        except Exception:
            pass

    def start(self):
        """Connect and run the trading bot with auto-reconnect."""
        self.logger.log("=" * 70)
        self.logger.log("  SPY OPTIONS SCALPER — PAPER TRADING")
        self.logger.log("=" * 70)
        self.logger.log(f"  Mode:     {'DRY RUN (no orders)' if self.args.dry_run else 'PAPER TRADING'}")
        self.logger.log(f"  Capital:  ${self.capital:,.0f}")
        self.logger.log(f"  Sizing:   {MIN_POSITION_PCT}-{MAX_POSITION_PCT}%")
        self.logger.log(f"  Signal:   ≥ {MIN_SIGNAL_THRESHOLD}")
        self.logger.log(f"  DTE:      0DTE preferred; switch to 1+DTE when Δ/Mk > {MAX_DELTA_MARK_RATIO}")
        self.logger.log(f"  Targets:  +{PROFIT_TARGET_PCT}% / -{STOP_LOSS_PCT}% (trailing: {TRAILING_STOP_PCT}% from peak, stop delay: {STOP_LOSS_DELAY_SEC}s)")
        self.logger.log(f"  Hold:     {HOLD_SECONDS}s max ({HOLD_SECONDS/60:.0f} min)")
        self.logger.log(f"  Cooldown: {COOLDOWN_SECONDS}s")
        self.logger.log(f"  Regime:   σ ≤ {MAX_VOLATILITY_BP}bp (or trending EMA slope ≥ {MIN_TREND_SLOPE_BP}bp/s)")
        self.logger.log(f"  EMA:      periods {EMA_PERIODS}s — allows high σ when directional")
        self.logger.log(f"  Coh:      QQQ ≤ {MAX_QQQ_COHERENCE}, XLF ≤ {MAX_XLF_COHERENCE}")
        self.logger.log(f"  Window:   {TRADING_START_HOUR_ET}:{TRADING_START_MIN_ET:02d} — {TRADING_END_HOUR_ET}:00 ET")
        self.logger.log(f"  Reconnect: up to {MAX_RECONNECT_ATTEMPTS} attempts, {RECONNECT_DELAY_SECONDS}s apart")
        self.logger.log(f"  Connect:  {self.args.host}:{self.args.port} (IBKR data)")
        self.logger.log(f"  Exec:     Webull API (orders + P&L)")
        self.logger.log("=" * 70)
        self.logger.log("")

        # Initialize Webull for order execution (unless dry-run)
        if not self.args.dry_run:
            self.logger.log("Connecting to Webull API...")
            if not self._init_webull():
                self.logger.log("✗ Webull init failed — set env vars: WEBULL_USERNAME, "
                               "WEBULL_PASSWORD, WEBULL_TRADE_PIN")
                return
            self.logger.log("")

        # Initial IBKR connection (market data)
        self.logger.log("Connecting to TWS/Gateway (market data)...")
        if not self._connect_and_subscribe():
            self.logger.log("✗ Failed initial connection. Is TWS/Gateway running?")
            self.logger.log("")
            self.logger.log("  To fix this, subscribe to market data in IBKR Account Management:")
            self.logger.log("  1. Log into https://www.interactivebrokers.com")
            self.logger.log("  2. Go to: Settings → User Settings → Market Data Subscriptions")
            self.logger.log("  3. Subscribe to 'US Securities Snapshot and Futures Value Bundle'")
            self.logger.log("     (free for paper accounts linked to a funded live account)")
            self.logger.log("  4. OR subscribe to 'CBOE One' (free) for basic delayed data")
            self.logger.log("  5. Restart TWS after subscribing")
            return

        # Show initial options chain
        call_opt = self._find_best_option('call')
        put_opt = self._find_best_option('put')
        if call_opt:
            self.logger.log(f"  CALL: ${call_opt['strike']} | delta={call_opt['delta']:.2f} | mark=${call_opt['mark']:.2f}")
        if put_opt:
            self.logger.log(f"  PUT:  ${put_opt['strike']} | delta={put_opt['delta']:.2f} | mark=${put_opt['mark']:.2f}")

        self.logger.log("")
        self.logger.log("🟢 TRADING BOT ACTIVE — Evaluating signals every second")
        self.logger.log("")

        # Main loop with auto-reconnect
        last_status = time.time()
        try:
            while True:
                # Inner loop: run while connected
                while self.connected:
                    time.sleep(1)

                    # Refresh options chain periodically
                    if (self.options_last_refresh is None or
                            (datetime.now() - self.options_last_refresh).total_seconds() > OPTIONS_REFRESH_SECONDS):
                        self._refresh_options_chain()

                    # Evaluate signal
                    self._evaluate_signal()

                    # Status update every 60 seconds
                    if time.time() - last_status > 60:
                        bars = len(self.bar_history)
                        mins = len(self.minute_bars)
                        pos_str = ""
                        if self.in_trade and self.position and 'entry_fill' in self.position:
                            opt = self._find_option_for_position()
                            if opt:
                                pnl = ((opt['mark'] - self.position['entry_fill']) /
                                       self.position['entry_fill'] * 100)
                                held = (datetime.now() - self.position['entry_time']).total_seconds()
                                peak = self.position.get('peak_pnl_pct', 0.0)
                                peak_str = f" pk:{peak:+.1f}%" if peak > 0 else ""
                                pos_str = (f" | IN TRADE: {self.position['direction'].upper()} "
                                           f"${self.position['strike']} {pnl:+.1f}%{peak_str} ({held:.0f}s)")

                        self.logger.log(
                            f"  📊 SPY ${self.spy_price:.2f} | "
                            f"Bars: {bars} | Mins: {mins} | "
                            f"Trades: {self.total_trades} ({self.wins}W/{self.losses}L) | "
                            f"P&L: ${self.total_pnl:+,.0f} | "
                            f"Capital: ${self.capital:,.0f}"
                            f"{pos_str}"
                        )
                        last_status = time.time()

                # Connection dropped — decide whether to reconnect
                if self._intentional_disconnect:
                    break  # We initiated the disconnect, exit cleanly

                if not self._unexpected_disconnect:
                    break  # Not an unexpected disconnect, just exit

                if not self._is_within_trading_hours():
                    self.logger.log("  ⏰ Disconnect after trading hours — shutting down")
                    break

                # Unexpected disconnect during trading hours — try to reconnect
                self.logger.log("")
                self.logger.log("  ⚠ Unexpected disconnect — attempting auto-reconnect...")
                if self.in_trade and self.position:
                    self.logger.log(f"  ⚠ WARNING: Have open position "
                                    f"({self.position.get('direction', '?').upper()} "
                                    f"${self.position.get('strike', '?')}) — "
                                    f"reconnecting to manage it")

                if not self._reconnect():
                    self.logger.log("  ✗ Reconnection failed — shutting down")
                    break

                # Successfully reconnected — resume main loop
                self.logger.log("  🟢 Resuming trading after reconnect")
                self.logger.log("")

        except KeyboardInterrupt:
            self.logger.log("")
            self.logger.log("🛑 Shutting down...")

            # Close any open position
            if self.in_trade and self.position:
                self.position['exit_reason'] = 'Manual Shutdown'
                self._exit_position()

        finally:
            # Final summary
            self.logger.log("")
            self.logger.log("=" * 70)
            self.logger.log("  SESSION SUMMARY")
            self.logger.log("=" * 70)
            self.logger.log(f"  Total Trades:  {self.total_trades}")
            self.logger.log(f"  Winners:       {self.wins}")
            self.logger.log(f"  Losers:        {self.losses}")
            if self.total_trades > 0:
                self.logger.log(f"  Win Rate:      {self.wins/self.total_trades*100:.1f}%")
            self.logger.log(f"  Total P&L:     ${self.total_pnl:+,.0f}")
            self.logger.log(f"  Final Capital: ${self.capital:,.0f}")
            ret = (self.capital - self.initial_capital) / self.initial_capital * 100
            self.logger.log(f"  Return:        {ret:+.2f}%")
            self.logger.log(f"  Regime Skips:  {self._spectral_skips}")
            self.logger.log("=" * 70)

            self._cleanup_connection()
            self.logger.log("Disconnected.")


# =============================================================================
# MAIN
# =============================================================================

def parse_args():
    parser = argparse.ArgumentParser(description='SPY Options Scalper — Paper Trading')
    parser.add_argument('--host', default=DEFAULT_HOST)
    parser.add_argument('--port', type=int, default=DEFAULT_PORT)
    parser.add_argument('--client-id', type=int, default=DEFAULT_CLIENT_ID)
    parser.add_argument('--capital', type=float, default=10000,
                        help='Starting capital (default: $10,000)')
    parser.add_argument('--min-size', type=float, default=MIN_POSITION_PCT,
                        help='Min position size %% (default: 2)')
    parser.add_argument('--max-size', type=float, default=MAX_POSITION_PCT,
                        help='Max position size %% (default: 5)')
    parser.add_argument('--dry-run', action='store_true',
                        help='Signal-only mode — no orders submitted')
    return parser.parse_args()


def main():
    args = parse_args()

    # Apply custom sizing
    global MIN_POSITION_PCT, MAX_POSITION_PCT
    MIN_POSITION_PCT = args.min_size
    MAX_POSITION_PCT = args.max_size

    bot = PaperTrader(args)
    bot.start()


if __name__ == '__main__':
    main()

"""
# Tail the current day's log live
ssh andrewcopeland@100.122.215.39 "tail -f ~/quant_collector/paper_trading_logs/console_2026-03-09.log"

# Or just read the last N lines
ssh andrewcopeland@100.122.215.39 "tail -50 ~/quant_collector/paper_trading_logs/console_2026-03-09.log"

# Search for trades specifically
ssh andrewcopeland@100.122.215.39 "grep -E 'ENTER|EXIT|trade|TRADE|Placed|Filled' ~/quant_collector/paper_trading_logs/console_2026-03-09.log"

# Search for skip/block reasons
ssh andrewcopeland@100.122.215.39 "grep -E 'Skip|Block|Choppy|XLF|coherence' ~/quant_collector/paper_trading_logs/console_2026-03-09.log | tail -20"""