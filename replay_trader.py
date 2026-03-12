#!/usr/bin/env python3
"""
Replay Trader — Dry-run the paper trading strategy on historical 1-sec data.

Replays historical 1-second SPY bars + options snapshots through the exact
same signal logic as paper_trader.py, simulating fills at mark price.
Outputs identical trade/signal CSVs so you can compare replay vs. live.

This lets you validate the bot's plumbing (signals, entries, exits, logging,
position sizing) without needing an IBKR market data subscription.

Usage:
    # Replay Feb 6 data (default)
    python3 replay_trader.py

    # Replay a specific date
    python3 replay_trader.py --date 2026-02-03

    # Custom sizing
    python3 replay_trader.py --date 2026-02-04 --min-size 5 --max-size 10

    # Fast mode (skip sleep, instant replay)
    python3 replay_trader.py --fast

    # Real-time mode (1 second per bar — watch it trade)
    python3 replay_trader.py --realtime

Available dates (1-sec bars + options snapshots):
    2026-02-03, 2026-02-04, 2026-02-05, 2026-02-06
"""

import argparse
import csv
import glob
import os
import sys
import time
from collections import deque
from datetime import datetime, date, timedelta, timezone
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.append('/Users/nate/quant/thats_my_quantv1')
from backtest_multi_factor_weighted import calculate_multi_factor_signal
from backtester.indicators import compute_indicators


# =============================================================================
# CONFIGURATION (identical to paper_trader.py)
# =============================================================================

HOLD_SECONDS = 900
COOLDOWN_SECONDS = 60
TARGET_DELTA_MIN = 0.60
TARGET_DELTA_MAX = 0.80
MIN_SIGNAL_THRESHOLD = 0.36
PROFIT_TARGET_PCT = 30.0
STOP_LOSS_PCT = 5.0
MIN_POSITION_PCT = 5.0
MAX_POSITION_PCT = 10.0
MOMENTUM_LOOKBACK = 360

TRADING_START_HOUR_ET = 10
TRADING_START_MIN_ET = 0
TRADING_END_HOUR_ET = 15
TRADING_END_MIN_ET = 0

DATA_DIR = Path('/Users/nate/quant/thats_my_quantv1/1_month_data')
OPTIONS_DIR = Path('/Users/nate/Options_data/intraday')
LOG_DIR = Path('/Users/nate/quant/thats_my_quantv1/paper_trading_logs')
LOG_DIR.mkdir(parents=True, exist_ok=True)


# =============================================================================
# LOGGING (same format as paper_trader.py for direct comparison)
# =============================================================================

class ReplayLogger:
    """Logs trades and signals in the same CSV format as paper_trader.py."""

    def __init__(self, log_dir: Path, replay_date: str):
        self.log_dir = log_dir

        self.trade_file = log_dir / f'trades_{replay_date}_replay.csv'
        self.trade_fields = [
            'entry_time', 'exit_time', 'hold_seconds', 'direction',
            'spy_entry', 'spy_exit', 'strike', 'expiration',
            'entry_bid', 'entry_ask', 'entry_mark', 'entry_fill',
            'exit_bid', 'exit_ask', 'exit_mark', 'exit_fill',
            'contracts', 'gross_pnl', 'net_pnl', 'pnl_pct',
            'signal_strength', 'entry_delta', 'entry_gamma', 'entry_iv',
            'exit_reason', 'slippage_entry', 'slippage_exit',
        ]
        with open(self.trade_file, 'w', newline='') as f:
            csv.DictWriter(f, fieldnames=self.trade_fields).writeheader()

        self.signal_file = log_dir / f'signals_{replay_date}_replay.csv'
        self.signal_fields = [
            'time', 'spy_price', 'direction', 'signal_strength',
            'delta_score', 'gamma_score', 'momentum_score',
            'spread_score', 'liquidity_score', 'iv_score',
            'indicator_boost', 'action', 'reason',
        ]
        with open(self.signal_file, 'w', newline='') as f:
            csv.DictWriter(f, fieldnames=self.signal_fields).writeheader()

        self.console_file = log_dir / f'console_{replay_date}_replay.log'
        # Truncate console log
        open(self.console_file, 'w').close()

    def log(self, msg: str, sim_time: datetime = None):
        ts = sim_time.strftime('%H:%M:%S') if sim_time else datetime.now().strftime('%H:%M:%S')
        line = f"[{ts}] {msg}"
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
# DATA LOADING
# =============================================================================

