# IB Gateway on Raspberry Pi — Deployment Guide

Complete guide to running IB Gateway + TWS Tick Collector headlessly on your Pi.

## Architecture

```
┌─────────────────────────────────────────────────┐
│                 Raspberry Pi                     │
│                                                  │
│  ┌──────────────┐     ┌───────────────────────┐ │
│  │  IB Gateway   │────▶│  collect_spy_ticks_   │ │
│  │  (headless)   │◀────│  tws_pi.py            │ │
│  │  port 4001    │     │                       │ │
│  └──────┬───────┘     │  Saves to:            │ │
│         │              │  ~/data/spy_ticks/    │ │
│         │              └───────────────────────┘ │
│         │                                        │
│         │ Internet                               │
│         ▼                                        │
│  IBKR Servers (market data)                      │
│                                                  │
│  Also running:                                   │
│  ┌───────────────────────┐                       │
│  │ collect_options_5min   │ (yfinance - unchanged)│
│  │ _pi.py                │                       │
│  └───────────────────────┘                       │
└─────────────────────────────────────────────────┘
```

**What this replaces:**
- ❌ `collect_spy_1sec_pi.py` (Finnhub REST polling — spotty)
- ❌ `collect_spy_websocket_pi.py` (Finnhub WebSocket — unreliable)
- ✅ `collect_spy_ticks_tws_pi.py` (IB Gateway — every single trade)

**What stays the same:**
- ✅ `collect_options_5min_pi.py` — keeps collecting options snapshots via yfinance
  (unless you later add OPRA subscription, then we can collect options ticks too)

---

## Step 1: Install IB Gateway on Pi

SSH into your Pi:
```bash
ssh andrewcopeland@100.122.215.39
```

Download and install the ARM64 build:
```bash
cd ~

# Download IB Gateway (ARM64 Linux — official IBKR build)
wget https://download2.interactivebrokers.com/installers/ibgateway/stable-standalone/ibgateway-stable-standalone-linux-arm.sh

# Make executable and install
chmod +x ibgateway-stable-standalone-linux-arm.sh
./ibgateway-stable-standalone-linux-arm.sh -q

# Verify installation (installs to ~/ibgateway/, not ~/Jts/)
ls ~/ibgateway/
```

### Install Java (required by IB Gateway)
```bash
sudo apt update
sudo apt install -y default-jre
java -version  # Should show 11 or 17
```

### Install Xvfb (virtual display for headless Pi)
IB Gateway requires a display even in "headless" mode. Xvfb fakes one:
```bash
sudo apt install -y xvfb

# Quick test — should start without HeadlessException (Ctrl+C to stop)
xvfb-run ~/ibgateway/ibgateway
```

---

## Step 2: Install IBC (Auto-Login Controller)

IB Gateway requires login every time it starts, and auto-restarts daily.
**IBC** handles this automatically — it logs in for you headlessly.

```bash
cd ~

# Download IBC (latest release)
wget https://github.com/IbcAlpha/IBC/releases/download/3.19.0/IBCLinux-3.19.0.zip
sudo apt install -y unzip
unzip IBCLinux-3.19.0.zip -d ~/ibc

# Make scripts executable
chmod +x ~/ibc/*.sh
```

### Configure IBC
```bash
mkdir -p ~/ibc
nano ~/ibc/config.ini
```

Add this content (replace with your credentials):
```ini
# IBC Configuration
FIX=no
IbLoginId=YOUR_IBKR_USERNAME
IbPassword=YOUR_IBKR_PASSWORD
TradingMode=paper

# Accept incoming API connections
AcceptIncomingConnectionAction=accept

# Auto-restart settings
ExistingSessionDetectedAction=primary

# Don't show any popups
AcceptNonBrokerageAccountWarning=yes
DismissPasswordExpiryWarning=yes
DismissNSEComplianceNotice=yes
```

