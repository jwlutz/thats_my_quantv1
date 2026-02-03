# Remote Raspberry Pi Setup (400 Miles Away)

## Critical: You MUST Do Initial Setup On-Site

You need to physically be at your brother's location (or have him help) for the initial setup. Once configured, you can manage everything remotely.

---

## Timeline & Logistics

### Phase 1: Preparation (Do This Now - Before Traveling)

**On Your Mac (Before You Go):**

1. **Download Raspberry Pi Imager**: https://www.raspberrypi.com/software/

2. **Get WiFi info from brother**:
   - WiFi network name (SSID)
   - WiFi password
   - Ask: "Can you access the router admin page?" (for backup plan)

3. **Image the SD card**:
   - Follow Part 1 of `RASPBERRY_PI_SETUP.md`
   - ⚠️ **CRITICAL**: Enable SSH and set WiFi info in advanced settings!
   - Set strong password - you'll be accessing remotely

4. **Pack for trip**:
   - ✅ Imaged SD card
   - ✅ Raspberry Pi (if you have it)
   - ✅ Power supply
   - ✅ Your Mac (for setup)

### Phase 2: On-Site Setup (At Brother's House - ~1 hour)

**Physical Setup:**

1. Insert SD card into Pi
2. Connect power
3. Wait 3 minutes for boot

**Connect & Configure:**

```bash
# 1. Find the Pi on network
ping raspberrypi.local

# 2. SSH in
ssh pi@raspberrypi.local

# 3. Update system
sudo apt update && sudo apt upgrade -y

# 4. Install Tailscale (THIS IS CRITICAL!)
curl -fsSL https://tailscale.com/install.sh | sh
sudo tailscale up

# You'll get a URL like: https://login.tailscale.com/a/XXXXX
# Open this on your phone or Mac browser
```

**On Your Phone/Mac Browser:**
- Create free Tailscale account (use Google/GitHub)
- Authorize the Raspberry Pi device

**Back on Pi:**
```bash
# Get your permanent Tailscale IP
tailscale ip -4

# WRITE THIS DOWN! Example: 100.101.102.103
# This is how you'll access Pi from 400 miles away!
```

**Install Tailscale on Your Mac:**
- Download: https://tailscale.com/download/mac
- Install and sign in with same account
- Now you're connected!

**Test Remote Access Before You Leave:**
```bash
# Disconnect from brother's WiFi (use phone hotspot)
# Try SSH with Tailscale IP
ssh pi@100.x.x.x  # Use actual Tailscale IP

# If this works, you're good to go!
```

**Continue Setup (Still On-Site):**
```bash
# Follow Part 3-6 of RASPBERRY_PI_SETUP.md:
# - Install Python & dependencies
# - Copy scripts
# - Set up cron jobs
# - Test collectors

# Set Finnhub API key
echo 'export FINNHUB_API_KEY="your_key_here"' >> ~/.bashrc
source ~/.bashrc

# Test collectors manually before leaving!
cd ~/quant_collector
source venv/bin/activate
python collect_spy_1sec_pi.py  # Test for 30 sec, then Ctrl+C
python collect_options_5min_pi.py  # Should run and save file
```

### Phase 3: Return Home (Remote Management)

**From Your Mac at School (400 miles away):**

```bash
# Update download script with Tailscale IP
# Edit: download_pi_data.sh
# Change: PI_HOST="pi@100.x.x.x"

# Now you can download data from anywhere!
./download_pi_data.sh
```

---

## Daily Remote Management

### Monitor Collectors (From Anywhere)

```bash
# Check if collectors are running
ssh pi@100.x.x.x "ps aux | grep collect"

# View recent logs
ssh pi@100.x.x.x "tail -50 ~/quant_collector/spy_collector.log"
ssh pi@100.x.x.x "tail -50 ~/quant_collector/options_collector.log"

# Check disk space
ssh pi@100.x.x.x "df -h"

# List recent data files
ssh pi@100.x.x.x "ls -lht ~/quant_collector/data/spy_1sec/ | head -5"
```

### Download Data (From Anywhere)

```bash
# Make sure Tailscale is running on your Mac
./download_pi_data.sh          # All data
./download_pi_data.sh today    # Just today
./download_pi_data.sh logs     # Check status
```

### Restart Collectors (If Needed)

```bash
# Kill hung processes
ssh pi@100.x.x.x "pkill -f collect_spy"
ssh pi@100.x.x.x "pkill -f collect_options"

# Cron will restart them at next scheduled time
# OR start manually:
ssh pi@100.x.x.x "cd ~/quant_collector && source venv/bin/activate && python collect_spy_1sec_pi.py" &
```

### Reboot Pi (If Something's Really Wrong)

```bash
ssh pi@100.x.x.x "sudo reboot"

# Wait 2 minutes, then reconnect
ssh pi@100.x.x.x
```

---

## Troubleshooting Remote Access

### Can't Connect via Tailscale

```bash
# On your Mac - Check if Tailscale is running
tailscale status

# If not running, start it from menu bar icon
# Or: sudo tailscale up

# List connected devices
tailscale status | grep raspberrypi

# Ping the Pi
ping 100.x.x.x
```

### Pi Offline - How to Get Brother's Help

**Text/call your brother:**

> "Hey, can you check if the Raspberry Pi is still plugged in and has a solid green light? If not, can you unplug it and plug it back in? Give it 2-3 minutes, then let me know."

Wait 3 minutes, then try:
```bash
ssh pi@100.x.x.x
```

### Lost Tailscale IP

**If you forget the IP:**

