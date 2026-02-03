# Interactive Brokers Data Collection Setup

Complete guide to collecting real-time SPY tick data using IBKR.

## Prerequisites

1. **IBKR Account** (Paper or Live)
2. **Market Data Subscription** ($14.50/month for US Equity & Options)
3. **IB Gateway or TWS** (Trader Workstation)
4. **Python packages**: `ib_insync`

---

## Step 1: Open IBKR Account

### Paper Trading Account (FREE - Recommended for Testing)
1. Go to: https://www.interactivebrokers.com/en/trading/paper-trading.php
2. Click "Open a Paper Trading Account"
3. Fill out the form (takes 5 minutes)
4. You'll get instant access - no funding required!
5. **Note**: Paper trading gives you $1M virtual money to test with

### Live Trading Account (For Real Trading Later)
1. Go to: https://www.interactivebrokers.com
2. Click "Open Account"
3. Complete application (can take 1-2 days for approval)
4. Fund with minimum $0 (though $25K recommended for day trading)

---

## Step 2: Subscribe to Market Data

### For Paper Trading:
1. Log in to Account Management: https://ndcdyn.interactivebrokers.com/sso/Login
2. Go to: Settings → User Settings → Market Data Subscriptions
3. Subscribe to: **"US Equity and Options Add-On Streaming Bundle"** ($14.50/month)
4. **Important**: Even paper trading requires paid market data for real-time quotes!

### What You Get:
- ✅ Real-time streaming tick data for SPY
- ✅ Options data with Greeks
- ✅ Level 1 data (best bid/ask, last trade)
- ✅ Time & Sales (every trade)
- ✅ No rate limits on your own account

---

## Step 3: Install IB Gateway (Recommended) or TWS

### Option A: IB Gateway (Lightweight, Headless - Best for Raspberry Pi)

**On Mac:**
1. Download: https://www.interactivebrokers.com/en/trading/ibgateway-stable.php
2. Install the DMG file
3. Run IB Gateway
4. Login with your IBKR credentials
5. Configure API settings:
   - Go to: Configure → Settings → API → Settings
   - ✅ Enable ActiveX and Socket Clients
   - ✅ Read-Only API: **OFF** (if you want to trade later)
   - Socket port: **4001** (paper) or **4002** (live)
   - Master API client ID: 0
   - ✅ Allow connections from localhost

**On Raspberry Pi:**
```bash
# Download IB Gateway for Linux
cd ~
wget https://download2.interactivebrokers.com/installers/ibgateway/latest-standalone/ibgateway-latest-standalone-linux-x64.sh

# Install
chmod +x ibgateway-latest-standalone-linux-x64.sh
./ibgateway-latest-standalone-linux-x64.sh -q

# Run in headless mode
~/Jts/ibgateway/XXX/ibgateway -inline &
```

### Option B: TWS (Full GUI - Good for Testing on Mac)

1. Download: https://www.interactivebrokers.com/en/trading/tws.php
2. Install and launch
3. Login with credentials
4. Enable API: File → Global Configuration → API → Settings
   - ✅ Enable ActiveX and Socket Clients
   - Socket port: **7497** (live) or **7496** (paper)

---

## Step 4: Install Python Dependencies

```bash
# On your Mac
pip install ib_insync

# On Raspberry Pi
cd ~/quant_collector
source venv/bin/activate
pip install ib_insync
```

---

## Step 5: Test Connection

Create a test script to verify everything works:

```python
from ib_insync import IB

ib = IB()
ib.connect('127.0.0.1', 4001, clientId=1)  # Paper trading port

if ib.isConnected():
    print("✅ Connected to IBKR!")
    print(f"Account: {ib.managedAccounts()}")
else:
    print("❌ Failed to connect")

ib.disconnect()
```

**Run it:**
```bash
python test_ibkr_connection.py
```

**Expected output:**
```
✅ Connected to IBKR!
Account: ['DU1234567']  # Your paper trading account
```

---

## Step 6: Run the SPY Collector

### On Your Mac (Test):
```bash
cd /Users/nate/quant/thats_my_quantv1

# Make sure IB Gateway is running first!
python collect_spy_ibkr.py
```

