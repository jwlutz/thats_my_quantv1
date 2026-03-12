#!/usr/bin/env python
"""
15-Minute Options Scalping Backtest with 1-SECOND RESOLUTION + INDICATORS
Uses actual options chain snapshots + per-second Greeks interpolation + ATR/MACD filter

Same strategy as backtest_15min_with_indicators.py but evaluating every second
instead of every minute for more precise entry/exit timing.
"""

import pandas as pd
import numpy as np
import sys
from datetime import datetime, timedelta
import glob
import argparse

sys.path.append('/Users/nate/quant/thats_my_quantv1')

from backtester.positionsizer import SignalWeighted
from backtest_multi_factor_weighted import calculate_multi_factor_signal
from backtester.indicators import compute_indicators

print("=" * 80)
print("15-MINUTE OPTIONS SCALPING - 1-SECOND RESOLUTION + INDICATORS")
print("Using Feb 06, 2026 Options Snapshots + 1-Second SPY Bars")
print("=" * 80)
print()

# =============================================================================
# CONFIGURATION
# =============================================================================
def parseargs():
    parser = argparse.ArgumentParser(description="Backtest 15-minute options scalping strategy with 1-second resolution and indicators.")
    parser.add_argument("--date", type=str, help="Backtest date in YYYY-MM-DD format")
    return parser.parse_args()
BACKTEST_DATE = parseargs().date
BACKTEST_START_HOUR = 7       # PST (10 AM EST)
BACKTEST_END_HOUR = 12        # PST (3 PM EST)

# =============================================================================
# PARAMETERS (identical to backtest_15min_with_indicators.py)
# =============================================================================

HOLD_MINUTES = 15
INITIAL_CAPITAL = 10000
TARGET_DELTA_MIN = 0.60
TARGET_DELTA_MAX = 0.80
MIN_SIGNAL_THRESHOLD = 0.36  # Same as indicators version
PROFIT_TARGET_PCT = 30.0
STOP_LOSS_PCT = 5.0
CAP_AT_TARGET_LEVELS = True

MAX_POSITION_PCT = 10.0
MIN_POSITION_PCT = 5.0

# With 1-sec data, we need cooldown to avoid re-entering immediately
COOLDOWN_SECONDS = 60  # Wait 60 seconds after exit before next entry

# Indicator lookback in seconds (60 seconds = same as 60 1-min bars for indicator calc)
INDICATOR_LOOKBACK = 60

# Trading window
TRADING_START_TIME = pd.to_datetime(f'{BACKTEST_DATE} {BACKTEST_START_HOUR:02d}:00:00').tz_localize('America/Los_Angeles').tz_convert('America/New_York')
TRADING_END_TIME = pd.to_datetime(f'{BACKTEST_DATE} {BACKTEST_END_HOUR:02d}:00:00').tz_localize('America/Los_Angeles').tz_convert('America/New_York')

# =============================================================================
# LOAD SPY 1-SECOND DATA
# =============================================================================

print(f"Loading SPY 1-second data for {BACKTEST_DATE}...")
spy_data = pd.read_csv(f'/Users/nate/quant/thats_my_quantv1/1_month_data/spy_1sec_feb{BACKTEST_DATE[-2:]}.csv',
                        index_col=0, parse_dates=True)
spy_data.columns = spy_data.columns.str.lower()
spy_data = spy_data.between_time('09:30', '16:00')
print(f"Loaded {len(spy_data):,} 1-second bars")
if len(spy_data) == 0:
    print("ERROR: No SPY 1-second bars found after filtering to market hours (09:30-16:00).")
    print("  Check that the file '/Users/nate/quant/thats_my_quantv1/1_month_data/spy_1sec_feb06.csv' exists and contains data for the date you requested.")
    sys.exit(1)
print(f"SPY data range: {spy_data.index[0]} to {spy_data.index[-1]}")
print()

# =============================================================================
# COMPUTE INDICATORS ON 1-MINUTE RESAMPLED DATA, THEN MAP BACK
# =============================================================================

# ATR and MACD need meaningful bars — compute on 1-minute resampled data
# then forward-fill to each second
print("Computing indicators (ATR-14, MACD) on 1-minute resampled bars...")

