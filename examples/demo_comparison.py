#!/usr/bin/env python3
"""
thats_my_quant Demo - Framework Comparison

Runs the same strategy on:
1. Our backtester (thats_my_quant)
2. Backtrader (industry standard)
3. SPY (buy-and-hold benchmark)

This validates our backtester produces accurate results.
"""

import warnings
warnings.filterwarnings('ignore')

import sys
from pathlib import Path
from datetime import date, timedelta
import pandas as pd
import numpy as np
import matplotlib.pyplot as plt

# Add parent dir to path
sys.path.insert(0, str(Path(__file__).parent.parent))

print("=" * 70)
print("thats_my_quant - Framework Comparison Demo")
print("=" * 70)
print()
print("Strategy: Red Day Momentum (Simplified for fair comparison)")
print("Entry: Buy when close < open (red day)")
print("Exit: 30 days time-based")
print("Period: 2023-01-01 to 2023-12-31")
print("Capital: $100,000")
print("Position Size: $5,000 per trade")
print("Max Positions: 5")
print()

# ============================================================================
# 1. OUR BACKTESTER
# ============================================================================
print("-" * 70)
print("1. Running thats_my_quant...")
print("-" * 70)

from backtester.yfinance_provider import YFinanceProvider
from backtester.calculation import DayChange
from backtester.condition import LessThan
from backtester.entryrule import EntryRule
from backtester.exitrule import TimeBasedExit
from backtester.positionsizer import FixedDollarAmount
from backtester.strategy import Strategy
from backtester.backtester import Backtester
import logging

logging.getLogger('backtester').setLevel(logging.ERROR)

START_DATE = date(2023, 1, 1)
END_DATE = date(2023, 12, 31)
INITIAL_CAPITAL = 100000
UNIVERSE = ['AAPL', 'MSFT', 'GOOGL', 'AMZN', 'NVDA']

data_provider = YFinanceProvider()

entry_rule = EntryRule(
    calculation=DayChange(),
    condition=LessThan(0),  # Any red day
    signal_type='red_day',
    priority=1.0
)

strategy = Strategy(
    name="Red Day Strategy",
    entry_rules=[entry_rule],
    exit_rules=TimeBasedExit(holding_days=30),
    position_sizer=FixedDollarAmount(dollar_amount=5000),
    universe=UNIVERSE
)

backtester = Backtester(
    strategy=strategy,
    data_provider=data_provider,
    start_date=START_DATE,
    end_date=END_DATE,
    initial_capital=INITIAL_CAPITAL,
    commission=0.0,
    slippage=0.0,
    max_positions=5
)

our_results = backtester.run()
our_equity = our_results.get_equity_curve()

print(f"   Total Return: {our_results.total_return:.2%}")
print(f"   Sharpe Ratio: {our_results.sharpe_ratio:.2f}")
print(f"   Total Trades: {our_results.total_trades}")
print()

# ============================================================================
# 2. BACKTRADER
# ============================================================================
print("-" * 70)
print("2. Running Backtrader...")
print("-" * 70)

import backtrader as bt
import yfinance as yf

class RedDayStrategy(bt.Strategy):
    """Backtrader: Red day entry + 30-day time exit."""

    params = (
        ('position_size', 5000),
        ('holding_days', 30),
    )

    def __init__(self):
        self.entry_dates = {}

    def next(self):
        current_date = self.datas[0].datetime.date(0)

        # Exit positions held for 30 days
        for data in self.datas:
            pos = self.getposition(data)
            if pos.size > 0:
                ticker = data._name
                if ticker in self.entry_dates:
                    days_held = (current_date - self.entry_dates[ticker]).days
                    if days_held >= self.params.holding_days:
                        self.close(data)
                        del self.entry_dates[ticker]

        # Count open positions
        open_positions = sum(1 for d in self.datas if self.getposition(d).size > 0)

        # Entry: Red day (close < open)
        if open_positions < 5:
            for data in self.datas:
                if self.getposition(data).size == 0:
                    if data.close[0] < data.open[0]:
                        price = data.close[0]
                        shares = int(self.params.position_size / price)
                        if shares > 0 and self.broker.getcash() >= shares * price:
                            self.buy(data, size=shares)
                            self.entry_dates[data._name] = current_date
                            open_positions += 1
                            if open_positions >= 5:
                                break