1. Login to Tailscale admin console: https://login.tailscale.com/admin/machines
2. Find "raspberrypi" device
3. IP is listed there

**OR ask brother to check:**
```bash
# Brother runs on Pi (if he has monitor/keyboard):
tailscale ip -4
```

### WiFi Issues at Brother's House

**If his internet goes down or router resets:**

1. Pi should auto-reconnect when WiFi comes back
2. Tailscale will reconnect automatically
3. Cron jobs will continue running
4. Data collection resumes automatically

**Brother needs to:**
- Make sure router and internet are working
- Check Pi is still powered on
- That's it! Everything else is automatic.

---

## Brother's "Cheat Sheet" (Print & Give to Him)

**If I text you about the Raspberry Pi:**

### "Can you reboot it?"
1. Unplug power cable
2. Wait 10 seconds
3. Plug back in
4. Wait 3 minutes
5. Text me: "Done"

### "Is it plugged in?"
- Check power cable is connected
- Green light should be on
- If no lights, try different power outlet

### "Can you check the router?"
- Is router powered on?
- Are other devices connected to WiFi?
- Try restarting router (unplug/replug)

**That's all he needs to know!**

---

## Monitoring & Alerts (Optional - Advanced)

### Set Up Email Alerts (If Pi Goes Down)

**Install mailutils on Pi:**
```bash
ssh pi@100.x.x.x
sudo apt install mailutils -y

# Configure with Gmail SMTP (requires app password)
# This is advanced - only if you want automated alerts
```

### Create Watchdog Script

**On Pi:**
```bash
cat > ~/quant_collector/watchdog.sh << 'EOF'
#!/bin/bash
# Check if collectors ran today
TODAY=$(date +%Y-%m-%d)
SPY_FILE=~/quant_collector/data/spy_1sec/spy_1sec_$TODAY.csv

if [ ! -f "$SPY_FILE" ]; then
    echo "WARNING: No SPY data for $TODAY" | mail -s "Pi Collector Alert" your@email.com
fi
EOF

chmod +x ~/quant_collector/watchdog.sh

# Add to cron (runs at 8 AM daily)
crontab -e
# Add: 0 8 * * 1-5 ~/quant_collector/watchdog.sh
```

---

## Backup Plan (If Tailscale Fails)

### Option 1: Ask Brother to Set Up Port Forwarding

**Brother needs router admin access:**

1. Login to router (usually 192.168.1.1)
2. Find "Port Forwarding" or "Virtual Server"
3. Add rule:
   - External port: 2222
   - Internal IP: Pi's local IP (e.g., 192.168.1.100)
   - Internal port: 22
   - Protocol: TCP
4. Save

**You get public IP from brother:**
```bash
# He goes to: whatismyip.com
# Tells you the IP: X.X.X.X

# You connect:
ssh -p 2222 pi@X.X.X.X
```

⚠️ **Security**: Use SSH keys, not passwords, for port forwarding!

### Option 2: TeamViewer (Brother's Computer)

If brother has a computer that's always on:
1. Install TeamViewer on his computer
2. You remote into his computer
3. From there, SSH to Pi locally: `ssh pi@raspberrypi.local`

---

## Cost Analysis

### Raspberry Pi at Brother's House:
- **Hardware**: $35-75 (one-time)
- **Electricity**: ~$2-3/year
- **Internet**: $0 (brother's existing connection)
- **Tailscale**: $0 (free tier)
- **Your time**: ~1 hour setup
- **Brother's involvement**: ~5 minutes (plug it in)

### Alternatives for Comparison:
- **AWS EC2**: $5-10/month = $60-120/year
- **Keeping Mac on 24/7**: $50-100/year electricity + wear on battery
- **Missing data**: Potentially costly bad trades!

---

## Success Checklist

Before leaving your brother's house, verify:

- [ ] Pi boots successfully
- [ ] Connected to WiFi (check with `iwconfig`)
- [ ] SSH works locally: `ssh pi@raspberrypi.local`
- [ ] Tailscale installed and connected
- [ ] Tailscale IP written down: `100.x.x.x`
- [ ] Can SSH via Tailscale (test from phone hotspot!)
- [ ] Python environment set up
- [ ] Scripts copied and tested
- [ ] Cron jobs configured: `crontab -l`
- [ ] Finnhub API key set: `echo $FINNHUB_API_KEY`
- [ ] Test collectors ran successfully
- [ ] Data files created in proper directories
- [ ] Tailscale installed on your Mac
- [ ] Can connect to Pi from your Mac via Tailscale
- [ ] Brother knows it's there and to leave it plugged in

---

## Long-Term Maintenance

### Monthly (5 minutes):
```bash
# Update system
ssh pi@100.x.x.x "sudo apt update && sudo apt upgrade -y"

# Clean old data (keep last 60 days)
ssh pi@100.x.x.x "find ~/quant_collector/data -type f -mtime +60 -delete"

# Check disk space
ssh pi@100.x.x.x "df -h"
```

### After Power Outage:
- Pi will auto-boot when power returns
- WiFi reconnects automatically  
- Tailscale reconnects automatically
- Cron jobs resume
- No action needed! (Just check logs next day)

### Brother Moving?
- Schedule visit to pick up Pi
- OR have him mail it to you (backup data first!)
- OR set up at new location via video call

---

## The Bottom Line

**Initial setup**: 1 hour on-site at brother's house  
**Ongoing maintenance**: 5-10 minutes per week remotely  
**Reliability**: Runs 24/7 for months without intervention  
**Brother's involvement**: Plug it in, forget about it  
**Your access**: Full control from 400 miles away via Tailscale  

This is the perfect solution for your situation! 🎯
