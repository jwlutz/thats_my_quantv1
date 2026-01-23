#!/usr/bin/env python3
"""
thats_my_quant Demo - Red Day Momentum Strategy

Buy stocks after a >2% down day, exit at 10% profit or 5% stop loss.

Run: python examples/demo.py
"""

import sys
from pathlib import Path
from datetime import date

# Add parent dir to path for development
sys.path.insert(0, str(Path(__file__).parent.parent))

from backtester.backtester import Backtester
from backtester.strategy import Strategy
from backtester.yfinance_provider import YFinanceProvider
from backtester.calculation import DayChange
from backtester.condition import LessThan
from backtester.entryrule import EntryRule
from backtester.exitrule import ProfitTargetExit, StopLossExit, CompositeExitRule
from backtester.positionsizer import PercentPortfolio


def main():
    print("=" * 60)
    print("thats_my_quant - Backtesting Framework Demo")
    print("=" * 60)
    print()

    # Configuration
    universe = ["AAPL", "MSFT", "GOOGL", "NVDA", "AMZN"]
    start_date = date(2024, 1, 1)
    end_date = date(2024, 12, 31)
    initial_capital = 100_000

    print("Strategy: Red Day Momentum")
    print(f"Universe: {', '.join(universe)}")
    print(f"Period: {start_date} to {end_date}")
    print(f"Initial Capital: ${initial_capital:,}")
    print()
    print("Entry Rule: Buy after >2% down day")
    print("Exit Rules: 10% take profit OR 5% stop loss")
    print("Position Size: 20% of portfolio per trade")
    print()
    print("Loading data...")

    # Build strategy using Calculation + Condition pattern
    entry_rule = EntryRule(
        calculation=DayChange(),           # (close - open) / open
        condition=LessThan(-0.02),         # < -2% (down day)
        signal_type="red_day",
        priority=1.0
    )

    # CompositeExitRule takes list of (rule, exit_portion) tuples
    exit_rule = CompositeExitRule(
        rules=[
            (StopLossExit(stop_pct=0.05), 1.0),       # 5% stop loss, exit 100%
            (ProfitTargetExit(target_pct=0.10), 1.0)  # 10% profit, exit 100%
        ]
    )

    strategy = Strategy(
        name="Red Day Momentum",
        entry_rules=[entry_rule],
        exit_rules=exit_rule,
        position_sizer=PercentPortfolio(percent=0.20),
        universe=universe
    )

    # Run backtest
    provider = YFinanceProvider()
    bt = Backtester(
        strategy=strategy,
        data_provider=provider,
        initial_capital=initial_capital,
        start_date=start_date,
        end_date=end_date,
        commission=1.0,
        slippage=0.001,
        max_positions=5
    )

    print("Running backtest...")
    print()

    results = bt.run()

    # Display results
    results.print_summary()

    print()
    print("=" * 60)
    print("Demo complete. Explore the code in backtester/")
    print("=" * 60)


if __name__ == "__main__":
    main()