def load_spy_bars(replay_date: str) -> pd.DataFrame:
    """Load 1-second SPY bars for a given date."""
    # Map date string to filename
    dt = datetime.strptime(replay_date, '%Y-%m-%d')
    month_abbr = dt.strftime('%b').lower()  # 'feb'
    day = f'{dt.day:02d}'
    filename = DATA_DIR / f'spy_1sec_{month_abbr}{day}.csv'

    if not filename.exists():
        print(f"ERROR: No 1-sec data file found at {filename}")
        print(f"Available files:")
        for f in sorted(DATA_DIR.glob('spy_1sec_*.csv')):
            print(f"  {f.name}")
        sys.exit(1)

    df = pd.read_csv(filename, index_col=0, parse_dates=True)
    df.columns = df.columns.str.lower()
    df = df.between_time('09:30', '16:00')
    return df


def load_options_snapshots(replay_date: str) -> tuple:
    """Load options chain snapshots for a given date."""
    date_formatted = replay_date.replace('-', '')

    files = sorted(glob.glob(
        str(OPTIONS_DIR / '*' / replay_date / f'SPY_options_{date_formatted}_*.csv')
    ))

    if not files:
        print(f"ERROR: No options snapshots found for {replay_date}")
        print(f"Looked in: {OPTIONS_DIR}/*/{{date}}/SPY_options_*.csv")
        sys.exit(1)

    year, month, day = map(int, replay_date.split('-'))
    snapshots = {}

    for file_path in files:
        filename = os.path.basename(file_path)
        time_str = filename.split('_')[-1].replace('.csv', '')
        hour = int(time_str[:2])
        minute = int(time_str[2:])

        snapshot_time = pd.Timestamp(
            year=year, month=month, day=day,
            hour=hour, minute=minute,
            tz='America/Los_Angeles'
        ).tz_convert('America/New_York')

        try:
            df = pd.read_csv(file_path)
            snapshots[snapshot_time] = df
        except Exception as e:
            print(f"Warning: Could not load {filename}: {e}")

    snapshot_times = sorted(snapshots.keys())
    return snapshots, snapshot_times


def find_best_option(options_df, target_delta_min, target_delta_max, option_type='call'):
    """Find the option closest to target delta in a snapshot."""
    type_code = 'C' if option_type == 'call' else 'P'
    options = options_df[options_df['type'] == type_code].copy()

    if len(options) == 0:
        return None

    options['delta_abs'] = options['delta'].abs()

    # Filter out near-worthless
    options = options[(options['bid'] > 0) & (options['ask'] > 0)]
    options['mark'] = (options['bid'] + options['ask']) / 2
    options = options[options['mark'] >= 0.10]

    if len(options) == 0:
        return None

    in_range = options[
        (options['delta_abs'] >= target_delta_min) &
        (options['delta_abs'] <= target_delta_max)
    ]

    target_mid = (target_delta_min + target_delta_max) / 2

    if len(in_range) > 0:
        in_range = in_range.copy()
        in_range['delta_diff'] = abs(in_range['delta_abs'] - target_mid)
        best = in_range.loc[in_range['delta_diff'].idxmin()]
    else:
        options = options.copy()
        options['delta_diff'] = abs(options['delta_abs'] - target_mid)
        best = options.loc[options['delta_diff'].idxmin()]

    return {
        'strike': best['strike'],
        'bid': best['bid'],
        'ask': best['ask'],
        'mark': (best['bid'] + best['ask']) / 2,
        'delta': best['delta'],
        'gamma': best['gamma'],
        'vega': best.get('vega', 0),
        'theta': best.get('theta', 0),
        'iv': best['implied_volatility'],
        'volume': 10000,  # Estimated
        'expiration': best.get('expiration', ''),
    }


