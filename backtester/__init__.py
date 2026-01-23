"""
thats_my_quant - A modular backtesting framework for quantitative trading.

Example:
    >>> from backtester import Backtester, Strategy, YFinanceProvider
    >>> from backtester import DayChange, LessThan, EntryRule
    >>> from backtester import StopLossExit, ProfitTargetExit, CompositeExitRule
    >>> from backtester import PercentPortfolio
"""

# Core engine
from backtester.backtester import Backtester
from backtester.strategy import Strategy
from backtester.results import Results
from backtester.portfolio import Portfolio

# Data
from backtester.dataprovider import DataProvider
from backtester.yfinance_provider import YFinanceProvider

# Entry rules
from backtester.entryrule import EntryRule, CompositeEntryRule, Signal

# Exit rules
from backtester.exitrule import (
    ExitRule,
    StopLossExit,
    ProfitTargetExit,
    TrailingStopExit,
    TimeBasedExit,
    CompositeExitRule,
)

# Calculations and conditions
from backtester.calculation import (
    Calculation,
    DayChange,
    EarningsSurprise,
    PERatio,
    InstitutionalOwnership,
)
from backtester.condition import (
    Condition,
    GreaterThan,
    LessThan,
    Between,
)

# Position sizing
from backtester.positionsizer import (
    PositionSizer,
    FixedDollarAmount,
    PercentPortfolio,
    PercentAvailableCash,
    EqualWeight,
    FixedShares,
    RiskParity,
)

# Transaction tracking
from backtester.transaction import Transaction
from backtester.roundtrip import RoundTrip
from backtester.transactioncost import TransactionCost

__all__ = [
    # Core
    "Backtester",
    "Strategy",
    "Results",
    "Portfolio",
    # Data
    "DataProvider",
    "YFinanceProvider",
    # Entry rules
    "EntryRule",
    "CompositeEntryRule",
    "Signal",
    # Exit rules
    "ExitRule",
    "StopLossExit",
    "ProfitTargetExit",
    "TrailingStopExit",
    "TimeBasedExit",
    "CompositeExitRule",
    # Calculations
    "Calculation",
    "DayChange",
    "EarningsSurprise",
    "PERatio",
    "InstitutionalOwnership",
    # Conditions
    "Condition",
    "GreaterThan",
    "LessThan",
    "Between",
    # Position sizing
    "PositionSizer",
    "FixedDollarAmount",
    "PercentPortfolio",
    "PercentAvailableCash",
    "EqualWeight",
    "FixedShares",
    "RiskParity",
    # Transactions
    "Transaction",
    "RoundTrip",
    "TransactionCost",
]