spy_1min = spy_data['close'].resample('1min').agg(
    open='first', high='max', low='min', close='last'
).dropna()
# Bring volume along
spy_1min['volume'] = spy_data['volume'].resample('1min').sum()
spy_1min = spy_1min.rename(columns={'open': 'open', 'high': 'high', 'low': 'low', 'close': 'close'})

# Compute indicators on 1-min data
spy_1min = compute_indicators(spy_1min, close_col='close')
spy_1min['macd_signal_change'] = spy_1min['macd_signal'].diff()
spy_1min['atr_change'] = spy_1min['atr_14'].diff()
spy_1min['indicator_signal'] = 0
spy_1min.loc[(spy_1min['macd_signal_change'] > 0) & (spy_1min['atr_change'] > 0), 'indicator_signal'] = 1

# Map indicator signal back to 1-second data via forward-fill
# For each second, use the indicator signal from the most recent completed minute
spy_data['indicator_signal'] = spy_1min['indicator_signal'].reindex(spy_data.index, method='ffill').fillna(0).astype(int)

print(f"Indicator signals mapped to 1-sec data. Seconds with signal=1: {(spy_data['indicator_signal'] == 1).sum():,}")
print()

# =============================================================================
# LOAD ALL OPTIONS SNAPSHOTS
# =============================================================================

date_formatted = BACKTEST_DATE.replace('-', '')
date_path = BACKTEST_DATE

print(f"Loading options chain snapshots from {BACKTEST_DATE}...")
options_files = sorted(glob.glob(f'/Users/nate/Options_data/intraday/*/{date_path}/SPY_options_{date_formatted}_*.csv'))

if len(options_files) == 0:
    print("ERROR: No options snapshots found!")
    sys.exit(1)

print(f"Found {len(options_files)} options snapshots")

options_snapshots = {}
backtest_year, backtest_month, backtest_day = map(int, BACKTEST_DATE.split('-'))

for file_path in options_files:
    filename = file_path.split('/')[-1]
    time_str = filename.split('_')[-1].replace('.csv', '')
    hour = int(time_str[:2])
    minute = int(time_str[2:])
    
    snapshot_time = pd.Timestamp(year=backtest_year, month=backtest_month, day=backtest_day,
                                  hour=hour, minute=minute, tz='America/Los_Angeles').tz_convert('America/New_York')
    
    try:
        df = pd.read_csv(file_path)
        options_snapshots[snapshot_time] = df
    except Exception as e:
        print(f"Warning: Could not load {filename}: {e}")

snapshot_times = sorted(options_snapshots.keys())
if len(snapshot_times) == 0:
    print("ERROR: No valid options snapshots were loaded. Check the options snapshot directory and CSV formats.")
    print(f"  Searched pattern: /Users/nate/Options_data/intraday/*/{date_path}/SPY_options_{date_formatted}_*.csv")
    sys.exit(1)
print(f"Loaded {len(snapshot_times)} snapshots from {snapshot_times[0].strftime('%H:%M')} to {snapshot_times[-1].strftime('%H:%M')} ET")
print()

# Filter SPY data to times with options coverage
first_snapshot = snapshot_times[0]
spy_data = spy_data[(spy_data.index >= first_snapshot)]
print(f"Using SPY data from {spy_data.index[0].strftime('%H:%M:%S')} to {spy_data.index[-1].strftime('%H:%M:%S')}")
print(f"Total bars for backtest: {len(spy_data):,}")
print()

# =============================================================================
# HELPER FUNCTIONS (identical to original)
# =============================================================================

