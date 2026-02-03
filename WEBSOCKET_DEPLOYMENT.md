# SPY WebSocket Collector - Deployment Guide

## 🎉 SUCCESS! WebSocket Implementation Complete

You now have a WebSocket-based collector that will give you **real tick-by-tick data** instead of stale cached quotes!

## What You Got

### Files Created:
1. **`collect_spy_websocket_pi.py`** - Production version for Raspberry Pi
2. **`test_websocket_collector.py`** - Local test version (2-minute test run)

### Key Improvements:
- ✅ **Real-time tick data** (not cached 30-150 second old quotes)
- ✅ **Sub-second resolution** (SPY trades multiple times per second)
- ✅ **Aggregated to 1-second OHLCV bars** with trade count
- ✅ **No rate limit issues** (WebSocket doesn't count messages after connection)
- ✅ **Much better data quality** for backtesting

## Deployment to Raspberry Pi

### Step 1: Install Dependencies on Pi
```bash
ssh pi@100.122.215.39  # Or your Tailscale IP

# Activate virtual environment
source ~/quant_collector/venv/bin/activate

# Install websocket-client
pip install websocket-client
```

### Step 2: Copy Script to Pi
```bash
# From your Mac:
scp /Users/nate/quant/thats_my_quantv1/collect_spy_websocket_pi.py pi@100.122.215.39:~/quant_collector/
```

### Step 3: Test on Pi (Manual Run)
```bash
# On the Pi:
cd ~/quant_collector
source venv/bin/activate

# Test run (will run during market hours only)
python collect_spy_websocket_pi.py
```

### Step 4: Update Crontab
Replace or add to your existing cron job:

```bash
# Edit crontab
crontab -e

# Add this line (runs at 6:25 AM PT, 5 mins before market open):
25 6 * * 1-5 /home/pi/quant_collector/venv/bin/python /home/pi/quant_collector/collect_spy_websocket_pi.py >> /home/pi/quant_collector/websocket_cron.log 2>&1
```

## Data Format

### Old Format (Quote Endpoint):
```csv
timestamp,price,change,percent_change,high,low,open,previous_close
2026-02-02 06:48:27.049164,692.85,0.88,0.1272,693.00,692.50,692.75,692.00
```
**Problem:** Same price repeated for 30-150 seconds (stale cached data)

### New Format (WebSocket):
```csv
timestamp,open,high,low,close,volume,num_trades
2026-02-02 09:30:00,692.85,692.95,692.80,692.90,12500,47
2026-02-02 09:30:01,692.90,693.10,692.85,693.05,8300,32
2026-02-02 09:30:02,693.05,693.15,693.00,693.10,10200,41
```
**Benefits:**
- ✅ Real 1-second OHLCV bars
- ✅ Actual volume data
- ✅ Trade count per second
- ✅ No duplicate/stale data

## Expected Behavior

### During Market Hours (9:30 AM - 4:00 PM ET):
- Receives **real-time tick data** as SPY trades
- SPY typically trades **10-100+ times per second** during active periods
- Aggregates all ticks within each second into OHLCV bars
- Saves continuously to CSV

### Performance:
- **~6.5 hours of market** = ~23,400 seconds = 23,400 bars
- **Expected file size**: ~2-3 MB (much more efficient than 18,000 rows with duplicates)
- **No rate limits** after connection established
- **Memory efficient**: only keeps 1-2 seconds of tick buffer

## Monitoring

### Check if it's running:
```bash
# On Pi:
ps aux | grep websocket
tail -f ~/quant_collector/spy_websocket.log
```

### Check collected data:
```bash
ls -lh ~/quant_collector/data/spy_1sec/
head ~/quant_collector/data/spy_1sec/spy_1sec_2026-02-03.csv
```

### Download to Mac:
```bash
# From Mac:
scp pi@100.122.215.39:~/quant_collector/data/spy_1sec/spy_1sec_2026-02-03.csv ~/SPY_data/1sec/
```

## Comparison: Old vs New

| Aspect | Old (Quote Polling) | **New (WebSocket)** |
|--------|-------------------|-------------------|
| **Data Source** | `/quote` REST API | WebSocket trades |
| **Update Frequency** | Every 1 second (attempted) | Real-time (event-driven) |
| **Actual Updates** | Every 30-150 seconds (cached) | **Sub-second (real ticks)** |
| **Resolution** | 98% duplicate prices | **Every price change** |
| **Rate Limits** | 60 calls/min (limiting factor) | **No limit on messages** |
| **Data Quality** | Stale/cached | **Real-time** |
| **For Backtesting** | Causes false theta decay | **Accurate price movements** |

## Next Steps

1. ✅ **Test locally** - Already done! (test_websocket_collector.py)
2. ⏳ **Deploy to Pi** - Follow steps above
3. ⏳ **Collect tomorrow's data** - Let it run Feb 4, 2026
4. ⏳ **Re-run Greeks backtest** with new data - Compare results!

## Troubleshooting

### No ticks received:
- Check if market is open (9:30 AM - 4:00 PM ET on weekdays)
- Verify API key is set: `echo $FINNHUB_API_KEY`
- Check WebSocket connection in logs

### Connection drops:
- Normal if market closes
- Will auto-reconnect on next cron run
- Check network connection on Pi

### Data looks weird:
- During low-volume periods (pre-market, post-market), may have gaps
- This is **normal** - it's real data, not artificial 1-second polling
- Can fill gaps with forward-fill if needed

## Why This Fixes Your Backtest Issues

Your Greeks backtest was failing because:
1. **98% of your "1-second" data was identical** (cached quotes)
2. **Theta decay was applied every second** even when price didn't change
3. **When price finally updated**, it jumped, causing instant stop losses

With WebSocket data:
- ✅ **Only real price movements** are recorded
- ✅ **No artificial flat periods** followed by jumps
- ✅ **Accurate time tracking** for Greeks interpolation
- ✅ **Better represents actual market behavior**

---

🚀 **You're now collecting institutional-grade tick data for free!**