# Set up Backtrader
cerebro = bt.Cerebro()
cerebro.addstrategy(RedDayStrategy)
cerebro.broker.setcash(INITIAL_CAPITAL)
cerebro.broker.setcommission(commission=0.0)

# Add data feeds
for ticker in UNIVERSE:
    data = yf.download(ticker, start=START_DATE, end=END_DATE + timedelta(days=1),
                       progress=False, auto_adjust=True)
    if not data.empty:
        # Fix for newer yfinance: flatten multi-level columns
        if isinstance(data.columns, pd.MultiIndex):
            data.columns = data.columns.get_level_values(0)
        data_feed = bt.feeds.PandasData(dataname=data, name=ticker)
        cerebro.adddata(data_feed)

# Add analyzer for equity curve
cerebro.addanalyzer(bt.analyzers.TimeReturn, _name='returns', timeframe=bt.TimeFrame.Days)

# Run
bt_results = cerebro.run()
bt_final = cerebro.broker.getvalue()
bt_return = (bt_final - INITIAL_CAPITAL) / INITIAL_CAPITAL

# Get Backtrader equity curve
bt_returns = bt_results[0].analyzers.returns.get_analysis()
bt_equity_values = [INITIAL_CAPITAL]
for dt, ret in sorted(bt_returns.items()):
    bt_equity_values.append(bt_equity_values[-1] * (1 + ret))

# Build dates list
bt_dates = [START_DATE] + [dt.date() if hasattr(dt, 'date') else dt for dt in sorted(bt_returns.keys())]

print(f"   Total Return: {bt_return:.2%}")
print(f"   Final Value: ${bt_final:,.2f}")
print()

# ============================================================================
# 3. SPY BENCHMARK
# ============================================================================
print("-" * 70)
print("3. Fetching SPY benchmark...")
print("-" * 70)

spy_data = yf.download('SPY', start=START_DATE, end=END_DATE + timedelta(days=1),
                       progress=False, auto_adjust=True)
# Fix for newer yfinance: flatten multi-level columns
if isinstance(spy_data.columns, pd.MultiIndex):
    spy_data.columns = spy_data.columns.get_level_values(0)
spy_return = (spy_data['Close'].iloc[-1] / spy_data['Close'].iloc[0]) - 1
spy_equity = (spy_data['Close'] / spy_data['Close'].iloc[0]) * INITIAL_CAPITAL

print(f"   SPY Return: {spy_return:.2%}")
print()

# ============================================================================
# COMPARISON SUMMARY
# ============================================================================
print("=" * 70)
print("COMPARISON RESULTS")
print("=" * 70)
print()
print(f"{'Framework':<20} {'Return':>12} {'vs SPY':>12}")
print("-" * 44)
print(f"{'thats_my_quant':<20} {our_results.total_return:>11.2%} {our_results.total_return - spy_return:>+11.2%}")
print(f"{'Backtrader':<20} {bt_return:>11.2%} {bt_return - spy_return:>+11.2%}")
print(f"{'SPY (benchmark)':<20} {spy_return:>11.2%} {'--':>12}")
print()

# Check accuracy
diff = abs(our_results.total_return - bt_return)
if diff < 0.02:  # Within 2%
    print(f"ACCURACY CHECK: PASSED (difference: {diff:.2%})")
else:
    print(f"ACCURACY CHECK: DIFFERENCE of {diff:.2%} (investigate if >5%)")
print()

# ============================================================================
# PLOT
# ============================================================================
print("Generating comparison plots...")