def find_best_option(options_df, target_delta_min, target_delta_max, option_type='call'):
    type_code = 'C' if option_type == 'call' else 'P'
    options = options_df[options_df['type'] == type_code].copy()
    
    if len(options) == 0:
        return None
    
    options['delta_abs'] = options['delta'].abs()
    in_range = options[(options['delta_abs'] >= target_delta_min) & (options['delta_abs'] <= target_delta_max)]
    
    if len(in_range) == 0:
        options['delta_diff'] = abs(options['delta_abs'] - (target_delta_min + target_delta_max) / 2)
        best = options.loc[options['delta_diff'].idxmin()]
    else:
        target_mid = (target_delta_min + target_delta_max) / 2
        in_range['delta_diff'] = abs(in_range['delta_abs'] - target_mid)
        best = in_range.loc[in_range['delta_diff'].idxmin()]
    
    return {
        'strike': best['strike'],
        'bid': best['bid'],
        'ask': best['ask'],
        'mark': (best['bid'] + best['ask']) / 2,
        'delta': best['delta'],
        'gamma': best['gamma'],
        'vega': best['vega'],
        'theta': best['theta'],
        'iv': best['implied_volatility'],
        'expiration': best['expiration']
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
        'vega': row['vega'],
        'theta': row['theta'],
        'iv': row['implied_volatility'],
        'expiration': row['expiration']
    }


def interpolate_option_greeks(current_time, spy_price, option_type='call'):
    """
    Interpolate Greeks and price between snapshots — called every SECOND now.
    """
    before_time = None
    after_time = None
    
    for t in snapshot_times:
        if t <= current_time:
            before_time = t
        if t > current_time and after_time is None:
            after_time = t
            break
    
    if before_time is None:
        before_time = snapshot_times[0]
    if after_time is None:
        after_time = snapshot_times[-1]
        before_time = snapshot_times[-1]
    
    if before_time == current_time:
        return find_best_option(options_snapshots[before_time], TARGET_DELTA_MIN, TARGET_DELTA_MAX, option_type)
    
    before_option = find_best_option(options_snapshots[before_time], TARGET_DELTA_MIN, TARGET_DELTA_MAX, option_type)
    if before_option is None:
        return None
    
    if after_time == before_time:
        return before_option
    
    after_option = find_best_option(options_snapshots[after_time], TARGET_DELTA_MIN, TARGET_DELTA_MAX, option_type)
    if after_option is None:
        return before_option
    
    total_seconds = (after_time - before_time).total_seconds()
    elapsed_seconds = (current_time - before_time).total_seconds()
    weight = elapsed_seconds / total_seconds if total_seconds > 0 else 0.5
    
    interpolated = {
        'strike': before_option['strike'],
        'bid': before_option['bid'] * (1 - weight) + after_option['bid'] * weight,
        'ask': before_option['ask'] * (1 - weight) + after_option['ask'] * weight,
        'delta': before_option['delta'] * (1 - weight) + after_option['delta'] * weight,
        'gamma': before_option['gamma'] * (1 - weight) + after_option['gamma'] * weight,
        'vega': before_option['vega'] * (1 - weight) + after_option['vega'] * weight,
        'theta': before_option['theta'] * (1 - weight) + after_option['theta'] * weight,
        'iv': before_option['iv'] * (1 - weight) + after_option['iv'] * weight,
        'expiration': before_option['expiration']
    }
    interpolated['mark'] = (interpolated['bid'] + interpolated['ask']) / 2
    
    return interpolated


# Pre-compute snapshot lookups for speed (avoid iterating snapshot_times 12k+ times)
print("Pre-computing snapshot brackets for each second...")
snapshot_before = {}
snapshot_after = {}
for idx_time in spy_data.index:
    b = None
    a = None
    for t in snapshot_times:
        if t <= idx_time:
            b = t
        if t > idx_time and a is None:
            a = t
            break
    snapshot_before[idx_time] = b
    snapshot_after[idx_time] = a
print("Done.")
print()

# Cache find_best_option results per snapshot to avoid re-scanning chains
_option_cache = {}

def find_best_option_cached(snapshot_time, option_type):
    key = (snapshot_time, option_type)
    if key not in _option_cache:
        _option_cache[key] = find_best_option(options_snapshots[snapshot_time], TARGET_DELTA_MIN, TARGET_DELTA_MAX, option_type)
    return _option_cache[key]


