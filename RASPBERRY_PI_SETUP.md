# Raspberry Pi Data Collector Setup Guide

Complete guide to running your SPY and options data collectors 24/7 on a Raspberry Pi.

## Prerequisites

- Raspberry Pi (any model with WiFi - Pi 3, 4, or 5 recommended)
- MicroSD card (16GB+ recommended, 8GB minimum)
- Power supply
- Home internet connection
- WiFi password
- G2MFmrmj34u6TcQ
- 


---

## Part 1: Initial Raspberry Pi Setup

### 1.1 Install Raspberry Pi OS

**On your Mac:**

1. Download Raspberry Pi Imager: https://www.raspberrypi.com/software/
2. Insert MicroSD card into your Mac (use adapter if needed)
3. Open Raspberry Pi Imager
4. Choose:
   - **OS:** Raspberry Pi OS Lite (64-bit) - no desktop needed
   - **Storage:** Your MicroSD card
5. Click the **gear icon** (⚙️) for advanced options:
   - ✅ Enable SSH
   - ✅ Set username: `pi` (or your choice)
   - ✅ Set password: (choose a strong password)
   - ✅ Configure WiFi: Enter your brother's WiFi name and password
   - ✅ Set timezone: America/Los_Angeles (or your timezone)
6. Click **Write** and wait (~5 minutes)

### 1.2 First Boot (AT YOUR BROTHER'S LOCATION)

**IMPORTANT: Do this initial setup while physically at your brother's house!**

1. Insert MicroSD card into Raspberry Pi
2. Connect power supply
3. Wait 2-3 minutes for first boot
4. Find the Pi's IP address:
   ```bash
   # Option 1: If you're temporarily on his WiFi with your Mac
   ping raspberrypi.local
   
   # Option 2: Ask your brother to check router's connected devices
   # Look for "raspberrypi" or hostname you set
   
   # Option 3: Use a network scanner app on phone while on his WiFi
   ```
5. **WRITE DOWN THE LOCAL IP** (e.g., 192.168.1.XXX) - you'll need this!

---

## Part 2: Remote Access Setup (CRITICAL FOR 400 MILES AWAY!)

Since you're 400 miles away, you need a way to SSH into the Pi remotely. Here are your options:

### Option A: Tailscale VPN (RECOMMENDED - Easiest & Most Secure)

**Why Tailscale:**
- ✅ 100% free for personal use
- ✅ Works behind any router (no port forwarding needed!)
- ✅ Secure - uses WireGuard VPN
- ✅ No configuration needed on brother's router
- ✅ Access from anywhere
- ✅ Simple setup (~5 minutes)

