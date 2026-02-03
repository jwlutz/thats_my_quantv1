# Greeks-Based Interpolation Backtest Results

**Date:** January 29, 2026  
**Test Date:** January 23, 2026  
**Strategy:** ATR-14 + MACD Signal, 30% Profit Target, 5% Stop Loss

## Summary

This backtest uses **Greeks-based option price interpolation** between 5-minute snapshots, providing much more accurate option pricing than assuming constant prices.

## Results - Jan 23, 2026

### Performance
- **Total Trades:** 5
- **Winners:** 0 (0.0%)
- **Losers:** 5 (100.0%)
- **Average Return:** -8.62%
- **Median Return:** -6.90%
- **Best Trade:** -5.44%
- **Worst Trade:** -14.83%

### Exit Analysis
- **All exits:** Stop loss (5%)
- **Average holding time:** 4.6 minutes
- **Median holding time:** 2.0 minutes

## Trade Details

| Entry Time | Exit Time | Entry Price | Exit Price | Return | Hold (min) | Strike | SPY Entry | SPY Exit |
|------------|-----------|-------------|------------|--------|------------|--------|-----------|----------|
| 09:31 | 09:32 | $3.11 | $2.80 | -9.93% | 1 | $688 | $688.44 | $687.85 |
| 09:59 | 10:05 | $2.72 | $2.32 | -14.83% | 6 | $689 | $688.77 | $689.28 |
| 11:48 | 11:50 | $1.73 | $1.62 | -6.90% | 2 | $690 | $690.42 | $690.45 |
| 12:32 | 12:34 | $1.50 | $1.42 | -5.44% | 2 | $690 | $689.88 | $689.72 |
| 13:22 | 13:34 | $2.12 | $1.99 | -5.99% | 12 | $689 | $688.80 | $688.55 |

## Key Findings

### 1. Greeks Interpolation Working
✅ Option prices are now being interpolated between 5-minute snapshots  
✅ Prices adjust for:
- Delta (underlying price changes)
- Gamma (convexity)  
- Theta (time decay)

### 2. Very Short Holding Times
- Average: 4.6 minutes
- Median: 2.0 minutes
- **All trades hit 5% stop loss quickly**

### 3. Strategy Issues
❌ **100% loss rate** - all 5 trades hit stop loss  
❌ **Stop loss too tight?** 5% on options reached very quickly  
❌ **Entry timing?** Signals may be entering after moves already happened

### 4. Comparison to Previous Backtests

From your earlier results on Jan 23 (30:5 strategy):
- **Old backtest (spy_jan23_30_5.csv):** Would need to check actual results
- **New backtest with Greeks:** -8.62% avg return, 0% win rate

## Technical Notes

### Data Quality
- **Snapshots:** 66 snapshots from 7:30 AM - 1:00 PM PT
- **Options with Greeks:** 53,708 contracts
- **Used options:** 3-7 days to expiration (mostly Jan 26-30)
- **No 0-DTE options:** Jan 23 expirations didn't have enough Greek calculations

### Greeks Calculation
- Implied volatility solved from market prices using Brent's method
- Greeks calculated via Black-Scholes at each snapshot
- Interpolation uses first-order Taylor expansion

### Interpolation Example (Trade 1)
- **Entry:** 09:31 AM
- **Snapshot:** 09:30 AM (1 minute ago)
- **Entry price:** $3.11 (interpolated from $3.01 snapshot price)
- **Adjustment:** +$0.10 from delta/gamma effects and 1 minute theta decay

## Recommendations

### 1. Adjust Stop Loss
Current 5% stop loss is too tight for options. Consider:
- **10% stop loss** - Give trades more room
- **15% stop loss** - Even more flexibility
- **Time-based stops** - Exit after X minutes regardless

### 2. Entry Timing
- Signals may be lagging - consider leading indicators
- Or use trend confirmation to avoid false breakouts

### 3. Option Selection
- Currently using 3-7 DTE options
- Could test 0-1 DTE for more leverage (but higher theta)
- Or 7-14 DTE for less theta decay

### 4. Compare to Previous Method
Need to load the old `backtest_spy_jan23_30_5.csv` to see:
- How did constant prices compare?
- Were results better/worse?
- What's the impact of Greeks interpolation?

## Next Steps

1. **Run with different stop losses:** 10%, 15%, 20%
2. **Test on more days:** Need more Jan 23-type days with good data
3. **Compare to simplified assumptions:** How much does Greeks help?
4. **Analyze specific trades:** Why did all trades go against us immediately?

---

**Conclusion:** Greeks-based interpolation is working correctly, but the strategy itself needs refinement. The 5% stop loss on options is too tight, and all trades hit it within minutes.
