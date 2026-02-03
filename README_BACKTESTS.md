# 15-Minute Options Scalping Backtests

## Overview
Two backtest scripts for testing 15-minute options scalping strategies using real options chain data with Greeks interpolation.

## Files

### 1. `backtest_15min_real_options.py` - Pure Multi-Factor Strategy
Pure Greeks-based multi-factor scoring (Delta, Gamma, Momentum, Spread, Liquidity, IV).

**Best for**: Testing the core multi-factor model without additional filters.

### 2. `backtest_15min_with_indicators.py` - With Traditional Indicators
Adds ATR + MACD signal boost (73.7% accuracy from indicator selector) on top of multi-factor scoring.

**Best for**: Testing if traditional indicators improve entry timing.

## Quick Start

### Run on a specific date:

```python
# Edit the BACKTEST_DATE at the top of either file:
BACKTEST_DATE = "2026-02-02"  # Change to any date with collected options data

# Then run:
python backtest_15min_real_options.py
# or
python backtest_15min_with_indicators.py
```

### Configuration Options

At the top of each file, you can modify:

```python
# Date and time window
BACKTEST_DATE = "2026-02-02"      # Which day to backtest
BACKTEST_START_HOUR = 9           # Start trading at 9:30 AM
BACKTEST_END_HOUR = 12            # Stop trading at 12:00 PM

# Risk management
PROFIT_TARGET_PCT = 30.0          # Exit at +30% profit
STOP_LOSS_PCT = 5.0               # Exit at -5% loss
HOLD_MINUTES = 15                 # Max hold time

# Position sizing
MAX_POSITION_PCT = 5.0            # Max 5% of capital per trade
MIN_POSITION_PCT = 2.0            # Min 2% of capital per trade

# Entry filters
MIN_SIGNAL_THRESHOLD = 0.40       # Min multi-factor score (0.36 for indicator version)
TARGET_DELTA_MIN = 0.60           # Min option delta
TARGET_DELTA_MAX = 0.80           # Max option delta
```

## Requirements

### Data Files Needed:
1. **SPY 1-minute bars**: Downloaded automatically from yfinance
2. **Options snapshots**: Must exist in `/Users/nate/Options_data/intraday/[TIME]/[DATE]/SPY_options_[DATE]_[TIME].csv`

### Example directory structure:
```
/Users/nate/Options_data/intraday/
├── 0700/
│   └── 2026-02-02/
│       └── SPY_options_20260202_0700.csv
├── 0715/
│   └── 2026-02-02/
│       └── SPY_options_20260202_0715.csv
└── ... (more time snapshots)
```

## Output

Both scripts generate CSV files with detailed trade results:

**Pure version**: `1_month_data/backtest_15min_real_options_[DATE].csv`
**Indicator version**: `1_month_data/backtest_15min_with_indicators_[DATE].csv`

### CSV columns:
- Entry/exit times and prices
- Strike, delta, gamma, IV
- Position size (contracts)
- P&L and P&L %
- Exit reason (Profit Target / Stop Loss / Time Limit)
- Signal strength
- Final capital

## Strategy Details

### Multi-Factor Scoring (both versions):
1. **Delta Score (0-1)**: Optimal range 0.60-0.80
2. **Gamma Score (0-1)**: Higher = faster profit acceleration
3. **Momentum Score (0-1)**: 5-bar rate of change
4. **Spread Score (0-1)**: Bid-ask spread as % of mark
5. **Liquidity Score (0-1)**: Estimated volume + open interest
6. **IV Expansion Score (0-1)**: Current IV vs recent range
7. **DTE Filter**: Liquidity-based (not weighted in score)

**Confluence requirement**: 3+ factors must be >0.5 for entry

### Indicator Boost (indicator version only):
- **15% signal boost** when ATR increasing + MACD signal increasing
- Uses top-performing combo from indicator selector (73.7% accuracy)

### Exit Rules:
1. **Profit target**: Exit at exactly +30%
2. **Stop loss**: Exit at exactly -5%
3. **Time limit**: Exit after 15 minutes
4. **Assumption**: Orders execute at exact target/stop levels (realistic for live trading)

### Position Sizing:
- Scales from 2% to 5% of current capital based on signal strength
- Higher signal = larger position
- Capital compounds after each trade

## Performance Comparison (Feb 2, 2026)

| Metric | Pure Scalping | With Indicators |
|--------|--------------|-----------------|
| Trades | 15 | 11 |
| Win Rate | 46.7% | 45.5% |
| Total Return | +5.60% | +3.61% |
| Win/Loss Ratio | 5.82x | 5.07x |
| Avg Win | $1,104 | $1,097 |
| Avg Loss | -$171 | -$186 |

**Takeaway**: Pure version generates more trades with slightly better returns. Indicator version is more selective but doesn't significantly improve win rate.

## Running on Multiple Days

To backtest multiple days, you can use a simple loop:

```python
# Create a new script: run_multiple_backtests.py
import subprocess
import pandas as pd

dates = ["2026-02-02", "2026-02-03", "2026-02-04"]

for date in dates:
    # Modify the BACKTEST_DATE in the file
    with open('backtest_15min_real_options.py', 'r') as f:
        content = f.read()
    
    # Replace the date
    content = content.replace('BACKTEST_DATE = "2026-02-02"', f'BACKTEST_DATE = "{date}"')
    
    with open('backtest_15min_real_options_temp.py', 'w') as f:
        f.write(content)
    
    # Run it
    subprocess.run(['python', 'backtest_15min_real_options_temp.py'])
```

Or simply change `BACKTEST_DATE` manually and run again for each day.

## Future Improvements

- [ ] Add command-line arguments for date/parameters
- [ ] Multi-day runner script
- [ ] Aggregate statistics across multiple days
- [ ] Correlation analysis between signal strength and outcomes
- [ ] Factor weight optimization based on results
- [ ] Integration with live data collection

## Notes

- **Data quality**: Best results when trading during high snapshot coverage (9:30 AM - 12:00 PM)
- **Greeks interpolation**: Linear interpolation between snapshots, extrapolation when past last snapshot
- **Sample size**: Single-day results are not statistically significant. Collect 20-30 days for reliable analysis.
- **No slippage**: Current version assumes perfect fills at target/stop levels. Real trading will have some slippage.