def interpolate_option_greeks_fast(current_time, spy_price, option_type='call'):
    """Faster interpolation using pre-computed brackets and cached option lookups.
    
    Picks the best-delta contract from the nearest (before) snapshot,
    then uses interpolate_for_strike_fast() to interpolate that SAME contract
    across both bracketing snapshots — so we never blend two different
    contracts together.
    """
    before_time = snapshot_before.get(current_time)
    after_time = snapshot_after.get(current_time)
    
    if before_time is None:
        before_time = snapshot_times[0]
    if after_time is None:
        after_time = snapshot_times[-1]
        before_time = snapshot_times[-1]
    
    # Pick the best contract from the before snapshot
    before_option = find_best_option_cached(before_time, option_type)
    if before_option is None:
        return None
    
    # If we're exactly on a snapshot, return directly
    if before_time == current_time or after_time == before_time:
        return before_option
    
    # Interpolate the SAME contract (strike + type + expiration) across
    # both snapshots instead of blending two different contracts
    strike = before_option['strike']
    expiration = before_option.get('expiration')
    interpolated = interpolate_for_strike_fast(
        current_time, strike, option_type, expiration
    )
    return interpolated if interpolated is not None else before_option


# --- Contract-anchored lookup (for exit pricing) ---

_strike_cache = {}

def find_option_by_strike_cached(snapshot_time, strike, option_type, expiration=None):
    key = (snapshot_time, strike, option_type, str(expiration))
    if key not in _strike_cache:
        _strike_cache[key] = find_option_by_strike(options_snapshots[snapshot_time], strike, option_type, expiration)
    return _strike_cache[key]


def interpolate_for_strike_fast(current_time, strike, option_type='call', expiration=None):
    """
    Interpolate Greeks for a SPECIFIC contract between the two bracketing snapshots.
    Used for exit pricing so we always price the same contract we entered.
    """
    before_time = snapshot_before.get(current_time)
    after_time = snapshot_after.get(current_time)

    if before_time is None:
        before_time = snapshot_times[0]
    if after_time is None:
        after_time = snapshot_times[-1]
        before_time = snapshot_times[-1]

    before_option = find_option_by_strike_cached(before_time, strike, option_type, expiration)

    if before_time == current_time or after_time == before_time:
        return before_option  # may be None

    after_option = find_option_by_strike_cached(after_time, strike, option_type, expiration)

    # Fall back if one side missing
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
        'expiration': before_option['expiration']
    }
    interpolated['mark'] = (interpolated['bid'] + interpolated['ask']) / 2

    return interpolated


# =============================================================================
# BACKTEST LOGIC — EVERY SECOND
# =============================================================================

HOLD_SECONDS = HOLD_MINUTES * 60  # 15 min = 900 seconds

print("Running 15-minute scalping backtest at 1-SECOND resolution...")
print(f"Target delta range: {TARGET_DELTA_MIN:.2f} - {TARGET_DELTA_MAX:.2f}")
print(f"Minimum signal threshold: {MIN_SIGNAL_THRESHOLD:.2f}")
print(f"Hold period: {HOLD_MINUTES} minutes ({HOLD_SECONDS} seconds)")
print(f"Cooldown between trades: {COOLDOWN_SECONDS} seconds")
print()

trades = []
capital = INITIAL_CAPITAL
in_trade = False
entry_time = None
entry_option = None
entry_contracts = None
entry_spy_price = None
entry_signal = None
entry_option_type = None
last_exit_time = None

recent_ivs = []
n_bars = len(spy_data)

# Momentum lookback in seconds (equivalent to 6 minutes of 1-min bars)
MOMENTUM_LOOKBACK = 360  # 6 minutes * 60 seconds

# Warmup: need enough bars for momentum calculation
WARMUP = max(MOMENTUM_LOOKBACK, INDICATOR_LOOKBACK)

progress_interval = n_bars // 20  # Print progress every 5%

