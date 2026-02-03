# SPY 1-Second Data Collector Setup Guide

## Step 1: Get Your Finnhub API Key

1. Go to https://finnhub.io/register
2. Sign up for a free account
3. Go to your dashboard: https://finnhub.io/dashboard
4. Copy your API key

## Step 2: Set Your API Key

Choose one of these methods:

### Method A: Environment Variable (Recommended)
Add to your `~/.zshrc`:
```bash
export FINNHUB_API_KEY='your_api_key_here'
```

Then reload:
```bash
source ~/.zshrc
```

### Method B: Edit the Script
Open `collect_spy_1sec.py` and replace line 21:
```python
FINNHUB_API_KEY = os.environ.get('FINNHUB_API_KEY', 'paste_your_key_here')
```

## Step 3: Test It Manually

```bash
cd /Users/nate/quant/thats_my_quantv1
python collect_spy_1sec.py
```

You should see:
```
================================================================================
SPY 1-Second Data Collector Starting
================================================================================
API Key: ***1234
Data Directory: /Users/nate/SPY_data/1sec
Market Hours: 06:30:00 - 13:00:00 PT
Collection Interval: 1 second(s)
================================================================================
✓ Finnhub client initialized

🟢 Market is open - Starting data collection
   Press Ctrl+C to stop

[10 points] 10:35:42 | SPY: $689.45 (+0.32, +0.05%)
[20 points] 10:35:52 | SPY: $689.47 (+0.34, +0.05%)
...
```

Press Ctrl+C to stop when you've confirmed it's working.

## Step 4: Automated Collection with launchd

Create the plist file:

```bash
nano ~/Library/LaunchAgents/com.spy.1sec.plist
```

Paste this:

```xml
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
    <key>Label</key>
    <string>com.spy.1sec</string>
    
    <key>ProgramArguments</key>
    <array>
        <string>/opt/miniconda3/bin/python</string>
        <string>/Users/nate/quant/thats_my_quantv1/collect_spy_1sec.py</string>
    </array>
    
    <key>EnvironmentVariables</key>
    <dict>
        <key>FINNHUB_API_KEY</key>
        <string>YOUR_API_KEY_HERE</string>
    </dict>
    
    <key>StartCalendarInterval</key>
    <array>
        <dict>
            <key>Weekday</key>
            <integer>1</integer>
            <key>Hour</key>
            <integer>6</integer>
            <key>Minute</key>
            <integer>25</integer>
        </dict>
        <dict>
            <key>Weekday</key>
            <integer>2</integer>
            <key>Hour</key>
            <integer>6</integer>
            <key>Minute</key>
            <integer>25</integer>
        </dict>
        <dict>
            <key>Weekday</key>
            <integer>3</integer>
            <key>Hour</key>
            <integer>6</integer>
            <key>Minute</key>
            <integer>25</integer>
        </dict>
        <dict>
            <key>Weekday</key>
            <integer>4</integer>
            <key>Hour</key>
            <integer>6</integer>
            <key>Minute</key>
            <integer>25</integer>
        </dict>
        <dict>
            <key>Weekday</key>
            <integer>5</integer>
            <key>Hour</key>
            <integer>6</integer>
            <key>Minute</key>
            <integer>25</integer>
        </dict>
    </array>
    
    <key>StandardOutPath</key>
    <string>/Users/nate/spy_1sec.log</string>
    
    <key>StandardErrorPath</key>
    <string>/Users/nate/spy_1sec.err</string>
</dict>
</plist>
```

**Important:** Replace `YOUR_API_KEY_HERE` with your actual Finnhub API key!

Load the job:

```bash
launchctl load ~/Library/LaunchAgents/com.spy.1sec.plist
```

Check if it's loaded:

```bash
launchctl list | grep spy
```

## What Gets Collected

### Data Location
- **Directory:** `/Users/nate/SPY_data/1sec/`
- **Files:** `spy_1sec_YYYY-MM-DD.csv` (one per day)

### Data Format
Each CSV contains:
- `timestamp`: Exact time of collection (1-second intervals)
- `price`: Current SPY price
- `open`: Day's opening price
- `high`: Day's high price
- `low`: Day's low price
- `prev_close`: Previous day's close
- `change`: Dollar change from previous close
- `change_pct`: Percentage change from previous close

### Example Data
```csv
timestamp,price,open,high,low,prev_close,change,change_pct
2026-01-29 09:30:01,689.45,688.50,689.50,688.25,689.12,0.33,0.05
2026-01-29 09:30:02,689.47,688.50,689.50,688.25,689.12,0.35,0.05
2026-01-29 09:30:03,689.42,688.50,689.50,688.25,689.12,0.30,0.04
...
```

## Usage with Your Backtest

Now you can modify your backtest to use 1-second SPY data:

```python
# Load 1-second SPY data
spy_1sec = pd.read_csv('/Users/nate/SPY_data/1sec/spy_1sec_2026-01-23.csv',
                       index_col=0, parse_dates=True)

# Load 5-minute options snapshots with Greeks
options_snapshots = load_options_with_greeks()

# For each trade:
#   - Get Greeks from 5-minute snapshot
#   - Use 1-second SPY data for interpolation
#   - Check stop loss every second instead of every minute
```

## Monitoring

View logs:
```bash
# Collection log
tail -f /Users/nate/spy_1sec_collector.log

# Standard output
tail -f /Users/nate/spy_1sec.log

# Errors
tail -f /Users/nate/spy_1sec.err
```

Check collected data:
```bash
ls -lh /Users/nate/SPY_data/1sec/
```

## Rate Limits

**Finnhub Free Tier:**
- 60 API calls per minute
- 1 call per second = 60 calls per minute ✓
- Should work perfectly!

If you hit rate limits, you can slow down the collection by changing `INTERVAL = 2` (every 2 seconds instead of 1).

## Troubleshooting

### "API key not set" error
- Make sure you've set the environment variable or edited the script
- Check: `echo $FINNHUB_API_KEY`

### "Outside market hours" message
- Script waits until 6:30 AM PT to start collecting
- This is normal before market opens

### No data being collected
- Check if the script is running: `ps aux | grep collect_spy_1sec`
- Check logs: `tail -f /Users/nate/spy_1sec.log`
- Verify API key is valid at https://finnhub.io/dashboard

### "Too many errors" 
- Check your internet connection
- Verify API key hasn't expired
- Check Finnhub status: https://finnhub.io/status

## Next Steps

Once you have a few days of 1-second SPY data:

1. **Validate Greeks interpolation** with second-level checks
2. **Compare to 1-minute checks** - see if more stops are hit
3. **Measure accuracy** - how well Greeks predict prices at sub-minute intervals
4. **Optimize strategy** - use the high-resolution data to fine-tune entry/exit timing

---

**You're all set! 🚀**

The script will automatically:
- Start collecting at 6:25 AM PT (before market open)
- Collect SPY prices every second
- Save data every 100 points
- Stop at 1:00 PM PT (after market close)
- Run Monday-Friday automatically via launchd
