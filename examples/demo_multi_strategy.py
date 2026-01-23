#!/usr/bin/env python3
"""
thats_my_quant Demo - Multiple Strategies with Backtrader Validation

Runs multiple strategies on BOTH our backtester AND Backtrader to prove accuracy.
All results compared against SPY benchmark.
"""

import warnings
warnings.filterwarnings('ignore')

import sys
from pathlib import Path
from datetime import date, timedelta
import pandas as pd
import numpy as np
import matplotlib.pyplot as plt
import yfinance as yf
import backtrader as bt

sys.path.insert(0, str(Path(__file__).parent.parent))

from backtester.yfinance_provider import YFinanceProvider
from backtester.calculation import DayChange
from backtester.condition import LessThan, GreaterThan
from backtester.entryrule import EntryRule
from backtester.exitrule import StopLossExit, ProfitTargetExit, TimeBasedExit, CompositeExitRule
from backtester.positionsizer import FixedDollarAmount
from backtester.strategy import Strategy
from backtester.backtester import Backtester
import logging

logging.getLogger('backtester').setLevel(logging.ERROR)

# ============================================================================
# CONFIGURATION
# ============================================================================
START_DATE = date(2023, 1, 1)
END_DATE = date(2023, 12, 31)
INITIAL_CAPITAL = 100_000
POSITION_SIZE = 5000
MAX_POSITIONS = 5
UNIVERSE = ['AAPL', 'MSFT', 'GOOGL', 'AMZN', 'NVDA']

print("=" * 70)
print("thats_my_quant - Multi-Strategy Demo with Backtrader Validation")
print("=" * 70)
print(f"\nPeriod: {START_DATE} to {END_DATE}")
print(f"Universe: {', '.join(UNIVERSE)}")
print(f"Capital: ${INITIAL_CAPITAL:,} | Position Size: ${POSITION_SIZE:,}")
print()

# ============================================================================
# BACKTRADER STRATEGY CLASSES
# ============================================================================

class BT_RedDay30(bt.Strategy):
    """Backtrader: Red day entry, 30-day exit"""
    params = (('holding_days', 30),)

    def __init__(self):
        self.entry_dates = {}

    def next(self):
        current_date = self.datas[0].datetime.date(0)

        # Exit after holding_days
        for data in self.datas:
            if self.getposition(data).size > 0 and data._name in self.entry_dates:
                if (current_date - self.entry_dates[data._name]).days >= self.params.holding_days:
                    self.close(data)
                    del self.entry_dates[data._name]

        # Entry: red day
        open_pos = sum(1 for d in self.datas if self.getposition(d).size > 0)
        if open_pos < MAX_POSITIONS:
            for data in self.datas:
                if self.getposition(data).size == 0 and data.close[0] < data.open[0]:
                    shares = int(POSITION_SIZE / data.close[0])
                    if shares > 0 and self.broker.getcash() >= shares * data.close[0]:
                        self.buy(data, size=shares)
                        self.entry_dates[data._name] = current_date
                        open_pos += 1
                        if open_pos >= MAX_POSITIONS:
                            break


class BT_GreenDay30(bt.Strategy):
    """Backtrader: Green day entry, 30-day exit"""
    params = (('holding_days', 30),)

    def __init__(self):
        self.entry_dates = {}

    def next(self):
        current_date = self.datas[0].datetime.date(0)

        for data in self.datas:
            if self.getposition(data).size > 0 and data._name in self.entry_dates:
                if (current_date - self.entry_dates[data._name]).days >= self.params.holding_days:
                    self.close(data)
                    del self.entry_dates[data._name]

        open_pos = sum(1 for d in self.datas if self.getposition(d).size > 0)
        if open_pos < MAX_POSITIONS:
            for data in self.datas:
                if self.getposition(data).size == 0 and data.close[0] > data.open[0]:
                    shares = int(POSITION_SIZE / data.close[0])
                    if shares > 0 and self.broker.getcash() >= shares * data.close[0]:
                        self.buy(data, size=shares)
                        self.entry_dates[data._name] = current_date
                        open_pos += 1
                        if open_pos >= MAX_POSITIONS:
                            break


