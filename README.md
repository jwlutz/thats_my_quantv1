# thats_my_quant

A modular, transaction-based backtesting framework for quantitative trading strategies.

[![Python 3.11+](https://img.shields.io/badge/python-3.11+-blue.svg)](https://www.python.org/downloads/)
[![Tests](https://img.shields.io/badge/tests-379%20passing-brightgreen.svg)](./tests)
[![Validated](https://img.shields.io/badge/validated-vs%20Backtrader-green.svg)](./examples)

## Why Another Backtester?

Most backtesting frameworks treat positions as single entry/exit pairs. Real trading is messier:

- **DCA (Dollar Cost Averaging)** - Adding to positions over time
- **Partial exits** - Taking profits incrementally
- **Fractional shares** - Modern brokers support 0.001 shares
- **Transaction costs** - Commissions, slippage, market impact

This framework models each transaction individually, tracking true cost basis and P&L through the `RoundTrip` abstraction.

## Validated Against Backtrader

This backtester has been validated against [Backtrader](https://www.backtrader.com/), an industry-standard Python backtesting framework. We compared **20 different strategies** across metrics including returns, Sharpe ratios, win rates, and trade counts.

**Key findings:**
- 18/20 strategies produce returns within 5% of Backtrader
- Differences stem from implementation choices (e.g., ticker iteration order), not bugs
- Both frameworks produce similar magnitude returns and trade counts

![Backtrader Validation](examples/output/backtrader_validation.png)

![20 Strategies Validated](examples/output/20_strategies_validated.png)

```bash
# Run the validation yourself
python examples/demo_backtrader_validation.py
python examples/demo_20_strategies.py
```

## Sample Results

### Equity Curves vs SPY Benchmark

![Comparison Plot](examples/output/comparison_plot.png)

### Multi-Strategy Analysis

12 strategies across Mean Reversion, Trend Following, and Risk-Managed categories:

![Multi-Strategy Demo](examples/output/multi_strategy_demo.png)

## Quick Start

```bash
# Clone and install
git clone https://github.com/yourusername/thats_my_quant.git
cd thats_my_quant
pip install -e .

# Run the demo
python examples/demo.py
```

## Example Usage

```python
from datetime import date
from backtester import (
    Backtester, Strategy, YFinanceProvider,
    DayChange, LessThan, EntryRule,
    StopLossExit, ProfitTargetExit, CompositeExitRule,
    PercentPortfolio
)

# Define entry: buy on >2% down days
entry_rule = EntryRule(
    calculation=DayChange(),
    condition=LessThan(-0.02),
    signal_type="red_day"
)

# Define exits: 5% stop loss OR 10% profit target
exit_rule = CompositeExitRule(rules=[
    (StopLossExit(stop_pct=0.05), 1.0),
    (ProfitTargetExit(target_pct=0.10), 1.0)
])

# Build strategy
strategy = Strategy(
    name="Red Day Momentum",
    entry_rules=[entry_rule],
    exit_rules=exit_rule,
    position_sizer=PercentPortfolio(percent=0.20),
    universe=["AAPL", "MSFT", "GOOGL"]
)

# Run backtest
results = Backtester(
    strategy=strategy,
    data_provider=YFinanceProvider(),
    initial_capital=100_000,
    start_date=date(2024, 1, 1),
    end_date=date(2024, 12, 31)
).run()

results.print_summary()
```

## Architecture

```
┌─────────────────────────────────────────────────────────────────────┐
│                           Backtester                                │
│  ┌──────────────┐  ┌──────────────┐  ┌──────────────┐              │
│  │   Strategy   │  │  Portfolio   │  │   Results    │              │
│  └──────┬───────┘  └──────┬───────┘  └──────────────┘              │
│         │                 │                                         │
│  ┌──────▼───────┐  ┌──────▼───────┐                                │
│  │  EntryRule   │  │  RoundTrip   │   Transaction-based tracking   │
│  │  ExitRule    │  │  Transaction │                                │
│  └──────┬───────┘  └──────────────┘                                │
│         │                                                           │
│  ┌──────▼───────┐  ┌──────────────┐                                │
│  │ Calculation  │  │ DataProvider │   Pluggable data sources       │
│  │  Condition   │  │  (yfinance)  │                                │
│  └──────────────┘  └──────────────┘                                │
└─────────────────────────────────────────────────────────────────────┘
```

### Key Design Patterns

**Calculation + Condition**: Entry rules separate data extraction from decision logic:
```python
# Reusable across strategies
calc = DayChange()           # Extracts (close-open)/open
cond = LessThan(-0.02)       # Checks if value < -2%
rule = EntryRule(calc, cond, signal_type="red_day")
```

**Transaction-Based Tracking**: Every buy/sell is a `Transaction`. A `RoundTrip` groups related transactions for accurate P&L:
```python
# DCA example: 3 buys, 1 sell
roundtrip.add_entry(100 shares @ $50)   # cost basis: $50
roundtrip.add_entry(50 shares @ $45)    # cost basis: $48.33
roundtrip.add_entry(50 shares @ $40)    # cost basis: $46.25
roundtrip.add_exit(200 shares @ $55)    # P&L calculated correctly
```

## Features

| Feature | Description |
|---------|-------------|
| **Transaction Tracking** | Every buy/sell tracked with exact cost basis |
| **DCA Support** | Add to positions, average cost recalculated |
| **Partial Exits** | Sell portions of positions |
| **Fractional Shares** | Supports 0.001 share precision |
| **Composable Rules** | Combine entry/exit conditions |
| **Multiple Position Sizers** | Fixed, percent, Kelly, risk parity |
| **Pluggable Data** | yfinance included, bring your own |

## Components

### Entry Rules

Entry rules use the Calculation + Condition pattern:

```python
# Single condition
rule = EntryRule(
    calculation=EarningsSurprise(),
    condition=GreaterThan(0.05),  # 5%+ beat
    signal_type="earnings_beat"
)

# Multiple conditions (AND logic)
rule = CompositeEntryRule(
    calc_condition_pairs=[
        (EarningsSurprise(), GreaterThan(0.05)),
        (PERatio(), LessThan(20))
    ],
    signal_type="value_earnings_beat"
)
```

### Exit Rules

```python
# Single exit
stop = StopLossExit(stop_pct=0.05)

# Multiple exits (first match wins)
exit_rule = CompositeExitRule(rules=[
    (StopLossExit(stop_pct=0.05), 1.0),      # Full exit on stop
    (ProfitTargetExit(target_pct=0.20), 0.5), # Half exit at 20%
    (TimeBasedExit(holding_days=30), 1.0)     # Full exit after 30 days
])
```

### Position Sizers

```python
# Fixed dollar amount per position
sizer = FixedDollarAmount(dollar_amount=5000)

# Percentage of portfolio
sizer = PercentPortfolio(percent=0.10)

# Risk parity (inverse volatility weighting)
sizer = RiskParity(
    base_dollar_amount=10000,
    target_volatility=0.20,
    lookback_days=60
)
```

## Project Structure

```
thats_my_quant/
├── backtester/
│   ├── __init__.py        # Public API exports
│   ├── backtester.py      # Main engine
│   ├── strategy.py        # Strategy definition
│   ├── portfolio.py       # Position tracking
│   ├── transaction.py     # Individual trades
│   ├── roundtrip.py       # Entry→exit grouping
│   ├── entryrule.py       # Entry conditions
│   ├── exitrule.py        # Exit conditions
│   ├── calculation.py     # Reusable calculations
│   ├── condition.py       # Comparison operators
│   ├── positionsizer.py   # Allocation algorithms
│   ├── transactioncost.py # Commission modeling
│   ├── results.py         # Performance metrics
│   ├── dataprovider.py    # Abstract data interface
│   └── yfinance_provider.py
├── examples/
│   ├── demo.py                      # Basic strategy demo
│   ├── demo_comparison.py           # Framework comparison plot
│   ├── demo_multi_strategy.py       # Multiple strategies
│   ├── demo_validated.py            # 12 strategies across 3 categories
│   ├── demo_20_strategies.py        # 20 strategy validation
│   └── demo_backtrader_validation.py # Metric-based validation
├── tests/                 # 379 tests
└── SPEC.md                # Original specification
```

## Test Coverage

379 tests covering all components:

```bash
pytest -v                    # Run all tests
pytest tests/test_roundtrip.py  # Run specific module
pytest -k "stop_loss"        # Run tests matching pattern
```

## Tech Stack

- **Python 3.11+**
- **pandas** - Data manipulation
- **numpy** - Numerical operations
- **yfinance** - Market data
- **matplotlib** - Visualization
- **pytest** - Testing