⚠️ **Security note**: This file contains your password in plaintext.
```bash
chmod 600 ~/ibc/config.ini
```

---

## Step 3: Create Gateway Launch Script

```bash
nano ~/quant_collector/start_ibgateway.sh
```

```bash
#!/bin/bash
# Start IB Gateway via IBC (handles auto-login)

LOG_FILE=~/quant_collector/ibgateway.log

echo "[$(date)] Starting IB Gateway..." >> $LOG_FILE

# Kill any existing instances
pkill -f ibgateway 2>/dev/null
sleep 2

# IB Gateway install path (ARM installer puts it here, not ~/Jts/)
GW_DIR=~/ibgateway
if [ ! -f "$GW_DIR/ibgateway" ]; then
    echo "[$(date)] ERROR: IB Gateway not found at $GW_DIR/ibgateway" >> $LOG_FILE
    exit 1
fi

# Start via IBC (xvfb-run provides a virtual display for headless Pi)
xvfb-run ~/ibc/gatewaystart.sh \
    -inline \
    --ibc-path ~/ibc \
    --ibc-ini ~/ibc/config.ini \
    --gateway-path "$GW_DIR" \
    --mode paper \
    --on2fatimeout restart \
    >> $LOG_FILE 2>&1 &

echo "[$(date)] IB Gateway started (PID: $!)" >> $LOG_FILE
echo "[$(date)] Waiting 30s for startup..." >> $LOG_FILE
sleep 30
echo "[$(date)] Ready for connections on port 4001" >> $LOG_FILE
```

```bash
chmod +x ~/quant_collector/start_ibgateway.sh
```

---

## Step 4: Install Python Dependencies

```bash
cd ~/quant_collector
source venv/bin/activate
pip install ibapi
```

If `pip install ibapi` doesn't work (it can be finicky), install from source:
```bash
cd ~
wget https://interactivebrokers.github.io/downloads/twsapi_macunix.1030.01.zip
unzip twsapi_macunix.1030.01.zip
cd twsapi/IBJts/source/pythonclient
python setup.py install
```

---

## Step 5: Set Up Cron Jobs

```bash
crontab -e
```

Replace the old Finnhub lines with:
```cron
# ============================================
# IB Gateway + TWS Tick Collector
# ============================================

# Start IB Gateway at 6:10 AM PT (before market open)
10 6 * * 1-5 /home/andrewcopeland/quant_collector/start_ibgateway.sh

# Start TWS tick collector at 6:20 AM PT (after Gateway is ready)
20 6 * * 1-5 /home/andrewcopeland/quant_collector/venv/bin/python /home/andrewcopeland/quant_collector/collect_spy_ticks_tws_pi.py >> /home/andrewcopeland/quant_collector/tws_tick_cron.log 2>&1

# Kill IB Gateway at 1:15 PM PT (after market close)  
15 13 * * 1-5 pkill -f ibgateway

# ============================================
# Options collector (unchanged — uses yfinance)
# ============================================
# Collect options snapshots every 15 min during market hours
*/15 6-13 * * 1-5 /home/andrewcopeland/quant_collector/venv/bin/python /home/andrewcopeland/quant_collector/collect_options_5min_pi.py >> /home/andrewcopeland/quant_collector/options_cron.log 2>&1
```

---

## Step 6: Test It

### Test IB Gateway manually:
```bash
~/quant_collector/start_ibgateway.sh
# Wait 30 seconds, then check:
ps aux | grep ibgateway
```

### Test the tick collector (during market hours):
```bash
cd ~/quant_collector
source venv/bin/activate
python collect_spy_ticks_tws_pi.py
```

### Check data output:
```bash
ls -lh ~/quant_collector/data/spy_ticks/
head -5 ~/quant_collector/data/spy_ticks/SPY_trades_$(date +%Y-%m-%d).csv
```

---

## Step 7: Deploy from Your Mac