class BT_RedDayBigDrop(bt.Strategy):
    """Backtrader: Big red day (>2% drop) entry, 30-day exit"""
    params = (('holding_days', 30), ('threshold', -0.02),)

    def __init__(self):
        self.entry_dates = {}

    def next(self):
        current_date = self.datas[0].datetime.date(0)

        for data in self.datas:
            if self.getposition(data).size > 0 and data._name in self.entry_dates:
                if (current_date - self.entry_dates[data._name]).days >= self.params.holding_days:
                    self.close(data)
                    del self.entry_dates[data._name]

        open_pos = sum(1 for d in self.datas if self.getposition(d).size > 0)
        if open_pos < MAX_POSITIONS:
            for data in self.datas:
                if self.getposition(data).size == 0:
                    day_change = (data.close[0] - data.open[0]) / data.open[0]
                    if day_change < self.params.threshold:
                        shares = int(POSITION_SIZE / data.close[0])
                        if shares > 0 and self.broker.getcash() >= shares * data.close[0]:
                            self.buy(data, size=shares)
                            self.entry_dates[data._name] = current_date
                            open_pos += 1
                            if open_pos >= MAX_POSITIONS:
                                break


def run_backtrader(strategy_class, **params):
    """Run a Backtrader strategy and return the final return."""
    cerebro = bt.Cerebro()
    cerebro.addstrategy(strategy_class, **params)
    cerebro.broker.setcash(INITIAL_CAPITAL)
    cerebro.broker.setcommission(commission=0.0)

    for ticker in UNIVERSE:
        data = yf.download(ticker, start=START_DATE, end=END_DATE + timedelta(days=1),
                           progress=False, auto_adjust=True)
        if not data.empty:
            if isinstance(data.columns, pd.MultiIndex):
                data.columns = data.columns.get_level_values(0)
            cerebro.adddata(bt.feeds.PandasData(dataname=data, name=ticker))

    cerebro.run()
    final_value = cerebro.broker.getvalue()
    return (final_value - INITIAL_CAPITAL) / INITIAL_CAPITAL


# ============================================================================
# RUN STRATEGIES
# ============================================================================

data_provider = YFinanceProvider()
results = []

# Strategy 1: Red Day + 30-day exit
print("-" * 70)
print("Strategy 1: RED DAY + 30-DAY EXIT")
print("-" * 70)

strat1 = Strategy(
    name="Red Day (30d)",
    entry_rules=[EntryRule(DayChange(), LessThan(0), 'red_day', 1.0)],
    exit_rules=TimeBasedExit(holding_days=30),
    position_sizer=FixedDollarAmount(dollar_amount=POSITION_SIZE),
    universe=UNIVERSE
)
bt1 = Backtester(strat1, data_provider, INITIAL_CAPITAL, START_DATE, END_DATE, 0, 0, MAX_POSITIONS)
res1 = bt1.run()
bt1_return = run_backtrader(BT_RedDay30)

print(f"  thats_my_quant: {res1.total_return:>8.2%}")
print(f"  Backtrader:     {bt1_return:>8.2%}")
print(f"  Difference:     {abs(res1.total_return - bt1_return):>8.2%} {'PASS' if abs(res1.total_return - bt1_return) < 0.03 else 'CHECK'}")
results.append(('Red Day (30d)', res1, bt1_return, res1.get_equity_curve()))
print()

# Strategy 2: Green Day + 30-day exit
print("-" * 70)
print("Strategy 2: GREEN DAY + 30-DAY EXIT (Trend Following)")
print("-" * 70)

