# Emergency Manual Deployment (When SSH Password Fails)

## Problem
SSH password authentication failing to Raspberry Pi.

## Solution: Manual Copy-Paste Method

### Step 1: Get onto the Pi somehow

Try one of these:
1. SSH with a different method (key-based auth if set up)
2. Ask your brother to plug in a keyboard/monitor temporarily
3. Use Tailscale admin console to troubleshoot

### Step 2: Once on the Pi, create the file manually

```bash
# SSH into Pi (try different approaches)
ssh nate@100.122.215.39
# OR try
ssh pi@100.122.215.39
# OR try with verbose to see what's wrong
ssh -v nate@100.122.215.39

# Once connected:
cd ~/quant_collector
nano collect_spy_websocket_pi.py
```

### Step 3: Copy-paste the script

**On your Mac, open:** `/Users/nate/quant/thats_my_quantv1/collect_spy_websocket_pi.py`

Copy ALL the content (Cmd+A, Cmd+C)

Then in the Pi's nano editor, paste it (Cmd+V or right-click paste)

Save: Ctrl+X, Y, Enter

### Step 4: Install dependency and set up cron

```bash
# On the Pi
cd ~/quant_collector
source venv/bin/activate
pip install websocket-client

# Test it works
python -c "import websocket; print('✅ websocket-client installed')"

# Update crontab
crontab -e
```

Add this line at the bottom:
```
25 6 * * 1-5 /home/nate/quant_collector/venv/bin/python /home/nate/quant_collector/collect_spy_websocket_pi.py >> /home/nate/quant_collector/websocket_cron.log 2>&1
```

Save and verify:
```bash
crontab -l
```

## Alternative: Fix SSH First

### Option A: Reset SSH password on Pi
If you can get physical access or another login method:
```bash
# On the Pi
sudo passwd nate
# Enter new password twice
```

### Option B: Set up SSH keys (recommended for future)
**On your Mac:**
```bash
# Generate SSH key if you don't have one
ssh-keygen -t ed25519 -C "nate@mac"
# Just press Enter for all prompts

# Copy key to Pi (this needs password once)
ssh-copy-id nate@100.122.215.39
# Enter password one last time

# Now try passwordless SSH
ssh nate@100.122.215.39
# Should work without password!
```

### Option C: Use Tailscale's web interface
If Tailscale is set up on the Pi:
1. Go to https://login.tailscale.com/admin/machines
2. Find your Pi device
3. Use "SSH" button (if available) for web-based terminal

## Quick Test Commands

Once you're on the Pi, verify everything:

```bash
# Check existing collectors
ls -l ~/quant_collector/collect*.py

# Check if websocket-client is installed
python3 -c "import websocket" 2>&1 && echo "✅ Installed" || echo "❌ Not installed"

# Check current crontab
crontab -l

# Check if API key is set
echo $FINNHUB_API_KEY

# Test the new WebSocket collector (will run until 1 PM or Ctrl+C)
cd ~/quant_collector
source venv/bin/activate
python collect_spy_websocket_pi.py
```

## Timeline
Market opens in **~6 hours** (6:30 AM PT / 9:30 AM ET)
Cron job will trigger at 6:25 AM PT
So we have time, but let's get this sorted ASAP!

## What We're Deploying
- **File:** `collect_spy_websocket_pi.py`
- **Purpose:** Real-time WebSocket tick data instead of stale cached quotes
- **Improvement:** From 98% duplicate data to actual tick-by-tick trades
- **Result:** Accurate backtest data for your Greeks strategy
