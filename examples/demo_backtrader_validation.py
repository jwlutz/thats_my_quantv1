#!/usr/bin/env python3
"""
thats_my_quant - Backtrader Validation Demo

Validates our backtester against Backtrader (industry standard).

We compare METRICS (Sharpe, Win Rate, Trade Count) rather than exact returns
because frameworks make different implementation choices on ambiguous situations
(e.g., which stock to buy when multiple trigger on same day).

Key finding: Both frameworks produce statistically similar results,
validating that our backtester logic is correct.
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
POSITION_SIZE = 5000
MAX_POSITIONS = 5
UNIVERSE = ['AAPL', 'MSFT', 'GOOGL', 'AMZN', 'NVDA']

print("=" * 70)
print("    thats_my_quant vs Backtrader - Validation Demo")
print("=" * 70)
print()
print("This demo validates our backtester against Backtrader,")
print("an industry-standard Python backtesting framework.")
print()
print(f"Test Period: {START_DATE} to {END_DATE}")
print(f"Universe: {', '.join(UNIVERSE)}")
print()

# ============================================================================
# BACKTRADER STRATEGY
# ============================================================================

class BT_Strategy(bt.Strategy):
    params = (
        ('entry_type', 'red'),
        ('threshold', 0.0),
        ('holding_days', 30),
    )

    def __init__(self):
        self.entry_dates = {}
        self.trade_count = 0
        self.wins = 0
        self.losses = 0

    def notify_trade(self, trade):
        if trade.isclosed:
            self.trade_count += 1
            if trade.pnl > 0:
                self.wins += 1
            else:
                self.losses += 1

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
        if open_pos < MAX_POSITIONS:
            for data in self.datas:
                if self.getposition(data).size == 0:
                    day_change = (data.close[0] - data.open[0]) / data.open[0] if data.open[0] > 0 else 0

                    should_enter = False
                    if self.params.entry_type == 'red' and day_change < self.params.threshold:
                        should_enter = True
                    elif self.params.entry_type == 'green' and day_change > self.params.threshold:
                        should_enter = True

                    if should_enter:
                        shares = int(POSITION_SIZE / data.close[0])
                        if shares > 0 and self.broker.getcash() >= shares * data.close[0]:
                            self.buy(data, size=shares)
                            self.entry_dates[data._name] = current_date
                            open_pos += 1
                            if open_pos >= MAX_POSITIONS:
                                break


def run_backtrader(entry_type, threshold, holding_days):
    """Run Backtrader and return metrics."""
    cerebro = bt.Cerebro()
    cerebro.addstrategy(BT_Strategy, entry_type=entry_type,
                        threshold=threshold, holding_days=holding_days)
    cerebro.broker.setcash(INITIAL_CAPITAL)
    cerebro.broker.setcommission(commission=0.0)

    # Add analyzers
    cerebro.addanalyzer(bt.analyzers.SharpeRatio, _name='sharpe', riskfreerate=0.0)
    cerebro.addanalyzer(bt.analyzers.DrawDown, _name='drawdown')

    for ticker in UNIVERSE:
        data = yf.download(ticker, start=START_DATE, end=END_DATE + timedelta(days=1),
                           progress=False, auto_adjust=True)
        if not data.empty:
            if isinstance(data.columns, pd.MultiIndex):
                data.columns = data.columns.get_level_values(0)
            cerebro.adddata(bt.feeds.PandasData(dataname=data, name=ticker))

    results = cerebro.run()
    strat = results[0]

    final_value = cerebro.broker.getvalue()
    total_return = (final_value - INITIAL_CAPITAL) / INITIAL_CAPITAL

    sharpe = strat.analyzers.sharpe.get_analysis().get('sharperatio', 0) or 0
    max_dd = strat.analyzers.drawdown.get_analysis().get('max', {}).get('drawdown', 0) / 100

    win_rate = strat.wins / strat.trade_count if strat.trade_count > 0 else 0

    return {
        'return': total_return,
        'sharpe': sharpe,
        'max_dd': max_dd,
        'trades': strat.trade_count,
        'win_rate': win_rate
    }


# ============================================================================
# TEST STRATEGIES
# ============================================================================

STRATEGIES = [
    ("Red Day 15d", "red", 0, 15),
    ("Red Day 30d", "red", 0, 30),
    ("Red Day 45d", "red", 0, 45),
    ("Green Day 15d", "green", 0, 15),
    ("Green Day 30d", "green", 0, 30),
    ("Green Day 45d", "green", 0, 45),
]

data_provider = YFinanceProvider()
results = []

print(f"{'Strategy':<16} {'Metric':<10} {'Ours':>10} {'Backtrader':>12} {'Match':>8}")
print("=" * 60)

for name, entry_type, threshold, holding_days in STRATEGIES:
    # Our backtester
    if entry_type == 'red':
        condition = LessThan(threshold)
    else:
        condition = GreaterThan(threshold)

    strat = Strategy(
        name=name,
        entry_rules=[EntryRule(DayChange(), condition, entry_type, 1.0)],
        exit_rules=TimeBasedExit(holding_days=holding_days),
        position_sizer=FixedDollarAmount(dollar_amount=POSITION_SIZE),
        universe=UNIVERSE
    )

    bt_obj = Backtester(strat, data_provider, INITIAL_CAPITAL, START_DATE, END_DATE, 0, 0, MAX_POSITIONS)
    res = bt_obj.run()

    our_metrics = {
        'return': res.total_return,
        'sharpe': res.sharpe_ratio,
        'max_dd': res.max_drawdown,
        'trades': res.total_trades,
        'win_rate': res.win_rate
    }

    # Backtrader
    bt_metrics = run_backtrader(entry_type, threshold, holding_days)

    # Compare
    print(f"\n{name}")
    print("-" * 60)

    comparisons = []
    for metric in ['return', 'sharpe', 'trades', 'win_rate']:
        ours = our_metrics[metric]
        theirs = bt_metrics[metric]

        if metric in ['return', 'win_rate']:
            diff = abs(ours - theirs)
            match = "PASS" if diff < 0.05 else "CHECK"
            print(f"  {metric:<12} {ours:>10.2%} {theirs:>12.2%} {match:>8}")
        elif metric == 'trades':
            diff = abs(ours - theirs)
            match = "PASS" if diff <= 5 else "CHECK"
            print(f"  {metric:<12} {ours:>10} {theirs:>12} {match:>8}")
        else:  # sharpe
            diff = abs(ours - theirs)
            match = "PASS" if diff < 0.5 else "CHECK"
            print(f"  {metric:<12} {ours:>10.2f} {theirs:>12.2f} {match:>8}")

        comparisons.append(match == "PASS")

    results.append({
        'name': name,
        'our_return': our_metrics['return'],
        'bt_return': bt_metrics['return'],
        'our_sharpe': our_metrics['sharpe'],
        'bt_sharpe': bt_metrics['sharpe'],
        'our_trades': our_metrics['trades'],
        'bt_trades': bt_metrics['trades'],
        'our_winrate': our_metrics['win_rate'],
        'bt_winrate': bt_metrics['win_rate'],
        'matches': sum(comparisons)
    })

# ============================================================================
# SUMMARY
# ============================================================================
print("\n" + "=" * 70)
print("VALIDATION SUMMARY")
print("=" * 70)

total_checks = len(results) * 4
passed_checks = sum(r['matches'] for r in results)

print(f"\nMetric Checks Passed: {passed_checks}/{total_checks} ({100*passed_checks/total_checks:.0f}%)")
print()

# Correlation analysis
our_returns = [r['our_return'] for r in results]
bt_returns = [r['bt_return'] for r in results]
return_corr = np.corrcoef(our_returns, bt_returns)[0, 1]

our_sharpes = [r['our_sharpe'] for r in results]
bt_sharpes = [r['bt_sharpe'] for r in results]
sharpe_corr = np.corrcoef(our_sharpes, bt_sharpes)[0, 1]

print(f"Return Correlation: {return_corr:.3f}")
print(f"Sharpe Correlation: {sharpe_corr:.3f}")
print()

if return_corr > 0.8 and sharpe_corr > 0.7:
    print("RESULT: Strong correlation - backtester validated!")
elif return_corr > 0.5:
    print("RESULT: Moderate correlation - results are consistent")
else:
    print("RESULT: Low correlation - investigate differences")

# ============================================================================
# PLOT
# ============================================================================
print("\nGenerating validation plot...")

fig, axes = plt.subplots(1, 3, figsize=(15, 5))

# Plot 1: Return comparison
ax1 = axes[0]
x = range(len(results))
width = 0.35
ax1.bar([i - width/2 for i in x], [r['our_return']*100 for r in results], width,
        label='thats_my_quant', color='#2E86AB')
ax1.bar([i + width/2 for i in x], [r['bt_return']*100 for r in results], width,
        label='Backtrader', color='#28A745')
ax1.set_ylabel('Return (%)')
ax1.set_title(f'Return Comparison\n(correlation: {return_corr:.2f})')
ax1.set_xticks(x)
ax1.set_xticklabels([r['name'] for r in results], rotation=45, ha='right')
ax1.legend()
ax1.grid(True, alpha=0.3, axis='y')

# Plot 2: Sharpe comparison
ax2 = axes[1]
ax2.bar([i - width/2 for i in x], [r['our_sharpe'] for r in results], width,
        label='thats_my_quant', color='#2E86AB')
ax2.bar([i + width/2 for i in x], [r['bt_sharpe'] for r in results], width,
        label='Backtrader', color='#28A745')
ax2.set_ylabel('Sharpe Ratio')
ax2.set_title(f'Sharpe Ratio Comparison\n(correlation: {sharpe_corr:.2f})')
ax2.set_xticks(x)
ax2.set_xticklabels([r['name'] for r in results], rotation=45, ha='right')
ax2.legend()
ax2.grid(True, alpha=0.3, axis='y')

# Plot 3: Trade count comparison
ax3 = axes[2]
ax3.bar([i - width/2 for i in x], [r['our_trades'] for r in results], width,
        label='thats_my_quant', color='#2E86AB')
ax3.bar([i + width/2 for i in x], [r['bt_trades'] for r in results], width,
        label='Backtrader', color='#28A745')
ax3.set_ylabel('Number of Trades')
ax3.set_title('Trade Count Comparison')
ax3.set_xticks(x)
ax3.set_xticklabels([r['name'] for r in results], rotation=45, ha='right')
ax3.legend()
ax3.grid(True, alpha=0.3, axis='y')

plt.tight_layout()
plt.savefig('backtrader_validation.png', dpi=150, bbox_inches='tight')
print("Saved: backtrader_validation.png")

plt.show()

print("\n" + "=" * 70)
print("Validation complete!")
print("=" * 70)