for i in range(WARMUP, n_bars):
    current_time = spy_data.index[i]
    current_bar = spy_data.iloc[i]
    spy_price = current_bar['close']
    
    # Progress indicator
    if i % progress_interval == 0:
        pct = i / n_bars * 100
        print(f"  Processing... {pct:.0f}% ({current_time.strftime('%H:%M:%S')})")
    
    if in_trade:
        # Check exit every second
        seconds_elapsed = (current_time - entry_time).total_seconds()
        
        # Price the SAME contract we entered (strike + type + expiration)
        current_option = interpolate_for_strike_fast(
            current_time, entry_option['strike'],
            option_type=entry_option_type,
            expiration=entry_option.get('expiration')
        )
        if current_option is None:
            continue
        
        current_mark = current_option['mark']
        entry_mark = entry_option['mark']
        pnl_pct = ((current_mark - entry_mark) / entry_mark) * 100
        
        should_exit = False
        exit_reason = None
        
        if pnl_pct >= PROFIT_TARGET_PCT:
            should_exit = True
            if CAP_AT_TARGET_LEVELS:
                pnl_pct = PROFIT_TARGET_PCT
            exit_reason = f"Profit Target ({pnl_pct:.1f}%)"
        elif pnl_pct <= -STOP_LOSS_PCT:
            should_exit = True
            if CAP_AT_TARGET_LEVELS:
                pnl_pct = -STOP_LOSS_PCT
            exit_reason = f"Stop Loss ({pnl_pct:.1f}%)"
        elif seconds_elapsed >= HOLD_SECONDS:
            should_exit = True
            exit_reason = f"Time Limit ({seconds_elapsed / 60:.1f} min)"
        
        if should_exit:
            exit_spy_price = spy_price
            exit_option = current_option
            
            option_pnl_per_contract = (entry_mark * (pnl_pct / 100)) * 100
            total_pnl = entry_contracts * option_pnl_per_contract
            capital += total_pnl
            
            trade_record = {
                'entry_time': entry_time,
                'exit_time': current_time,
                'hold_seconds': seconds_elapsed,
                'hold_minutes': seconds_elapsed / 60,
                'exit_reason': exit_reason,
                'option_type': entry_option_type,
                'entry_spy': entry_spy_price,
                'exit_spy': exit_spy_price,
                'spy_move_pct': ((exit_spy_price - entry_spy_price) / entry_spy_price) * 100,
                'strike': entry_option['strike'],
                'entry_option_mark': entry_mark,
                'exit_option_mark': current_mark,
                'entry_delta': entry_option['delta'],
                'entry_gamma': entry_option['gamma'],
                'entry_iv': entry_option['iv'],
                'contracts': entry_contracts,
                'pnl_per_contract': option_pnl_per_contract,
                'total_pnl': total_pnl,
                'pnl_pct': pnl_pct,
                'signal_strength': entry_signal,
                'capital': capital
            }
            trades.append(trade_record)
            
            in_trade = False
            last_exit_time = current_time
            
        continue
    
    # ENTRY LOGIC
    
    # Trading window filter
    if current_time < TRADING_START_TIME or current_time > TRADING_END_TIME:
        continue
    
    # Cooldown after last exit
    if last_exit_time is not None:
        if (current_time - last_exit_time).total_seconds() < COOLDOWN_SECONDS:
            continue
    
    # Only evaluate entries once per second (data is already 1-sec, so this is every bar)
    # But to avoid thrashing, only check momentum every N seconds
    # We'll check every bar since we have cooldown protection
    
    # Need enough history for momentum
    if i < MOMENTUM_LOOKBACK:
        continue
    
    # Calculate momentum over last 6 minutes (360 seconds of 1-sec bars)
    recent_prices = spy_data.iloc[i - MOMENTUM_LOOKBACK:i + 1]['close'].values
    
    # Subsample to ~6 points for ROC (every 60 seconds)
    price_samples = recent_prices[::60]
    if len(price_samples) < 2:
        continue
    
    roc = (price_samples[-1] - price_samples[0]) / price_samples[0] * 100
    direction = 'call' if roc >= 0 else 'put'
    
    current_option = interpolate_option_greeks_fast(current_time, spy_price, option_type=direction)
    if current_option is None:
        continue
    
    # Track IV
    recent_ivs.append(current_option['iv'])
    if len(recent_ivs) > 3600:  # Keep last hour of IVs
        recent_ivs = recent_ivs[-3600:]
    
    recent_iv_low = min(recent_ivs) if recent_ivs else current_option['iv']
    recent_iv_high = max(recent_ivs) if recent_ivs else current_option['iv']
    
    # Estimate liquidity
    hour = current_time.hour
    if 10 <= hour < 15:
        volume = 8000
        open_interest = 15000
    else:
        volume = 3000
        open_interest = 8000
    
    # DTE
    expiration = pd.to_datetime(current_option['expiration']).tz_localize('America/New_York')
    dte = (expiration - current_time).days + (expiration - current_time).seconds / 86400
    
    # Multi-factor signal — use subsampled prices for momentum calc
    signal_strength, factors, calc_direction = calculate_multi_factor_signal(
        delta=current_option['delta'],
        gamma=current_option['gamma'],
        spot_price=spy_price,
        recent_prices=price_samples,
        bid=current_option['bid'],
        ask=current_option['ask'],
        mark=current_option['mark'],
        volume=volume,
        open_interest=open_interest,
        current_iv=current_option['iv'],
        recent_iv_low=recent_iv_low,
        recent_iv_high=recent_iv_high,
        dte=dte
    )
    
    # Indicator boost (from 1-min indicators mapped to seconds)
    if current_bar['indicator_signal'] == 1:
        signal_strength = min(signal_strength * 1.15, 1.0)
    
    if signal_strength < MIN_SIGNAL_THRESHOLD:
        continue
    
    # Position sizing
    signal_range = 1.0 - MIN_SIGNAL_THRESHOLD
    signal_normalized = (signal_strength - MIN_SIGNAL_THRESHOLD) / signal_range
    position_pct = MIN_POSITION_PCT + (MAX_POSITION_PCT - MIN_POSITION_PCT) * signal_normalized
    position_pct = min(position_pct, MAX_POSITION_PCT)
    
    position_value = capital * (position_pct / 100)
    contracts = int(position_value / (current_option['mark'] * 100))
    
    if contracts < 1:
        continue
    
    # ENTER TRADE
    in_trade = True
    entry_time = current_time
    entry_option = current_option
    entry_contracts = int(contracts)
    entry_spy_price = spy_price
    entry_signal = signal_strength
    entry_option_type = direction
    
    print(f"  ENTRY @ {entry_time.strftime('%H:%M:%S')} | {direction.upper()} | SPY: ${spy_price:.2f} | "
          f"Strike: {current_option['strike']:.0f} | Signal: {signal_strength:.3f} | {entry_contracts} contracts")