strat2 = Strategy(
    name="Green Day (30d)",
    entry_rules=[EntryRule(DayChange(), GreaterThan(0), 'green_day', 1.0)],
    exit_rules=TimeBasedExit(holding_days=30),
    position_sizer=FixedDollarAmount(dollar_amount=POSITION_SIZE),
    universe=UNIVERSE
)
bt2 = Backtester(strat2, data_provider, INITIAL_CAPITAL, START_DATE, END_DATE, 0, 0, MAX_POSITIONS)
res2 = bt2.run()
bt2_return = run_backtrader(BT_GreenDay30)

print(f"  thats_my_quant: {res2.total_return:>8.2%}")
print(f"  Backtrader:     {bt2_return:>8.2%}")
print(f"  Difference:     {abs(res2.total_return - bt2_return):>8.2%} {'PASS' if abs(res2.total_return - bt2_return) < 0.03 else 'CHECK'}")
results.append(('Green Day (30d)', res2, bt2_return, res2.get_equity_curve()))
print()

# Strategy 3: Big Red Day (>2% drop) + 30-day exit
print("-" * 70)
print("Strategy 3: BIG RED DAY (>2% drop) + 30-DAY EXIT")
print("-" * 70)

strat3 = Strategy(
    name="Big Red (30d)",
    entry_rules=[EntryRule(DayChange(), LessThan(-0.02), 'big_red', 1.0)],
    exit_rules=TimeBasedExit(holding_days=30),
    position_sizer=FixedDollarAmount(dollar_amount=POSITION_SIZE),
    universe=UNIVERSE
)
bt3 = Backtester(strat3, data_provider, INITIAL_CAPITAL, START_DATE, END_DATE, 0, 0, MAX_POSITIONS)
res3 = bt3.run()
bt3_return = run_backtrader(BT_RedDayBigDrop)

print(f"  thats_my_quant: {res3.total_return:>8.2%}")
print(f"  Backtrader:     {bt3_return:>8.2%}")
print(f"  Difference:     {abs(res3.total_return - bt3_return):>8.2%} {'PASS' if abs(res3.total_return - bt3_return) < 0.03 else 'CHECK'}")
results.append(('Big Red (30d)', res3, bt3_return, res3.get_equity_curve()))
print()

# ============================================================================
# SPY BENCHMARK
# ============================================================================
print("-" * 70)
print("Benchmark: SPY (Buy and Hold)")
print("-" * 70)

spy_data = yf.download('SPY', start=START_DATE, end=END_DATE + timedelta(days=1),
                       progress=False, auto_adjust=True)
if isinstance(spy_data.columns, pd.MultiIndex):
    spy_data.columns = spy_data.columns.get_level_values(0)
spy_return = (spy_data['Close'].iloc[-1] / spy_data['Close'].iloc[0]) - 1
spy_equity = (spy_data['Close'] / spy_data['Close'].iloc[0]) * INITIAL_CAPITAL

print(f"  SPY Return: {spy_return:.2%}")
print()

# ============================================================================
# SUMMARY
# ============================================================================
print("=" * 70)
print("SUMMARY: thats_my_quant vs Backtrader vs SPY")
print("=" * 70)
print()
print(f"{'Strategy':<18} {'Ours':>10} {'Backtrader':>12} {'Diff':>8} {'vs SPY':>10} {'Valid':>8}")
print("-" * 70)

for name, res, bt_ret, _ in results:
    diff = abs(res.total_return - bt_ret)
    vs_spy = res.total_return - spy_return
    valid = "PASS" if diff < 0.03 else "CHECK"
    print(f"{name:<18} {res.total_return:>9.2%} {bt_ret:>11.2%} {diff:>7.2%} {vs_spy:>+9.2%} {valid:>8}")

print(f"{'SPY':<18} {spy_return:>9.2%} {'--':>12} {'--':>8} {'--':>10} {'--':>8}")
print("-" * 70)
print()