### On Raspberry Pi (Production):

**Transfer the script:**
```bash
# From your Mac
scp collect_spy_ibkr.py andrewcopeland@100.122.215.39:~/quant_collector/
```

**Set up IB Gateway to run on Pi:**
```bash
# SSH into Pi
ssh andrewcopeland@100.122.215.39

# Create a startup script for IB Gateway
nano ~/quant_collector/start_ibgateway.sh
```

**Add this content:**
```bash
#!/bin/bash
# Start IB Gateway in headless mode

export DISPLAY=:0
cd ~/Jts/ibgateway/XXX  # Replace XXX with version number

./ibgateway \
  -inline \
  -user YOUR_USERNAME \
  -pw YOUR_PASSWORD \
  -mode paper &

echo "IB Gateway started"
```

**Make it executable:**
```bash
chmod +x ~/quant_collector/start_ibgateway.sh
```

**Add to crontab:**
```bash
crontab -e

# Add these lines:
# Start IB Gateway at 6:20 AM PT
20 6 * * 1-5 /home/andrewcopeland/quant_collector/start_ibgateway.sh >> /home/andrewcopeland/quant_collector/ibgateway.log 2>&1

# Start SPY collector at 6:25 AM PT (after Gateway is up)
25 6 * * 1-5 /home/andrewcopeland/quant_collector/venv/bin/python /home/andrewcopeland/quant_collector/collect_spy_ibkr.py >> /home/andrewcopeland/quant_collector/ibkr_collector.log 2>&1
```

---

## Step 7: Monitor Collection

### Check if collector is running:
```bash
ps aux | grep collect_spy_ibkr
```

### Watch live log:
```bash
tail -f ~/quant_collector/ibkr_collector.log
```

### Check collected data:
```bash
ls -lh ~/quant_collector/data/spy_1sec/
```

---

## Port Reference

| Service | Mode | Port |
|---------|------|------|
| TWS | Live Trading | 7497 |
| TWS | Paper Trading | 7496 |
| IB Gateway | Live Trading | 4002 |
| IB Gateway | Paper Trading | 4001 |

**Default in the script: 4001 (IB Gateway Paper Trading)**

---

## Troubleshooting

### "Connection refused"
- Make sure IB Gateway/TWS is running
- Check API is enabled in settings
- Verify correct port number
- Check firewall isn't blocking connection

### "Market data not subscribed"
- Go to Account Management
- Subscribe to US Equity & Options Add-On ($14.50/month)
- Wait 5-10 minutes for activation

### "Socket exception"
- Only one client can connect per client_id
- Change CLIENT_ID in script if you get conflicts
- Restart IB Gateway/TWS

### "No data received"
- Check market is open (9:30 AM - 4:00 PM ET)
- Verify SPY contract qualified correctly
- Check you have market data permissions for NYSE/ARCA

---

## Data Quality Comparison

| Source | Resolution | Data Quality | Cost | Rate Limits |
|--------|-----------|--------------|------|-------------|
| **Finnhub Free** | Cached quotes | 98% duplicates | Free | 60/min |
| **Finnhub WebSocket** | Real ticks | ❌ Not working | Free | Connection fails |
| **IBKR** | Real ticks | ✅ Institutional | $14.50/mo | ✅ None |

---

## Next Steps

1. ✅ Set up IBKR paper account
2. ✅ Subscribe to market data ($14.50/month)
3. ✅ Install IB Gateway
4. ✅ Test connection with script
5. ✅ Run collector for one day
6. ✅ Verify data quality (should have real ticks, no duplicates!)
7. ✅ Deploy to Raspberry Pi
8. ✅ Collect for 20-30 days
9. ✅ Re-run your Greeks backtest with clean data
10. ✅ Move to paper trading your strategy!

---

## Advantages of IBKR for Your Greeks Strategy

1. **Clean tick data** - No 98% duplicate issue
2. **Options data included** - Get real-time Greeks
3. **Paper trading** - Test strategy with real market data
4. **No rate limits** - Collect as much as you want
5. **Path to live trading** - Same API for paper and live
6. **Professional grade** - Used by institutional traders

**Cost: $14.50/month** - Worth it for serious strategy development!