# =============================================================================
# RESULTS
# =============================================================================

print()
print("=" * 80)
print("BACKTEST RESULTS — 1-SECOND RESOLUTION")
print("=" * 80)
print()

if len(trades) == 0:
    print("No trades executed!")
    print(f"Final capital: ${capital:,.0f}")
else:
    trades_df = pd.DataFrame(trades)
    
    total_trades = len(trades_df)
    winning_trades = len(trades_df[trades_df['total_pnl'] > 0])
    losing_trades = len(trades_df[trades_df['total_pnl'] <= 0])
    win_rate = winning_trades / total_trades * 100
    
    total_pnl = trades_df['total_pnl'].sum()
    avg_pnl = trades_df['total_pnl'].mean()
    avg_win = trades_df[trades_df['total_pnl'] > 0]['total_pnl'].mean() if winning_trades > 0 else 0
    avg_loss = trades_df[trades_df['total_pnl'] <= 0]['total_pnl'].mean() if losing_trades > 0 else 0
    
    final_capital = capital
    total_return_pct = (final_capital - INITIAL_CAPITAL) / INITIAL_CAPITAL * 100
    
    print(f"Resolution:      1-SECOND (vs 1-minute in original)")
    print(f"Bars evaluated:  {len(spy_data):,} seconds")
    print()
    print(f"Initial Capital: ${INITIAL_CAPITAL:,.0f}")
    print(f"Final Capital:   ${final_capital:,.0f}")
    print(f"Total Return:    ${total_pnl:,.0f} ({total_return_pct:+.2f}%)")
    print()
    
    print(f"Total Trades:    {total_trades}")
    print(f"Winners:         {winning_trades} ({win_rate:.1f}%)")
    print(f"Losers:          {losing_trades}")
    print()
    
    print(f"Average P&L:     ${avg_pnl:,.0f}")
    print(f"Average Win:     ${avg_win:,.0f}")
    print(f"Average Loss:    ${avg_loss:,.0f}")
    if avg_loss != 0:
        print(f"Win/Loss Ratio:  {abs(avg_win / avg_loss):.2f}")
    print()
    
    print(f"Best Trade:      ${trades_df['total_pnl'].max():,.0f}")
    print(f"Worst Trade:     ${trades_df['total_pnl'].min():,.0f}")
    print()
    
    # Hold time analysis
    print("Hold Time Analysis:")
    print(f"  Avg Hold:  {trades_df['hold_seconds'].mean():.0f} sec ({trades_df['hold_minutes'].mean():.1f} min)")
    print(f"  Min Hold:  {trades_df['hold_seconds'].min():.0f} sec")
    print(f"  Max Hold:  {trades_df['hold_seconds'].max():.0f} sec")
    print()
    
    # Signal strength analysis
    print("Signal Strength Analysis:")
    print(f"  Average Signal:  {trades_df['signal_strength'].mean():.3f}")
    print(f"  Signal Range:    {trades_df['signal_strength'].min():.3f} - {trades_df['signal_strength'].max():.3f}")
    if len(trades_df) > 3:
        correlation = trades_df['signal_strength'].corr(trades_df['total_pnl'])
        print(f"  Signal/P&L Corr: {correlation:+.3f}")
    print()
    
    # Greeks analysis
    print("Greeks Analysis:")
    print(f"  Avg Entry Delta: {trades_df['entry_delta'].mean():.3f}")
    print(f"  Avg Entry Gamma: {trades_df['entry_gamma'].mean():.4f}")
    print(f"  Avg Entry IV:    {trades_df['entry_iv'].mean():.3f}")
    print()
    
    # Exit reason breakdown
    print("Exit Reason Breakdown:")
    exit_counts = trades_df['exit_reason'].value_counts()
    for reason, count in exit_counts.items():
        pct = count / total_trades * 100
        avg_pnl_reason = trades_df[trades_df['exit_reason'] == reason]['total_pnl'].mean()
        print(f"  {reason}: {count} trades ({pct:.1f}%) - Avg P&L: ${avg_pnl_reason:,.0f}")
    print()
    
    # Save results
    output_file = f'1_month_data/backtest_1sec_with_indicators_{BACKTEST_DATE.replace("-", "_")}.csv'
    trades_df.to_csv(output_file, index=False)
    print(f"Trades saved to: {output_file}")
    print()
    
    # Show all trades
    print("=" * 80)
    print("ALL TRADES")
    print("=" * 80)
    print()
    
    for idx, trade in trades_df.iterrows():
        status = "✅ WIN" if trade['total_pnl'] > 0 else "❌ LOSS"
        print(f"Trade {idx + 1}: {status}")
        print(f"  Entry:  {trade['entry_time'].strftime('%H:%M:%S')} @ SPY ${trade['entry_spy']:.2f} | "
              f"{trade['option_type'].upper()} Strike {trade['strike']:.0f}")
        print(f"  Exit:   {trade['exit_time'].strftime('%H:%M:%S')} @ SPY ${trade['exit_spy']:.2f} ({trade['spy_move_pct']:+.2f}%)")
        print(f"  Hold:   {trade['hold_seconds']:.0f}s ({trade['hold_minutes']:.1f} min) | {trade['exit_reason']}")
        print(f"  Signal: {trade['signal_strength']:.3f} | Delta: {trade['entry_delta']:.2f} | Gamma: {trade['entry_gamma']:.4f}")
        print(f"  Option: ${trade['entry_option_mark']:.2f} → ${trade['exit_option_mark']:.2f} ({trade['pnl_pct']:+.1f}%)")
        print(f"  P&L:    ${trade['total_pnl']:,.0f} | {trade['contracts']:.0f} contracts | Capital: ${trade['capital']:,.0f}")
        print()

print("=" * 80)
print("BACKTEST COMPLETE — 1-SECOND RESOLUTION")
print("=" * 80)