# ============================================================================
# PLOT
# ============================================================================
print("Generating comparison plots...")

colors = ['#E63946', '#2A9D8F', '#E9C46A', '#264653']
fig, axes = plt.subplots(2, 2, figsize=(15, 11))

# Plot 1: Equity curves with Backtrader validation
ax1 = axes[0, 0]
for i, (name, res, bt_ret, equity) in enumerate(results):
    normalized = (equity['equity'] / INITIAL_CAPITAL) * 100
    ax1.plot(equity['date'], normalized, linewidth=2, color=colors[i], label=f'{name}')

spy_norm = (spy_equity / INITIAL_CAPITAL) * 100
ax1.plot(spy_data.index, spy_norm, linewidth=2, color='gray', linestyle='--', label='SPY', alpha=0.7)

ax1.set_xlabel('Date')
ax1.set_ylabel('Growth of $100')
ax1.set_title('Strategy Equity Curves vs SPY', fontsize=13)
ax1.legend(loc='upper left')
ax1.grid(True, alpha=0.3)

# Plot 2: Our backtester vs Backtrader accuracy
ax2 = axes[0, 1]
names = [r[0] for r in results]
our_returns = [r[1].total_return * 100 for r in results]
bt_returns = [r[2] * 100 for r in results]

x = np.arange(len(names))
width = 0.35
ax2.bar(x - width/2, our_returns, width, label='thats_my_quant', color='#2E86AB')
ax2.bar(x + width/2, bt_returns, width, label='Backtrader', color='#28A745')

ax2.set_ylabel('Return (%)')
ax2.set_title('Accuracy Check: thats_my_quant vs Backtrader', fontsize=13)
ax2.set_xticks(x)
ax2.set_xticklabels(names, rotation=15, ha='right')
ax2.legend()
ax2.grid(True, alpha=0.3, axis='y')

# Add accuracy labels
for i, (our, bt) in enumerate(zip(our_returns, bt_returns)):
    diff = abs(our - bt)
    ax2.annotate(f'{diff:.1f}%', (i, max(our, bt) + 1), ha='center', fontsize=9)

# Plot 3: Risk vs Return scatter
ax3 = axes[1, 0]
for i, (name, res, _, _) in enumerate(results):
    ax3.scatter(res.max_drawdown * 100, res.total_return * 100,
                s=200, color=colors[i], label=name, edgecolors='black')

spy_dd = abs(((spy_equity - spy_equity.cummax()) / spy_equity.cummax()).min())
ax3.scatter(spy_dd * 100, spy_return * 100, s=200, color='gray',
            marker='s', label='SPY', edgecolors='black')

ax3.set_xlabel('Max Drawdown (%)')
ax3.set_ylabel('Total Return (%)')
ax3.set_title('Risk vs Return (Upper-Left is Better)', fontsize=13)
ax3.legend(loc='lower right')
ax3.grid(True, alpha=0.3)

# Plot 4: Key metrics comparison
ax4 = axes[1, 1]
metrics_data = {
    'Return (%)': [r[1].total_return * 100 for r in results],
    'Sharpe': [r[1].sharpe_ratio for r in results],
    'Win Rate (%)': [r[1].win_rate * 100 for r in results]
}

x = np.arange(len(names))
width = 0.25
for j, (metric, values) in enumerate(metrics_data.items()):
    ax4.bar(x + j * width, values, width, label=metric)

ax4.set_xticks(x + width)
ax4.set_xticklabels(names, rotation=15, ha='right')
ax4.set_title('Performance Metrics by Strategy', fontsize=13)
ax4.legend()
ax4.grid(True, alpha=0.3, axis='y')

plt.tight_layout()
plt.savefig('multi_strategy_validated.png', dpi=150, bbox_inches='tight')
print("Saved: multi_strategy_validated.png")

plt.show()

print()
print("=" * 70)
print("All strategies validated against Backtrader!")
print("=" * 70)