Or just run the deploy script from your laptop:
```bash
cd /Users/nate/quant/thats_my_quantv1
chmod +x deploy_tws_collector.sh
./deploy_tws_collector.sh
```

---

## Monitoring

### From your Mac (via Tailscale):
```bash
# Check if Gateway is running
ssh andrewcopeland@100.122.215.39 "ps aux | grep -E 'ibgateway|collect_spy_ticks' | grep -v grep"

# Watch tick collector log
ssh andrewcopeland@100.122.215.39 "tail -30 ~/quant_collector/spy_ticks_tws.log"

# Check today's data
ssh andrewcopeland@100.122.215.39 "ls -lh ~/quant_collector/data/spy_ticks/"
ssh andrewcopeland@100.122.215.39 "wc -l ~/quant_collector/data/spy_ticks/SPY_trades_$(date +%Y-%m-%d).csv"

# Check Gateway log
ssh andrewcopeland@100.122.215.39 "tail -20 ~/quant_collector/ibgateway.log"
```

### Download data to Mac:
```bash
# Pull today's tick data
scp andrewcopeland@100.122.215.39:~/quant_collector/data/spy_ticks/SPY_trades_$(date +%Y-%m-%d).csv \
    /Users/nate/SPY_data/ticks/
```

---

## Data Output

### Trade files: `~/quant_collector/data/spy_ticks/SPY_trades_YYYY-MM-DD.csv`
```
timestamp,price,size,exchange,conditions
2026-02-06 09:30:00.123,601.25,100,ARCA,
2026-02-06 09:30:00.124,601.26,200,IEX,
2026-02-06 09:30:00.125,601.25,50,CBOE,
...
```

### Expected volume:
- SPY gets ~50,000-150,000 trades per day
- File size: ~5-15 MB per day
- Pi storage: ~300-500 MB per month
- Plenty of room on a 32GB SD card

---

## Troubleshooting

### "Connection refused" on port 4001
- IB Gateway isn't running: `~/quant_collector/start_ibgateway.sh`
- Check: `ps aux | grep ibgateway`
- Check Gateway log: `tail ~/quant_collector/ibgateway.log`

### "Market data farm connection" errors
- These are informational — the collector handles them
- If persistent: check your IBKR account has market data enabled

### Gateway keeps disconnecting
- IBKR forces daily restarts (around 11:45 PM ET)
- IBC handles auto-reconnect
- The tick collector has built-in reconnection logic (5 attempts)

### 2FA Issues
- Paper trading accounts don't require 2FA
- For live accounts: set up IBC's `--on2fatimeout restart` option
- Or use IBKR's "SLS" (Secure Login System) to exempt the Pi's IP

### Collector stops mid-day
- Check logs: `tail -50 ~/quant_collector/spy_ticks_tws.log`
- The collector auto-reconnects up to 5 times
- If Gateway crashed, it'll need manual restart (cron starts it next morning)
- Consider a watchdog script for extra reliability

---

## What You're Replacing

| Old (Finnhub) | New (IBKR) |
|---|---|
| `collect_spy_1sec_pi.py` | `collect_spy_ticks_tws_pi.py` |
| `collect_spy_websocket_pi.py` | (same script) |
| REST polling 1/sec | True tick-by-tick stream |
| Spotty, rate-limited | Every trade print |
| ~23,400 data points/day (1/sec × 6.5hrs) | ~50,000-150,000 trades/day |
| Finnhub API key required | IBKR account (free) |
| No bid/ask | Optional bid/ask quotes |

---

## Files Overview

On Pi (`~/quant_collector/`):
```
collect_spy_ticks_tws_pi.py    # NEW — TWS tick collector
collect_options_5min_pi.py     # UNCHANGED — options snapshots
start_ibgateway.sh             # NEW — IB Gateway launcher
ibc/config.ini                 # NEW — IBC auto-login config

collect_spy_1sec_pi.py         # OLD — can delete after testing
collect_spy_websocket_pi.py    # OLD — can delete after testing
```