fig, (ax1, ax2) = plt.subplots(2, 1, figsize=(14, 10))

# --- Equity Curve Plot ---
# Normalize all to $100 starting point for easy comparison
our_normalized = (our_equity['equity'] / INITIAL_CAPITAL) * 100
bt_normalized = np.array(bt_equity_values) / INITIAL_CAPITAL * 100
spy_normalized = (spy_equity / INITIAL_CAPITAL) * 100

ax1.plot(our_equity['date'], our_normalized,
         linewidth=2.5, color='#2E86AB', label='thats_my_quant')
ax1.plot(bt_dates[:len(bt_normalized)], bt_normalized,
         linewidth=2.5, color='#28A745', linestyle='--', label='Backtrader')
ax1.plot(spy_data.index, spy_normalized,
         linewidth=2, color='#808080', linestyle=':', label='SPY', alpha=0.8)

ax1.set_xlabel('Date', fontsize=12)
ax1.set_ylabel('Growth of $100', fontsize=12)
ax1.set_title('Equity Curve Comparison: thats_my_quant vs Backtrader vs SPY', fontsize=14)
ax1.grid(True, alpha=0.3)
ax1.legend(loc='upper left', fontsize=11)

# Add returns annotation
textstr = (f'thats_my_quant: {our_results.total_return:+.1%}\n'
           f'Backtrader: {bt_return:+.1%}\n'
           f'SPY: {spy_return:+.1%}\n'
           f'Alpha vs SPY: {our_results.total_return - spy_return:+.1%}')
props = dict(boxstyle='round', facecolor='wheat', alpha=0.8)
ax1.text(0.98, 0.02, textstr, transform=ax1.transAxes, fontsize=10,
         verticalalignment='bottom', horizontalalignment='right', bbox=props)

# --- Drawdown Plot ---
# Calculate drawdowns
our_dd = (our_equity['equity'] - our_equity['equity'].cummax()) / our_equity['equity'].cummax()

bt_equity_series = pd.Series(bt_equity_values)
bt_dd = (bt_equity_series - bt_equity_series.cummax()) / bt_equity_series.cummax()

spy_dd = (spy_equity - spy_equity.cummax()) / spy_equity.cummax()

ax2.fill_between(our_equity['date'], our_dd, 0, alpha=0.3, color='#2E86AB')
ax2.plot(our_equity['date'], our_dd, linewidth=1.5, color='#2E86AB', label='thats_my_quant')
ax2.plot(bt_dates[:len(bt_dd)], bt_dd, linewidth=1.5, color='#28A745',
         linestyle='--', label='Backtrader')
ax2.plot(spy_data.index, spy_dd, linewidth=1.5, color='#808080',
         linestyle=':', label='SPY', alpha=0.8)

ax2.set_xlabel('Date', fontsize=12)
ax2.set_ylabel('Drawdown', fontsize=12)
ax2.set_title('Drawdown Comparison', fontsize=14)
ax2.grid(True, alpha=0.3)
ax2.legend(loc='lower left', fontsize=11)
ax2.yaxis.set_major_formatter(plt.FuncFormatter(lambda x, p: f'{x:.0%}'))

# Add drawdown annotation
textstr = (f'Max DD:\n'
           f'  thats_my_quant: {our_results.max_drawdown:.1%}\n'
           f'  SPY: {abs(spy_dd.min()):.1%}')
props = dict(boxstyle='round', facecolor='wheat', alpha=0.8)
ax2.text(0.98, 0.02, textstr, transform=ax2.transAxes, fontsize=10,
         verticalalignment='bottom', horizontalalignment='right', bbox=props)

plt.tight_layout()
plt.savefig('comparison_plot.png', dpi=150, bbox_inches='tight')
print("Saved: comparison_plot.png")
plt.show()

print()
print("=" * 70)
print("Demo complete!")
print("=" * 70)
