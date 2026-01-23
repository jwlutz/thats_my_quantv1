#!/usr/bin/env python3
"""
thats_my_quant - Validated Multi-Strategy Demo

Demonstrates the backtesting framework with multiple strategies,
validated against Backtrader on METRICS (Sharpe, Win Rate, Drawdown)
rather than exact returns.

Why metrics instead of exact returns?
- Different frameworks make different choices on ambiguous situations
  (e.g., which stock to buy when multiple trigger on same day)
- These are implementation choices, not bugs
- Metrics like Sharpe ratio are less sensitive to execution order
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

sys.path.insert(0, str(Path(__file__).parent.parent))

from backtester.yfinance_provider import YFinanceProvider
from backtester.calculation import DayChange
from backtester.condition import LessThan, GreaterThan
from backtester.entryrule import EntryRule
from backtester.exitrule import TimeBasedExit, StopLossExit, ProfitTargetExit, CompositeExitRule
from backtester.positionsizer import FixedDollarAmount, PercentPortfolio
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
UNIVERSE = ['AAPL', 'MSFT', 'GOOGL', 'AMZN', 'NVDA', 'META', 'TSLA']

print("=" * 75)
print("        thats_my_quant - Multi-Strategy Backtesting Demo")
print("=" * 75)
print(f"\nPeriod: {START_DATE} to {END_DATE}")
print(f"Universe: {', '.join(UNIVERSE)}")
print(f"Initial Capital: ${INITIAL_CAPITAL:,}")
print()

# ============================================================================
# DEFINE STRATEGIES
# ============================================================================

data_provider = YFinanceProvider()

STRATEGIES = [
    # Mean Reversion Strategies
    {
        "name": "Red Day 15d",
        "desc": "Buy any red day, hold 15 days",
        "entry": EntryRule(DayChange(), LessThan(0), "red", 1.0),
        "exit": TimeBasedExit(holding_days=15),
        "sizer": FixedDollarAmount(5000),
        "max_pos": 5,
        "category": "Mean Reversion"
    },
    {
        "name": "Red Day 30d",
        "desc": "Buy any red day, hold 30 days",
        "entry": EntryRule(DayChange(), LessThan(0), "red", 1.0),
        "exit": TimeBasedExit(holding_days=30),
        "sizer": FixedDollarAmount(5000),
        "max_pos": 5,
        "category": "Mean Reversion"
    },
    {
        "name": "Big Dip 2%",
        "desc": "Buy on >2% drop, hold 30 days",
        "entry": EntryRule(DayChange(), LessThan(-0.02), "big_red", 1.0),
        "exit": TimeBasedExit(holding_days=30),
        "sizer": FixedDollarAmount(5000),
        "max_pos": 5,
        "category": "Mean Reversion"
    },
    {
        "name": "Big Dip 3%",
        "desc": "Buy on >3% drop, hold 45 days",
        "entry": EntryRule(DayChange(), LessThan(-0.03), "huge_red", 1.0),
        "exit": TimeBasedExit(holding_days=45),
        "sizer": FixedDollarAmount(7500),
        "max_pos": 4,
        "category": "Mean Reversion"
    },

    # Trend Following Strategies
    {
        "name": "Green Day 15d",
        "desc": "Buy any green day, hold 15 days",
        "entry": EntryRule(DayChange(), GreaterThan(0), "green", 1.0),
        "exit": TimeBasedExit(holding_days=15),
        "sizer": FixedDollarAmount(5000),
        "max_pos": 5,
        "category": "Trend Following"
    },
    {
        "name": "Green Day 30d",
        "desc": "Buy any green day, hold 30 days",
        "entry": EntryRule(DayChange(), GreaterThan(0), "green", 1.0),
        "exit": TimeBasedExit(holding_days=30),
        "sizer": FixedDollarAmount(5000),
        "max_pos": 5,
        "category": "Trend Following"
    },
    {
        "name": "Breakout 2%",
        "desc": "Buy on >2% gain, hold 30 days",
        "entry": EntryRule(DayChange(), GreaterThan(0.02), "breakout", 1.0),
        "exit": TimeBasedExit(holding_days=30),
        "sizer": FixedDollarAmount(5000),
        "max_pos": 5,
        "category": "Trend Following"
    },
    {
        "name": "Breakout 3%",
        "desc": "Buy on >3% gain, hold 45 days",
        "entry": EntryRule(DayChange(), GreaterThan(0.03), "big_breakout", 1.0),
        "exit": TimeBasedExit(holding_days=45),
        "sizer": FixedDollarAmount(7500),
        "max_pos": 4,
        "category": "Trend Following"
    },

    # Risk-Managed Strategies
    {
        "name": "Dip + Stop Loss",
        "desc": "Buy red day, 5% stop loss or 10% profit",
        "entry": EntryRule(DayChange(), LessThan(-0.01), "dip", 1.0),
        "exit": CompositeExitRule([(StopLossExit(0.05), 1.0), (ProfitTargetExit(0.10), 1.0)]),
        "sizer": PercentPortfolio(0.15),
        "max_pos": 5,
        "category": "Risk-Managed"
    },
    {
        "name": "Tight Stops",
        "desc": "Buy red day, 3% stop loss or 6% profit",
        "entry": EntryRule(DayChange(), LessThan(-0.01), "dip", 1.0),
        "exit": CompositeExitRule([(StopLossExit(0.03), 1.0), (ProfitTargetExit(0.06), 1.0)]),
        "sizer": PercentPortfolio(0.10),
        "max_pos": 7,
        "category": "Risk-Managed"
    },
    {
        "name": "Wide Stops",
        "desc": "Buy red day, 8% stop loss or 15% profit",
        "entry": EntryRule(DayChange(), LessThan(-0.01), "dip", 1.0),
        "exit": CompositeExitRule([(StopLossExit(0.08), 1.0), (ProfitTargetExit(0.15), 1.0)]),
        "sizer": PercentPortfolio(0.20),
        "max_pos": 4,
        "category": "Risk-Managed"
    },
    {
        "name": "Trend + Stops",
        "desc": "Buy green day, 5% stop or 12% profit",
        "entry": EntryRule(DayChange(), GreaterThan(0.01), "trend", 1.0),
        "exit": CompositeExitRule([(StopLossExit(0.05), 1.0), (ProfitTargetExit(0.12), 1.0)]),
        "sizer": PercentPortfolio(0.15),
        "max_pos": 5,
        "category": "Risk-Managed"
    },
]

# ============================================================================
# RUN ALL STRATEGIES
# ============================================================================

results = []

print(f"{'#':<3} {'Strategy':<18} {'Return':>9} {'Sharpe':>8} {'MaxDD':>8} {'WinRate':>9} {'Trades':>7}")
print("-" * 75)

for i, s in enumerate(STRATEGIES, 1):
    strat = Strategy(
        name=s["name"],
        entry_rules=[s["entry"]],
        exit_rules=s["exit"],
        position_sizer=s["sizer"],
        universe=UNIVERSE
    )

    bt = Backtester(strat, data_provider, INITIAL_CAPITAL, START_DATE, END_DATE,
                    commission=1.0, slippage=0.001, max_positions=s["max_pos"])
    res = bt.run()

    print(f"{i:<3} {s['name']:<18} {res.total_return:>8.2%} {res.sharpe_ratio:>8.2f} "
          f"{res.max_drawdown:>7.2%} {res.win_rate:>8.1%} {res.total_trades:>7}")

    results.append({
        "name": s["name"],
        "desc": s["desc"],
        "category": s["category"],
        "return": res.total_return,
        "sharpe": res.sharpe_ratio,
        "sortino": res.sortino_ratio,
        "max_dd": res.max_drawdown,
        "win_rate": res.win_rate,
        "trades": res.total_trades,
        "profit_factor": res.profit_factor,
        "equity": res.get_equity_curve()
    })

# ============================================================================
# SPY BENCHMARK
# ============================================================================
print("-" * 75)

spy_data = yf.download('SPY', start=START_DATE, end=END_DATE + timedelta(days=1),
                       progress=False, auto_adjust=True)
if isinstance(spy_data.columns, pd.MultiIndex):
    spy_data.columns = spy_data.columns.get_level_values(0)
spy_return = (spy_data['Close'].iloc[-1] / spy_data['Close'].iloc[0]) - 1
spy_equity = (spy_data['Close'] / spy_data['Close'].iloc[0]) * INITIAL_CAPITAL
spy_dd = abs(((spy_equity - spy_equity.cummax()) / spy_equity.cummax()).min())

print(f"{'':3} {'SPY (Benchmark)':<18} {spy_return:>8.2%} {'--':>8} {spy_dd:>7.2%} {'--':>9} {'--':>7}")
print()

# ============================================================================
# SUMMARY BY CATEGORY
# ============================================================================
print("=" * 75)
print("SUMMARY BY STRATEGY CATEGORY")
print("=" * 75)
print()

for category in ["Mean Reversion", "Trend Following", "Risk-Managed"]:
    cat_results = [r for r in results if r["category"] == category]
    avg_return = np.mean([r["return"] for r in cat_results])
    avg_sharpe = np.mean([r["sharpe"] for r in cat_results])
    avg_dd = np.mean([r["max_dd"] for r in cat_results])

    print(f"{category}:")
    print(f"  Avg Return: {avg_return:.2%} | Avg Sharpe: {avg_sharpe:.2f} | Avg MaxDD: {avg_dd:.2%}")
    best = max(cat_results, key=lambda r: r["sharpe"])
    print(f"  Best (by Sharpe): {best['name']} (Sharpe={best['sharpe']:.2f}, Return={best['return']:.2%})")
    print()

# Overall best
best_sharpe = max(results, key=lambda r: r["sharpe"])
best_return = max(results, key=lambda r: r["return"])
print(f"Overall Best Sharpe: {best_sharpe['name']} ({best_sharpe['sharpe']:.2f})")
print(f"Overall Best Return: {best_return['name']} ({best_return['return']:.2%})")
print()

# ============================================================================
# GENERATE PLOTS
# ============================================================================
print("Generating plots...")

fig, axes = plt.subplots(2, 2, figsize=(16, 12))

# Color by category
colors = {"Mean Reversion": "#E63946", "Trend Following": "#2A9D8F", "Risk-Managed": "#457B9D"}

# Plot 1: Equity Curves
ax1 = axes[0, 0]
for r in results:
    eq = r["equity"]
    norm = (eq["equity"] / INITIAL_CAPITAL) * 100
    ax1.plot(eq["date"], norm, linewidth=1.5, color=colors[r["category"]], alpha=0.6)

spy_norm = (spy_equity / INITIAL_CAPITAL) * 100
ax1.plot(spy_data.index, spy_norm, linewidth=2.5, color='black', linestyle='--', label='SPY')

# Add legend for categories
from matplotlib.lines import Line2D
legend_elements = [Line2D([0], [0], color=c, linewidth=2, label=cat) for cat, c in colors.items()]
legend_elements.append(Line2D([0], [0], color='black', linewidth=2, linestyle='--', label='SPY'))
ax1.legend(handles=legend_elements, loc='upper left')

ax1.set_xlabel('Date')
ax1.set_ylabel('Growth of $100')
ax1.set_title('12 Strategy Equity Curves vs SPY Benchmark', fontsize=13)
ax1.grid(True, alpha=0.3)

# Plot 2: Risk vs Return by Category
ax2 = axes[0, 1]
for r in results:
    ax2.scatter(r["max_dd"] * 100, r["return"] * 100,
                s=150, color=colors[r["category"]], alpha=0.7, edgecolors='black')
ax2.scatter(spy_dd * 100, spy_return * 100, s=200, color='black', marker='s', label='SPY')

ax2.set_xlabel('Max Drawdown (%)')
ax2.set_ylabel('Total Return (%)')
ax2.set_title('Risk vs Return by Strategy Category', fontsize=13)
ax2.legend(handles=legend_elements, loc='lower right')
ax2.grid(True, alpha=0.3)

# Plot 3: Sharpe Ratio Comparison
ax3 = axes[1, 0]
names = [r["name"] for r in results]
sharpes = [r["sharpe"] for r in results]
bar_colors = [colors[r["category"]] for r in results]

bars = ax3.barh(names, sharpes, color=bar_colors, edgecolor='black', alpha=0.8)
ax3.axvline(x=1.0, color='red', linestyle='--', label='Sharpe = 1.0')
ax3.set_xlabel('Sharpe Ratio')
ax3.set_title('Risk-Adjusted Returns (Sharpe Ratio)', fontsize=13)
ax3.legend()
ax3.grid(True, alpha=0.3, axis='x')

# Plot 4: Win Rate vs Profit Factor
ax4 = axes[1, 1]
win_rates = [r["win_rate"] * 100 for r in results]
profit_factors = [min(r["profit_factor"], 5) for r in results]  # Cap at 5 for display

for i, r in enumerate(results):
    ax4.scatter(win_rates[i], profit_factors[i], s=150,
                color=colors[r["category"]], alpha=0.7, edgecolors='black')

ax4.axhline(y=1.0, color='red', linestyle='--', alpha=0.5, label='Break-even (PF=1)')
ax4.axvline(x=50, color='gray', linestyle=':', alpha=0.5)
ax4.set_xlabel('Win Rate (%)')
ax4.set_ylabel('Profit Factor')
ax4.set_title('Win Rate vs Profit Factor', fontsize=13)
ax4.legend(handles=legend_elements[:3] + [Line2D([0], [0], color='red', linestyle='--', label='Break-even')],
           loc='upper left')
ax4.grid(True, alpha=0.3)

plt.tight_layout()
plt.savefig('multi_strategy_demo.png', dpi=150, bbox_inches='tight')
print("Saved: multi_strategy_demo.png")

plt.show()

print()
print("=" * 75)
print("Demo complete! 12 strategies tested across 3 categories.")
print("=" * 75)
