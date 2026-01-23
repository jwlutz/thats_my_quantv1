#!/usr/bin/env python3
"""
thats_my_quant - 20 Strategy Validation Demo

Runs 20 different strategies on BOTH our backtester AND Backtrader.
Validates accuracy across a wide variety of strategy types.

This demonstrates the framework can handle:
- Different entry conditions (red days, green days, big moves)
- Different exit conditions (time-based, various holding periods)
- Different position sizes
- Different thresholds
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
from backtester.exitrule import TimeBasedExit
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
UNIVERSE = ['AAPL', 'MSFT', 'GOOGL', 'AMZN', 'NVDA']

print("=" * 80)
print("       thats_my_quant - 20 Strategy Validation Demo")
print("=" * 80)
print(f"\nValidating against Backtrader across 20 different strategies")
print(f"Period: {START_DATE} to {END_DATE} | Universe: {', '.join(UNIVERSE)}")
print()

# ============================================================================
# GENERIC BACKTRADER STRATEGY
# ============================================================================

class BT_Generic(bt.Strategy):
    """Generic Backtrader strategy with configurable parameters."""
    params = (
        ('entry_type', 'red'),      # 'red', 'green', 'big_red', 'big_green'
        ('threshold', 0.0),          # For big moves
        ('holding_days', 30),
        ('position_size', 5000),
        ('max_positions', 5),
    )

    def __init__(self):
        self.entry_dates = {}

    def next(self):
        current_date = self.datas[0].datetime.date(0)

        # Exit logic
        for data in self.datas:
            if self.getposition(data).size > 0 and data._name in self.entry_dates:
                if (current_date - self.entry_dates[data._name]).days >= self.params.holding_days:
                    self.close(data)
                    del self.entry_dates[data._name]

        # Entry logic
        open_pos = sum(1 for d in self.datas if self.getposition(d).size > 0)
        if open_pos < self.params.max_positions:
            for data in self.datas:
                if self.getposition(data).size == 0:
                    day_change = (data.close[0] - data.open[0]) / data.open[0] if data.open[0] > 0 else 0

                    should_enter = False
                    if self.params.entry_type == 'red' and day_change < 0:
                        should_enter = True
                    elif self.params.entry_type == 'green' and day_change > 0:
                        should_enter = True
                    elif self.params.entry_type == 'big_red' and day_change < self.params.threshold:
                        should_enter = True
                    elif self.params.entry_type == 'big_green' and day_change > self.params.threshold:
                        should_enter = True

                    if should_enter:
                        shares = int(self.params.position_size / data.close[0])
                        if shares > 0 and self.broker.getcash() >= shares * data.close[0]:
                            self.buy(data, size=shares)
                            self.entry_dates[data._name] = current_date
                            open_pos += 1
                            if open_pos >= self.params.max_positions:
                                break


def run_backtrader(entry_type, threshold, holding_days, position_size, max_positions):
    """Run Backtrader with given parameters."""
    cerebro = bt.Cerebro()
    cerebro.addstrategy(BT_Generic,
                        entry_type=entry_type,
                        threshold=threshold,
                        holding_days=holding_days,
                        position_size=position_size,
                        max_positions=max_positions)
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
    return (cerebro.broker.getvalue() - INITIAL_CAPITAL) / INITIAL_CAPITAL


# ============================================================================
# DEFINE 20 STRATEGIES
# ============================================================================

STRATEGIES = [
    # (Name, entry_type, threshold, holding_days, position_size, max_positions)
    # Red Day variations
    ("Red Day 15d", "red", 0, 15, 5000, 5),
    ("Red Day 30d", "red", 0, 30, 5000, 5),
    ("Red Day 45d", "red", 0, 45, 5000, 5),
    ("Red Day 60d", "red", 0, 60, 5000, 5),

    # Green Day variations
    ("Green Day 15d", "green", 0, 15, 5000, 5),
    ("Green Day 30d", "green", 0, 30, 5000, 5),
    ("Green Day 45d", "green", 0, 45, 5000, 5),
    ("Green Day 60d", "green", 0, 60, 5000, 5),

    # Big Red (>1% drop)
    ("Big Red 1% 20d", "big_red", -0.01, 20, 5000, 5),
    ("Big Red 1% 40d", "big_red", -0.01, 40, 5000, 5),

    # Big Red (>2% drop)
    ("Big Red 2% 20d", "big_red", -0.02, 20, 5000, 5),
    ("Big Red 2% 40d", "big_red", -0.02, 40, 5000, 5),

    # Big Green (>1% gain)
    ("Big Green 1% 20d", "big_green", 0.01, 20, 5000, 5),
    ("Big Green 1% 40d", "big_green", 0.01, 40, 5000, 5),

    # Big Green (>2% gain)
    ("Big Green 2% 20d", "big_green", 0.02, 20, 5000, 5),
    ("Big Green 2% 40d", "big_green", 0.02, 40, 5000, 5),

    # Different position sizes
    ("Red 30d $3k pos", "red", 0, 30, 3000, 7),
    ("Red 30d $10k pos", "red", 0, 30, 10000, 3),

    # Different max positions
    ("Red 30d 3 pos", "red", 0, 30, 5000, 3),
    ("Red 30d 7 pos", "red", 0, 30, 5000, 7),
]

# ============================================================================
# RUN ALL STRATEGIES
# ============================================================================

data_provider = YFinanceProvider()
results = []

print(f"{'#':<3} {'Strategy':<20} {'Ours':>10} {'Backtrader':>12} {'Diff':>8} {'Status':>8}")
print("-" * 65)

for i, (name, entry_type, threshold, holding_days, pos_size, max_pos) in enumerate(STRATEGIES, 1):
    # Build our strategy
    if entry_type == 'red':
        condition = LessThan(0)
    elif entry_type == 'green':
        condition = GreaterThan(0)
    elif entry_type == 'big_red':
        condition = LessThan(threshold)
    else:  # big_green
        condition = GreaterThan(threshold)

    strat = Strategy(
        name=name,
        entry_rules=[EntryRule(DayChange(), condition, entry_type, 1.0)],
        exit_rules=TimeBasedExit(holding_days=holding_days),
        position_sizer=FixedDollarAmount(dollar_amount=pos_size),
        universe=UNIVERSE
    )

    bt_obj = Backtester(strat, data_provider, INITIAL_CAPITAL, START_DATE, END_DATE, 0, 0, max_pos)
    res = bt_obj.run()

    # Run Backtrader
    bt_return = run_backtrader(entry_type, threshold, holding_days, pos_size, max_pos)

    diff = abs(res.total_return - bt_return)
    status = "PASS" if diff < 0.05 else "CHECK"

    print(f"{i:<3} {name:<20} {res.total_return:>9.2%} {bt_return:>11.2%} {diff:>7.2%} {status:>8}")

    results.append({
        'name': name,
        'our_return': res.total_return,
        'bt_return': bt_return,
        'diff': diff,
        'sharpe': res.sharpe_ratio,
        'max_dd': res.max_drawdown,
        'trades': res.total_trades,
        'win_rate': res.win_rate,
        'status': status
    })

# ============================================================================
# SPY BENCHMARK
# ============================================================================
spy_data = yf.download('SPY', start=START_DATE, end=END_DATE + timedelta(days=1),
                       progress=False, auto_adjust=True)
if isinstance(spy_data.columns, pd.MultiIndex):
    spy_data.columns = spy_data.columns.get_level_values(0)
spy_return = (spy_data['Close'].iloc[-1] / spy_data['Close'].iloc[0]) - 1

print("-" * 65)
print(f"{'':3} {'SPY Benchmark':<20} {spy_return:>9.2%}")
print()

# ============================================================================
# SUMMARY STATISTICS
# ============================================================================
passed = sum(1 for r in results if r['status'] == 'PASS')
total = len(results)
avg_diff = np.mean([r['diff'] for r in results])

print("=" * 80)
print("VALIDATION SUMMARY")
print("=" * 80)
print(f"Strategies Tested: {total}")
print(f"Passed (<5% diff):  {passed}/{total} ({100*passed/total:.0f}%)")
print(f"Average Difference: {avg_diff:.2%}")
print()

# Best and worst strategies
best = max(results, key=lambda r: r['our_return'])
worst = min(results, key=lambda r: r['our_return'])
print(f"Best Strategy:  {best['name']} ({best['our_return']:.2%})")
print(f"Worst Strategy: {worst['name']} ({worst['our_return']:.2%})")
print()

# ============================================================================
# GENERATE PLOTS
# ============================================================================
print("Generating validation plots...")

fig, axes = plt.subplots(2, 2, figsize=(16, 12))

# Plot 1: Our returns vs Backtrader returns (scatter)
ax1 = axes[0, 0]
our_rets = [r['our_return'] * 100 for r in results]
bt_rets = [r['bt_return'] * 100 for r in results]
colors = ['#28A745' if r['status'] == 'PASS' else '#DC3545' for r in results]

ax1.scatter(bt_rets, our_rets, c=colors, s=100, alpha=0.7, edgecolors='black')
ax1.plot([min(bt_rets)-2, max(bt_rets)+2], [min(bt_rets)-2, max(bt_rets)+2],
         'k--', alpha=0.5, label='Perfect Agreement')
ax1.set_xlabel('Backtrader Return (%)', fontsize=11)
ax1.set_ylabel('thats_my_quant Return (%)', fontsize=11)
ax1.set_title('Accuracy: thats_my_quant vs Backtrader\n(Points on diagonal = perfect match)', fontsize=12)
ax1.legend()
ax1.grid(True, alpha=0.3)

# Add R² annotation
correlation = np.corrcoef(our_rets, bt_rets)[0, 1]
ax1.text(0.05, 0.95, f'R² = {correlation**2:.3f}', transform=ax1.transAxes,
         fontsize=11, verticalalignment='top',
         bbox=dict(boxstyle='round', facecolor='wheat', alpha=0.5))

# Plot 2: Return distribution
ax2 = axes[0, 1]
ax2.hist([r['our_return'] * 100 for r in results], bins=10, alpha=0.7,
         color='#2E86AB', edgecolor='black', label='Strategy Returns')
ax2.axvline(spy_return * 100, color='red', linestyle='--', linewidth=2, label=f'SPY ({spy_return:.1%})')
ax2.set_xlabel('Return (%)', fontsize=11)
ax2.set_ylabel('Number of Strategies', fontsize=11)
ax2.set_title('Distribution of Strategy Returns vs SPY', fontsize=12)
ax2.legend()
ax2.grid(True, alpha=0.3, axis='y')

# Plot 3: Difference histogram
ax3 = axes[1, 0]
diffs = [r['diff'] * 100 for r in results]
colors = ['#28A745' if d < 5 else '#DC3545' for d in diffs]
ax3.bar(range(len(results)), diffs, color=colors, edgecolor='black', alpha=0.7)
ax3.axhline(5, color='red', linestyle='--', label='5% threshold')
ax3.set_xlabel('Strategy #', fontsize=11)
ax3.set_ylabel('Difference from Backtrader (%)', fontsize=11)
ax3.set_title(f'Validation Accuracy ({passed}/{total} strategies within 5%)', fontsize=12)
ax3.legend()
ax3.grid(True, alpha=0.3, axis='y')

# Plot 4: Risk vs Return
ax4 = axes[1, 1]
returns = [r['our_return'] * 100 for r in results]
drawdowns = [r['max_dd'] * 100 for r in results]
sharpes = [r['sharpe'] for r in results]

scatter = ax4.scatter(drawdowns, returns, c=sharpes, cmap='RdYlGn',
                      s=100, alpha=0.8, edgecolors='black')
ax4.scatter(abs(((spy_data['Close'] - spy_data['Close'].cummax()) / spy_data['Close'].cummax()).min()) * 100,
            spy_return * 100, marker='s', s=150, c='gray', edgecolors='black', label='SPY')
ax4.set_xlabel('Max Drawdown (%)', fontsize=11)
ax4.set_ylabel('Total Return (%)', fontsize=11)
ax4.set_title('Risk vs Return (color = Sharpe ratio)', fontsize=12)
plt.colorbar(scatter, ax=ax4, label='Sharpe Ratio')
ax4.legend()
ax4.grid(True, alpha=0.3)

plt.tight_layout()
plt.savefig('20_strategies_validated.png', dpi=150, bbox_inches='tight')
print("Saved: 20_strategies_validated.png")

plt.show()

print()
print("=" * 80)
print(f"SUCCESS: {passed}/{total} strategies validated against Backtrader!")
print("=" * 80)