def find_option_by_strike(options_df, strike, option_type='call', expiration=None):
    """Look up a specific contract (strike+type+expiration) in a snapshot. Returns dict or None."""
    type_code = 'C' if option_type == 'call' else 'P'
    options = options_df[options_df['type'] == type_code]
    match = options[options['strike'] == strike]
    # Filter by expiration if provided
    if expiration is not None and len(match) > 0 and 'expiration' in match.columns:
        exp_str = str(expiration)
        match_exp = match[match['expiration'].astype(str) == exp_str]
        if len(match_exp) > 0:
            match = match_exp
    if len(match) == 0:
        return None
    row = match.iloc[0]
    bid = row['bid'] if row['bid'] > 0 else 0.0
    ask = row['ask'] if row['ask'] > 0 else 0.0
    mark = (bid + ask) / 2 if (bid > 0 and ask > 0) else max(bid, ask)
    return {
        'strike': row['strike'],
        'bid': bid,
        'ask': ask,
        'mark': mark,
        'delta': row['delta'],
        'gamma': row['gamma'],
        'vega': row.get('vega', 0),
        'theta': row.get('theta', 0),
        'iv': row['implied_volatility'],
        'volume': 10000,
        'expiration': row.get('expiration', ''),
    }


# =============================================================================
# OPTIONS INTERPOLATION
# =============================================================================

class OptionsInterpolator:
    """Interpolates option greeks between snapshots (same as backtester)."""

    def __init__(self, snapshots, snapshot_times):
        self.snapshots = snapshots
        self.snapshot_times = snapshot_times
        self._cache = {}

    def _find_best_cached(self, snapshot_time, option_type):
        key = (snapshot_time, option_type)
        if key not in self._cache:
            self._cache[key] = find_best_option(
                self.snapshots[snapshot_time],
                TARGET_DELTA_MIN, TARGET_DELTA_MAX, option_type
            )
        return self._cache[key]

    def _find_by_strike_cached(self, snapshot_time, strike, option_type, expiration=None):
        """Look up a specific contract (strike+type+expiration) in a snapshot (cached)."""
        key = (snapshot_time, strike, option_type, str(expiration))
        if key not in self._cache:
            self._cache[key] = find_option_by_strike(
                self.snapshots[snapshot_time], strike, option_type, expiration
            )
        return self._cache[key]

    def _get_bracket(self, current_time):
        """Find the snapshot times immediately before and after current_time."""
        before_time = None
        after_time = None
        for t in self.snapshot_times:
            if t <= current_time:
                before_time = t
            if t > current_time and after_time is None:
                after_time = t
                break
        if before_time is None:
            before_time = self.snapshot_times[0]
        if after_time is None:
            after_time = self.snapshot_times[-1]
            before_time = self.snapshot_times[-1]
        return before_time, after_time

    def get_option_for_strike(self, current_time, strike, option_type='call', expiration=None):
        """
        Get interpolated option data for a SPECIFIC contract at current_time.

        Looks up the exact contract (strike + type + expiration) in the
        before & after snapshots and interpolates between them.  Falls back
        to whichever side is available if missing in one snapshot.  Returns
        None only if the contract is missing in both.
        """
        before_time, after_time = self._get_bracket(current_time)

        before_option = self._find_by_strike_cached(before_time, strike, option_type, expiration)

        if before_time == after_time or before_time == current_time:
            return before_option  # may be None

        after_option = self._find_by_strike_cached(after_time, strike, option_type, expiration)

        # Fall back if one side is missing
        if before_option is None and after_option is None:
            return None
        if before_option is None:
            return after_option
        if after_option is None:
            return before_option

        total_seconds = (after_time - before_time).total_seconds()
        elapsed_seconds = (current_time - before_time).total_seconds()
        weight = elapsed_seconds / total_seconds if total_seconds > 0 else 0.5

        interpolated = {
            'strike': strike,
            'bid': before_option['bid'] * (1 - weight) + after_option['bid'] * weight,
            'ask': before_option['ask'] * (1 - weight) + after_option['ask'] * weight,
            'delta': before_option['delta'] * (1 - weight) + after_option['delta'] * weight,
            'gamma': before_option['gamma'] * (1 - weight) + after_option['gamma'] * weight,
            'vega': before_option['vega'] * (1 - weight) + after_option['vega'] * weight,
            'theta': before_option['theta'] * (1 - weight) + after_option['theta'] * weight,
            'iv': before_option['iv'] * (1 - weight) + after_option['iv'] * weight,
            'volume': 10000,
            'expiration': before_option.get('expiration', ''),
        }
        interpolated['mark'] = (interpolated['bid'] + interpolated['ask']) / 2
        return interpolated

    def get_option(self, current_time, option_type='call'):
        """Get interpolated option data for the given time.

        Picks the best-delta contract from the nearest (before) snapshot,
        then uses get_option_for_strike() to interpolate that SAME contract
        across both bracketing snapshots — so we never blend two different
        contracts together.
        """
        before_time, after_time = self._get_bracket(current_time)

        # Pick the best contract from the before snapshot
        before_option = self._find_best_cached(before_time, option_type)
        if before_option is None:
            return None

        # If we're exactly on a snapshot, return directly
        if before_time == current_time or before_time == after_time:
            return before_option

        # Interpolate the SAME contract (strike + type + expiration) across
        # both snapshots instead of blending two different contracts
        strike = before_option['strike']
        expiration = before_option.get('expiration')
        interpolated = self.get_option_for_strike(
            current_time, strike, option_type, expiration
        )
        return interpolated if interpolated is not None else before_option


