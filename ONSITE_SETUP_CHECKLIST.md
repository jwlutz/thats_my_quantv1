# On-Site Setup Checklist (At Brother's House)

## Before You Go (Pack These)
- [ ] SD card with Raspberry Pi OS (WiFi & SSH enabled!)
- [ ] Raspberry Pi
- [ ] Power supply
- [ ] Your Mac
- [ ] Brother's WiFi password written down

---

## On-Site Setup (~1 hour)

### Physical Setup (5 min)
- [ ] Insert SD card
- [ ] Connect power
- [ ] Wait 3 minutes
- [ ] Note: Green light should be blinking

### Initial Connection (5 min)
```bash
ping raspberrypi.local  # Find it on network
ssh pi@raspberrypi.local  # Connect (use password you set)
```

### Install Tailscale - THIS IS CRITICAL! (10 min)
```bash
# On the Pi
curl -fsSL https://tailscale.com/install.sh | sh
sudo tailscale up

# Copy the URL shown (https://login.tailscale.com/a/...)
# Open on your phone/Mac, create free account, authorize

# Get your Tailscale IP
tailscale ip -4
# WRITE THIS DOWN: _______________  (e.g., 100.101.102.103)
```

### Install Tailscale on Your Mac (5 min)
- [ ] Download: https://tailscale.com/download/mac
- [ ] Install and sign in (same account)
- [ ] Verify in menu bar

### Test Remote Access BEFORE Leaving! (5 min)
```bash
# Disconnect from brother's WiFi (use phone hotspot)
ssh pi@100.x.x.x  # Use your actual Tailscale IP

# If this works, you can leave! If not, debug now!
```

### System Setup (15 min)
```bash
# On the Pi
sudo apt update && sudo apt upgrade -y

# Install Python
sudo apt install python3 python3-pip python3-venv git -y

# Create directories
mkdir -p ~/quant_collector/backtester
mkdir -p ~/quant_collector/data/{spy_1sec,options}

# Create virtual environment
cd ~/quant_collector
python3 -m venv venv
source venv/bin/activate
pip install pandas numpy yfinance finnhub-python scipy requests
```

### Copy Scripts (5 min)
```bash
# On your Mac (new terminal)
cd /Users/nate/quant/thats_my_quantv1

scp collect_spy_1sec_pi.py pi@raspberrypi.local:~/quant_collector/
scp collect_options_5min_pi.py pi@raspberrypi.local:~/quant_collector/
scp backtester/black_scholes.py pi@raspberrypi.local:~/quant_collector/backtester/
scp backtester/options_data_collector.py pi@raspberrypi.local:~/quant_collector/backtester/
touch /tmp/empty_init.py
scp /tmp/empty_init.py pi@raspberrypi.local:~/quant_collector/backtester/__init__.py
```

### Set API Key (2 min)
```bash
# On the Pi
echo 'export FINNHUB_API_KEY="YOUR_KEY_HERE"' >> ~/.bashrc
source ~/.bashrc
echo $FINNHUB_API_KEY  # Verify it's set
```

### Test Collectors (5 min)
```bash
# On the Pi
cd ~/quant_collector
source venv/bin/activate

# Make scripts executable
chmod +x collect_spy_1sec_pi.py
chmod +x collect_options_5min_pi.py

# Test SPY collector (let it run 30 seconds, then Ctrl+C)
python collect_spy_1sec_pi.py

# Test options collector
python collect_options_5min_pi.py

# Verify files created
ls -lh data/spy_1sec/
ls -lh data/options/
```

### Set Up Cron Jobs (5 min)
```bash
# On the Pi
crontab -e
# Choose nano (usually option 1)

# Paste these lines:
25 6 * * 1-5 /home/pi/quant_collector/venv/bin/python /home/pi/quant_collector/collect_spy_1sec_pi.py >> /home/pi/quant_collector/spy_collector.log 2>&1
*/5 7-12 * * 1-5 /home/pi/quant_collector/venv/bin/python /home/pi/quant_collector/collect_options_5min_pi.py >> /home/pi/quant_collector/options_collector.log 2>&1
30 12 * * 1-5 /home/pi/quant_collector/venv/bin/python /home/pi/quant_collector/collect_options_5min_pi.py >> /home/pi/quant_collector/options_collector.log 2>&1

# Save: Ctrl+X, Y, Enter

# Verify
crontab -l
```

### Final Verification (5 min)
- [ ] Tailscale IP written down: `_______________`
- [ ] Can SSH via Tailscale from your Mac
- [ ] Test collectors ran successfully
- [ ] Cron jobs configured
- [ ] API key is set

---

## After Leaving (On Your Mac)

### Update Download Script
```bash
# Edit download_pi_data.sh line 15
# Change PI_HOST to your Tailscale IP:
PI_HOST="pi@100.x.x.x"
```

### Test Remote Download
```bash
./download_pi_data.sh logs  # Check status
./download_pi_data.sh today  # Download today's data
```

---

## Give Brother This Note

**Print and leave with Pi:**

> **What this Raspberry Pi does:** Collects stock market data for my trading system
> 
> **What you need to do:** Nothing! Just leave it plugged in
> 
> **If power goes out:** It will restart automatically when power returns
> 
> **If I text you:** I might ask you to:
> - Check if it's plugged in
> - Unplug and replug it (takes 3 minutes to restart)
> 
> **Thank you!** This really helps me out. I can monitor it remotely from school.

---

## You're Done! 🎉

Next trading day, check from your dorm:
```bash
ssh pi@100.x.x.x "tail ~/quant_collector/spy_collector.log"
./download_pi_data.sh
```

If it's collecting data, you're all set for the next 20-30 days!