**Setup Steps (do this during initial setup at brother's house):**

1. **On the Pi** (after first SSH):
   ```bash
   # Install Tailscale
   curl -fsSL https://tailscale.com/install.sh | sh
   
   # Start Tailscale
   sudo tailscale up
   
   # It will show a URL like: https://login.tailscale.com/a/XXXXX
   # Copy this URL
   ```

2. **On your Mac/phone**: Open the URL in browser
   - Sign in with Google/GitHub/etc. (free account)
   - Authorize the device
   
3. **Back on Pi**: Check Tailscale IP
   ```bash
   tailscale ip -4
   # This gives you a permanent IP like: 100.x.x.x
   # WRITE THIS DOWN - this is how you'll access it remotely!
   ```

4. **On your Mac**: Install Tailscale
   - Download from https://tailscale.com/download/mac
   - Sign in with same account
   - You're connected!

5. **Test from your Mac**:
   ```bash
   # Use the Tailscale IP (100.x.x.x)
   ssh pi@100.x.x.x
   ```

**That's it!** Now you can SSH from anywhere, even 400 miles away.

### Option B: Port Forwarding (Requires Router Access)

**Only if you can't use Tailscale and your brother can configure his router:**

1. **Get router admin access** from your brother
2. **Set static IP for Pi** in router (e.g., 192.168.1.100)
3. **Set up port forwarding**:
   - External port: 2222 (or any high number)
   - Internal IP: Pi's IP (192.168.1.100)
   - Internal port: 22
   - Protocol: TCP
4. **Find public IP**: whatismyip.com (from brother's network)
5. **SSH from anywhere**:
   ```bash
   ssh -p 2222 pi@BROTHERS_PUBLIC_IP
   ```

⚠️ **Security concerns**: Use SSH keys (not just password) for port forwarding!

### Option C: ngrok (Backup Option)

Free tier allows intermittent access:
```bash
# On Pi
wget https://bin.equinox.io/c/bNyj1mQVY4c/ngrok-v3-stable-linux-arm.tgz
tar xvzf ngrok-v3-stable-linux-arm.tgz
./ngrok authtoken YOUR_TOKEN  # Get from ngrok.com
./ngrok tcp 22  # Creates temporary public URL
```

---

## Part 3: Connect and Configure

### 3.1 Initial SSH Connection (During Setup at Brother's House)

```bash
# From your Mac (you should be on same WiFi temporarily)
ssh pi@raspberrypi.local
# OR use the local IP you wrote down
ssh pi@192.168.1.XXX

# Enter the password you set earlier
```

### 3.2 OR Remote SSH (After Tailscale Setup)

```bash
# From anywhere (even your campus 400 miles away!)
ssh pi@100.x.x.x  # Use the Tailscale IP
```

```bash
# From your Mac (replace with actual IP if .local doesn't work)
ssh pi@raspberrypi.local
# Enter the password you set earlier
```

### 2.2 Update System

```bash
sudo apt update
sudo apt upgrade -y
# This may take 10-15 minutes
```

### 2.3 Install Python and Dependencies

```bash
# Install Python 3 and pip
sudo apt install python3 python3-pip python3-venv -y

# Install system dependencies
sudo apt install git -y

# Create a directory for your project
mkdir -p ~/quant_collector
cd ~/quant_collector

# Create virtual environment
python3 -m venv venv
source venv/bin/activate

# Install Python packages
pip install pandas numpy yfinance finnhub-python scipy requests
```

---

## Part 3: Transfer Your Scripts

### 3.1 Create Directory Structure on Pi

```bash
# Still on the Pi
cd ~/quant_collector
mkdir -p backtester
mkdir -p data/spy_1sec
mkdir -p data/options
```

### 3.2 Copy Files from Your Mac

**Open a NEW terminal on your Mac** (keep SSH session open):

```bash
# Navigate to your project
cd /Users/nate/quant/thats_my_quantv1

# Copy the SPY collector
scp collect_spy_1sec.py pi@raspberrypi.local:~/quant_collector/

# Copy the options collector
scp backtester/options_data_collector.py pi@raspberrypi.local:~/quant_collector/backtester/

# Copy Black-Scholes module (needed for Greeks)
scp backtester/black_scholes.py pi@raspberrypi.local:~/quant_collector/backtester/

# Copy __init__.py if it exists
scp backtester/__init__.py pi@raspberrypi.local:~/quant_collector/backtester/ 2>/dev/null || true
```

---

## Part 4: Adapt Scripts for Raspberry Pi

### 4.1 Create Pi-Compatible SPY Collector

**Back on the Pi SSH session:**

```bash
cd ~/quant_collector
nano collect_spy_1sec_pi.py
```

**Paste this adapted version** (I'll create this file for you):

Key changes needed:
- Update shebang to use venv Python
- Change data directory to ~/quant_collector/data/spy_1sec
- Update log file path
- Add proper error handling

### 4.2 Create Pi-Compatible Options Collector

```bash
nano collect_options_5min_pi.py
```

### 4.3 Set Your Finnhub API Key

```bash
# Add to your .bashrc so it persists
echo 'export FINNHUB_API_KEY="YOUR_API_KEY_HERE"' >> ~/.bashrc
source ~/.bashrc

# Verify it's set
echo $FINNHUB_API_KEY
```

---

## Part 5: Set Up Automated Collection with Cron

### 5.1 Make Scripts Executable

```bash
chmod +x ~/quant_collector/collect_spy_1sec_pi.py
chmod +x ~/quant_collector/collect_options_5min_pi.py
```

### 5.2 Edit Crontab

```bash
crontab -e
# Choose nano as editor (usually option 1)
```

**Add these lines:**

```bash
# SPY 1-second collector - Start at 6:25 AM PT on weekdays
25 6 * * 1-5 /home/pi/quant_collector/venv/bin/python /home/pi/quant_collector/collect_spy_1sec_pi.py >> /home/pi/quant_collector/spy_collector.log 2>&1

# Options 5-minute collector - Run every 5 minutes from 7:00 AM to 12:30 PM PT on weekdays
*/5 7-12 * * 1-5 /home/pi/quant_collector/venv/bin/python /home/pi/quant_collector/collect_options_5min_pi.py >> /home/pi/quant_collector/options_collector.log 2>&1

# Also catch 12:30 specifically
30 12 * * 1-5 /home/pi/quant_collector/venv/bin/python /home/pi/quant_collector/collect_options_5min_pi.py >> /home/pi/quant_collector/options_collector.log 2>&1
```

Save and exit (Ctrl+X, Y, Enter)

### 5.3 Verify Cron Jobs

```bash
crontab -l  # List your cron jobs
sudo systemctl status cron  # Make sure cron service is running
```

---

## Part 6: Test Your Setup

### 6.1 Manual Test (Do This First!)

```bash
cd ~/quant_collector
source venv/bin/activate

# Test SPY collector (will run for 30 seconds then you can Ctrl+C)
python collect_spy_1sec_pi.py

# Test options collector
python collect_options_5min_pi.py
```

### 6.2 Check Data Files

```bash
# Check SPY data
ls -lh ~/quant_collector/data/spy_1sec/

# Check options data
ls -lh ~/quant_collector/data/options/
```

---

## Part 7: Download Data to Your Mac

### 7.1 Automated Download (Recommended)

You should use your local script to sync the data via `rsync`. This maintains directory structures and only downloads new files.

```bash
# On your Mac
./download_pi_data.sh
```
*(Make sure `PI_HOST` inside `download_pi_data.sh` is updated to your remote Tailscale IP: `andrewcopeland@100.122.215.39`)*

### 7.2 Manual Download (Anytime)

```bash
# On your Mac using rsync over Tailscale
# Download SPY data
rsync -avz --progress andrewcopeland@100.122.215.39:~/IBKR/quant_collector/data/spy_1sec/ /Users/nate/SPY_data/1sec/

# Download options data
rsync -avz --progress andrewcopeland@100.122.215.39:~/IBKR/quant_collector/data/options/ /Users/nate/Options_data/intraday/
```

---

## Part 8: Monitoring & Maintenance

### 8.1 Check Logs Remotely

```bash
# SSH into Pi
ssh pi@raspberrypi.local

# View recent SPY collector logs
tail -50 ~/quant_collector/spy_collector.log

# View recent options collector logs
tail -50 ~/quant_collector/options_collector.log

# Monitor live (Ctrl+C to exit)
tail -f ~/quant_collector/spy_collector.log
```

### 8.2 Check Disk Space

```bash
df -h  # Should have plenty on 16GB+ card
du -sh ~/quant_collector/data/*  # Check data size
```

### 8.3 Restart Collectors (If Needed)

```bash
# Kill any running collectors
pkill -f collect_spy_1sec_pi.py
pkill -f collect_options_5min_pi.py

# They'll restart automatically at the next scheduled time via cron
```

---

## Part 9: Backup Strategy

### 9.1 Download Data Regularly

```bash
# On your Mac, set up a weekly download
# (I'll create an automated script for this)
```

### 9.2 Clean Old Data on Pi (Optional)

```bash
# On Pi - keep only last 30 days
find ~/quant_collector/data/spy_1sec/ -type f -mtime +30 -delete
find ~/quant_collector/data/options/ -type f -mtime +30 -delete
```

---

## Troubleshooting

### Pi Won't Boot
- Check power supply (needs 5V 3A for Pi 4/5)
- Try re-imaging the SD card

### Can't SSH
- Verify Pi is on same network: `ping raspberrypi.local`
- Check router for Pi's IP address
- Make sure SSH was enabled in imaging step

### Collectors Not Running
```bash
# Check cron logs
grep CRON /var/log/syslog | tail -20

# Test manually
cd ~/quant_collector
source venv/bin/activate
python collect_spy_1sec_pi.py
```

### Out of Disk Space
```bash
# Check space
df -h

# Clean old logs
> ~/quant_collector/spy_collector.log
> ~/quant_collector/options_collector.log

# Delete old data
find ~/quant_collector/data -type f -mtime +30 -delete
```

### Network Issues
```bash
# Check WiFi connection
iwconfig

# Reconnect to WiFi
sudo systemctl restart NetworkManager
```

---

## Estimated Costs

- **Electricity:** ~$2-3/year (Raspberry Pi uses 3-5W)
- **Internet:** $0 (using existing home internet)
- **Total running cost:** Essentially free!

---

## Next Steps

After completing this setup:
1. Let it run for a full trading day
2. Download data to your Mac
3. Run backtest to verify data quality
4. If successful, let it collect for 20-30 days
5. Then proceed with paper trading on IBKR

---

## Pro Tips

1. **Static IP:** Ask your brother to set a static IP for the Pi in the router settings (makes SSH easier)
2. **Remote Access:** Set up port forwarding so you can SSH from anywhere (not just home network)
3. **Monitoring:** Install `screen` or `tmux` to keep terminal sessions alive
4. **Alerts:** Set up email notifications if collectors fail (advanced)