# =============================================================================
# REPLAY ENGINE
# =============================================================================

class ReplayTrader:
    """
    Replays historical data through the same signal logic as paper_trader.py.

    Processes each 1-second bar sequentially, maintaining identical state:
    bar_history, minute_bars, indicator_signal, position, IV tracking, etc.
    """

    def __init__(self, args, logger, options_interp, spy_data):
        self.args = args
        self.logger = logger
        self.options_interp = options_interp
        self.spy_data = spy_data

        # State — mirrors paper_trader.py exactly
        self.spy_price = None
        self.bar_history = deque(maxlen=3600)
        self.minute_bars = deque(maxlen=60)
        self.recent_ivs = deque(maxlen=3600)

        self.in_trade = False
        self.position = None
        self.last_exit_time = None
        self.capital = float(args.capital)
        self.initial_capital = float(args.capital)

        self.indicator_signal = 0
        self.total_trades = 0
        self.wins = 0
        self.losses = 0
        self.total_pnl = 0.0

        # Pre-compute indicator signals on 1-minute resampled data
        self._precompute_indicators()

    def _precompute_indicators(self):
        """Compute ATR/MACD indicators on 1-min resampled bars, then map to 1-sec."""
        self.logger.log("Computing indicators (ATR-14, MACD) on 1-minute bars...")

        spy_1min = self.spy_data['close'].resample('1min').agg(
            open='first', high='max', low='min', close='last'
        ).dropna()
        spy_1min['volume'] = self.spy_data['volume'].resample('1min').sum()

        spy_1min = compute_indicators(spy_1min, close_col='close')
        spy_1min['macd_signal_change'] = spy_1min['macd_signal'].diff()
        spy_1min['atr_change'] = spy_1min['atr_14'].diff()
        spy_1min['indicator_signal'] = 0
        spy_1min.loc[
            (spy_1min['macd_signal_change'] > 0) & (spy_1min['atr_change'] > 0),
            'indicator_signal'
        ] = 1

        # Map back to 1-second index
        self.indicator_map = spy_1min['indicator_signal'].reindex(
            self.spy_data.index, method='ffill'
        ).fillna(0).astype(int)

        active = (self.indicator_map == 1).sum()
        self.logger.log(f"  Indicator boost active for {active:,} / {len(self.indicator_map):,} seconds")

    def _find_best_option(self, direction, sim_time):
        """Get interpolated BEST option for current simulation time (entry only)."""
        return self.options_interp.get_option(sim_time, direction)

    def _find_option_for_position(self, sim_time):
        """Get interpolated pricing for the SAME contract we entered (exit/monitor)."""
        pos = self.position
        if pos is None:
            return None
        return self.options_interp.get_option_for_strike(
            sim_time, pos['strike'], pos['direction'], pos.get('expiration')
        )

    def _evaluate_signal(self, sim_time):
        """Core strategy loop — identical to paper_trader._evaluate_signal."""
        if self.spy_price is None:
            return

        # ---- EXIT LOGIC ----
        if self.in_trade and self.position:
            pos = self.position
            seconds_held = (sim_time - pos['entry_time']).total_seconds()

            # Price the SAME contract we entered
            current_option = self._find_option_for_position(sim_time)
            if current_option is None:
                if seconds_held > HOLD_SECONDS:
                    pos['exit_reason'] = f"Time Limit ({HOLD_SECONDS}s) — no pricing"
                    self._exit_position(sim_time)
                return

            current_mark = current_option['mark']
            entry_fill = pos['entry_fill']
            pnl_pct = ((current_mark - entry_fill) / entry_fill) * 100

            if pnl_pct >= PROFIT_TARGET_PCT:
                pos['exit_reason'] = f"Profit Target ({pnl_pct:.1f}%)"
                self._exit_position(sim_time, current_option)
            elif pnl_pct <= -STOP_LOSS_PCT:
                pos['exit_reason'] = f"Stop Loss ({pnl_pct:.1f}%)"
                self._exit_position(sim_time, current_option)
            elif seconds_held >= HOLD_SECONDS:
                pos['exit_reason'] = f"Time Limit ({seconds_held:.0f}s, P&L {pnl_pct:+.1f}%)"
                self._exit_position(sim_time, current_option)

            return  # Don't evaluate entries while in trade

        # ---- ENTRY LOGIC ----

        # Trading window check (time is already ET)
        if sim_time.hour < TRADING_START_HOUR_ET or sim_time.hour >= TRADING_END_HOUR_ET:
            return
        if sim_time.hour == TRADING_START_HOUR_ET and sim_time.minute < TRADING_START_MIN_ET:
            return

        # Cooldown
        if self.last_exit_time is not None:
            if (sim_time - self.last_exit_time).total_seconds() < COOLDOWN_SECONDS:
                return

        # Need enough bars for momentum
        if len(self.bar_history) < MOMENTUM_LOOKBACK:
            return

        # Momentum calculation (6 min lookback, sample every 60s)
        recent_bars = list(self.bar_history)[-MOMENTUM_LOOKBACK:]
        recent_prices = [b['close'] for b in recent_bars]
        price_samples = recent_prices[::60]
        if len(price_samples) < 2:
            return

        roc = (price_samples[-1] - price_samples[0]) / price_samples[0] * 100
        direction = 'call' if roc >= 0 else 'put'

        # Find best option for this direction
        current_option = self._find_best_option(direction, sim_time)
        if current_option is None:
            return

        # Track IV
        if current_option.get('iv', 0) > 0:
            self.recent_ivs.append(current_option['iv'])

        recent_iv_low = min(self.recent_ivs) if self.recent_ivs else current_option.get('iv', 0.15)
        recent_iv_high = max(self.recent_ivs) if self.recent_ivs else current_option.get('iv', 0.15)

        # Estimate liquidity by hour
        hour = sim_time.hour
        if 10 <= hour < 15:
            volume = current_option.get('volume', 8000)
            open_interest = 15000
        else:
            volume = current_option.get('volume', 3000)
            open_interest = 8000

        # DTE
        exp_str = current_option.get('expiration', '')
        if exp_str:
            try:
                if len(exp_str) == 8:
                    exp_date = datetime.strptime(exp_str, '%Y%m%d')
                else:
                    exp_date = pd.to_datetime(exp_str).to_pydatetime().replace(tzinfo=None)
                dte = max((exp_date - sim_time.replace(tzinfo=None)).total_seconds() / 86400, 0.01)
            except Exception:
                dte = 0.01
        else:
            dte = 0.01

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
        indicator_boosted = False
        if sim_time in self.indicator_map.index:
            self.indicator_signal = self.indicator_map.loc[sim_time]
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
            'time': sim_time.strftime('%H:%M:%S'),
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
            'action': action,
            'reason': reason,
        })

        if signal_strength < MIN_SIGNAL_THRESHOLD:
            return

        # Position sizing
        signal_range = 1.0 - MIN_SIGNAL_THRESHOLD
        signal_normalized = (signal_strength - MIN_SIGNAL_THRESHOLD) / signal_range
        position_pct = MIN_POSITION_PCT + (MAX_POSITION_PCT - MIN_POSITION_PCT) * signal_normalized
        position_pct = min(position_pct, MAX_POSITION_PCT)

        position_value = self.capital * (position_pct / 100)
        contracts = int(position_value / (current_option['mark'] * 100))

        if contracts < 1:
            return

        # Enter trade — simulate fill at mark
        self.in_trade = True
        self.position = {
            'direction': direction,
            'strike': current_option['strike'],
            'expiration': current_option.get('expiration', ''),
            'entry_time': sim_time,
            'entry_spy': self.spy_price,
            'entry_fill': current_option['mark'],
            'entry_bid': current_option['bid'],
            'entry_ask': current_option['ask'],
            'entry_mark': current_option['mark'],
            'entry_delta': current_option['delta'],
            'entry_gamma': current_option['gamma'],
            'entry_iv': current_option.get('iv', 0),
            'signal': signal_strength,
            'contracts': contracts,
        }

        self.logger.log(
            f"  🎯 SIGNAL: {direction.upper()} | SPY ${self.spy_price:.2f} | "
            f"Strike ${current_option['strike']} | Signal {signal_strength:.3f} | "
            f"Delta {current_option['delta']:.2f} | Mark ${current_option['mark']:.2f} | "
            f"{contracts} contracts | {'BOOST' if indicator_boosted else ''}",
            sim_time
        )

    def _exit_position(self, sim_time, current_option=None):
        """Close the current position."""
        if not self.in_trade or self.position is None:
            return

        pos = self.position
        entry_fill = pos['entry_fill']
        contracts = pos['contracts']

        if current_option:
            exit_mark = current_option['mark']
            exit_bid = current_option['bid']
            exit_ask = current_option['ask']
        else:
            exit_mark = entry_fill
            exit_bid = entry_fill
            exit_ask = entry_fill

        # Cap at target levels (same as backtester)
        pnl_pct = ((exit_mark - entry_fill) / entry_fill) * 100
        if 'Profit Target' in pos.get('exit_reason', ''):
            pnl_pct = min(pnl_pct, PROFIT_TARGET_PCT)
            exit_mark = entry_fill * (1 + PROFIT_TARGET_PCT / 100)
        elif 'Stop Loss' in pos.get('exit_reason', ''):
            pnl_pct = max(pnl_pct, -STOP_LOSS_PCT)
            exit_mark = entry_fill * (1 - STOP_LOSS_PCT / 100)

        gross_pnl = (exit_mark - entry_fill) * 100 * contracts
        commission = 0.65 * contracts * 2  # Round trip
        net_pnl = gross_pnl - commission

        hold_seconds = (sim_time - pos['entry_time']).total_seconds()

        self.capital += net_pnl
        self.total_pnl += net_pnl
        self.total_trades += 1
        if net_pnl > 0:
            self.wins += 1
        else:
            self.losses += 1

        win_str = "✅ WIN" if net_pnl > 0 else "❌ LOSS"
        self.logger.log(
            f"  {win_str}: {pos['direction'].upper()} ${pos['strike']} | "
            f"${entry_fill:.2f} → ${exit_mark:.2f} ({pnl_pct:+.1f}%) | "
            f"{contracts}x | Net: ${net_pnl:+,.0f} | Hold: {hold_seconds:.0f}s | "
            f"{pos.get('exit_reason', '?')}",
            sim_time
        )

        self.logger.log_trade({
            'entry_time': pos['entry_time'].strftime('%H:%M:%S'),
            'exit_time': sim_time.strftime('%H:%M:%S'),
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
            'exit_fill': exit_mark,
            'contracts': contracts,
            'gross_pnl': f'{gross_pnl:.2f}',
            'net_pnl': f'{net_pnl:.2f}',
            'pnl_pct': f'{pnl_pct:.2f}',
            'signal_strength': f'{pos["signal"]:.3f}',
            'entry_delta': f'{pos["entry_delta"]:.4f}',
            'entry_gamma': f'{pos["entry_gamma"]:.4f}',
            'entry_iv': f'{pos["entry_iv"]:.4f}',
            'exit_reason': pos.get('exit_reason', ''),
            'slippage_entry': '0',
            'slippage_exit': '0',
        })

        self.in_trade = False
        self.last_exit_time = sim_time
        self.position = None

    def run(self):
        """Main replay loop — iterate through every 1-second bar."""
        self.logger.log("=" * 70)
        self.logger.log("  SPY OPTIONS SCALPER — REPLAY MODE")
        self.logger.log("=" * 70)
        self.logger.log(f"  Date:     {self.args.date}")
        self.logger.log(f"  Mode:     {'REAL-TIME (1s/bar)' if self.args.realtime else 'FAST (instant)'}")
        self.logger.log(f"  Capital:  ${self.capital:,.0f}")
        self.logger.log(f"  Sizing:   {MIN_POSITION_PCT}-{MAX_POSITION_PCT}%")
        self.logger.log(f"  Signal:   ≥ {MIN_SIGNAL_THRESHOLD}")
        self.logger.log(f"  Targets:  +{PROFIT_TARGET_PCT}% / -{STOP_LOSS_PCT}%")
        self.logger.log(f"  Hold:     {HOLD_SECONDS}s max ({HOLD_SECONDS/60:.0f} min)")
        self.logger.log(f"  Cooldown: {COOLDOWN_SECONDS}s")
        self.logger.log(f"  Window:   {TRADING_START_HOUR_ET}:00 — {TRADING_END_HOUR_ET}:00 ET")
        self.logger.log(f"  Bars:     {len(self.spy_data):,} 1-second bars")
        self.logger.log("=" * 70)
        self.logger.log("")

        last_status_bar = 0
        status_interval = 1800  # Every 30 min of simulated time

        start_wall = time.time()

        for i, (idx_time, row) in enumerate(self.spy_data.iterrows()):
            sim_time = idx_time
            self.spy_price = row['close']

            # Build 1-second bar
            bar = {
                'time': sim_time,
                'open': row['open'],
                'high': row['high'],
                'low': row['low'],
                'close': row['close'],
                'volume': row.get('volume', 0),
            }
            self.bar_history.append(bar)

            # Build 1-minute bars
            minute_key = sim_time.replace(second=0)
            if len(self.minute_bars) == 0 or self.minute_bars[-1]['time'] != minute_key:
                self.minute_bars.append({
                    'time': minute_key,
                    'open': bar['open'],
                    'high': bar['high'],
                    'low': bar['low'],
                    'close': bar['close'],
                    'volume': bar['volume'],
                })
            else:
                m = self.minute_bars[-1]
                m['high'] = max(m['high'], bar['high'])
                m['low'] = min(m['low'], bar['low'])
                m['close'] = bar['close']
                m['volume'] += bar['volume']

            # Evaluate signal
            self._evaluate_signal(sim_time)

            # Status update
            if i - last_status_bar >= status_interval:
                pos_str = ""
                if self.in_trade and self.position:
                    opt = self._find_option_for_position(sim_time)
                    if opt:
                        pnl = ((opt['mark'] - self.position['entry_fill']) /
                               self.position['entry_fill'] * 100)
                        held = (sim_time - self.position['entry_time']).total_seconds()
                        pos_str = (f" | IN TRADE: {self.position['direction'].upper()} "
                                   f"${self.position['strike']} {pnl:+.1f}% ({held:.0f}s)")

                self.logger.log(
                    f"  📊 SPY ${self.spy_price:.2f} | "
                    f"Bar {i+1:,}/{len(self.spy_data):,} | "
                    f"Trades: {self.total_trades} ({self.wins}W/{self.losses}L) | "
                    f"P&L: ${self.total_pnl:+,.0f} | "
                    f"Capital: ${self.capital:,.0f}"
                    f"{pos_str}",
                    sim_time
                )
                last_status_bar = i

            # Real-time pacing
            if self.args.realtime:
                time.sleep(1)

        # Close any open position at end
        if self.in_trade and self.position:
            self.position['exit_reason'] = 'End of Data'
            last_time = self.spy_data.index[-1]
            last_opt = self._find_option_for_position(last_time)
            self._exit_position(last_time, last_opt)

        elapsed = time.time() - start_wall

        # Final summary
        self.logger.log("")
        self.logger.log("=" * 70)
        self.logger.log("  REPLAY SUMMARY")
        self.logger.log("=" * 70)
        self.logger.log(f"  Date:          {self.args.date}")
        self.logger.log(f"  Total Trades:  {self.total_trades}")
        self.logger.log(f"  Winners:       {self.wins}")
        self.logger.log(f"  Losers:        {self.losses}")
        if self.total_trades > 0:
            self.logger.log(f"  Win Rate:      {self.wins/self.total_trades*100:.1f}%")
            avg_pnl = self.total_pnl / self.total_trades
            self.logger.log(f"  Avg Trade:     ${avg_pnl:+,.0f}")
        self.logger.log(f"  Total P&L:     ${self.total_pnl:+,.0f}")
        self.logger.log(f"  Final Capital: ${self.capital:,.0f}")
        ret = (self.capital - self.initial_capital) / self.initial_capital * 100
        self.logger.log(f"  Return:        {ret:+.2f}%")
        self.logger.log(f"  Wall Time:     {elapsed:.1f}s ({len(self.spy_data)/elapsed:.0f} bars/sec)")
        self.logger.log("=" * 70)
        self.logger.log("")
        self.logger.log(f"  Trade log: {self.logger.trade_file}")
        self.logger.log(f"  Signal log: {self.logger.signal_file}")
        self.logger.log(f"  Console log: {self.logger.console_file}")


# =============================================================================
# MAIN
# =============================================================================

def parse_args():
    parser = argparse.ArgumentParser(
        description='SPY Options Scalper — Replay Mode (historical dry-run)'
    )
    parser.add_argument('--date', default='2026-02-06',
                        help='Date to replay (YYYY-MM-DD). Default: 2026-02-06')
    parser.add_argument('--capital', type=float, default=100000,
                        help='Starting capital (default: $100,000)')
    parser.add_argument('--min-size', type=float, default=MIN_POSITION_PCT,
                        help=f'Min position size %% (default: {MIN_POSITION_PCT})')
    parser.add_argument('--max-size', type=float, default=MAX_POSITION_PCT,
                        help=f'Max position size %% (default: {MAX_POSITION_PCT})')
    parser.add_argument('--realtime', action='store_true',
                        help='Pace replay at 1 second per bar (watch it trade)')
    parser.add_argument('--fast', action='store_true', default=True,
                        help='Instant replay (default)')
    return parser.parse_args()


def main():
    args = parse_args()

    if args.realtime:
        args.fast = False

    global MIN_POSITION_PCT, MAX_POSITION_PCT
    MIN_POSITION_PCT = args.min_size
    MAX_POSITION_PCT = args.max_size

    replay_date = args.date

    # Load data
    print(f"Loading 1-second SPY bars for {replay_date}...")
    spy_data = load_spy_bars(replay_date)
    print(f"  Loaded {len(spy_data):,} bars: {spy_data.index[0]} → {spy_data.index[-1]}")

    print(f"Loading options snapshots for {replay_date}...")
    snapshots, snapshot_times = load_options_snapshots(replay_date)
    print(f"  Loaded {len(snapshot_times)} snapshots: "
          f"{snapshot_times[0].strftime('%H:%M')} → {snapshot_times[-1].strftime('%H:%M')} ET")

    # Filter SPY data to times with options coverage
    first_snapshot = snapshot_times[0]
    spy_data = spy_data[spy_data.index >= first_snapshot]
    print(f"  Using {len(spy_data):,} bars with options coverage")
    print()

    # Set up
    logger = ReplayLogger(LOG_DIR, replay_date)
    options_interp = OptionsInterpolator(snapshots, snapshot_times)

    trader = ReplayTrader(args, logger, options_interp, spy_data)
    trader.run()


if __name__ == '__main__':
    main()
