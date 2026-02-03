# Raspberry Pi Quick Reference (Remote Access via Tailscale)

## IMPORTANT: Update These First

After setting up Tailscale, update the PI_HOST in your download script:

```bash
# Edit download_pi_data.sh
# Change line 15 from:
PI_HOST="pi@raspberrypi.local"
# To your Tailscale IP:
PI_HOST="pi@100.x.x.x"  # Use your actual Tailscale IP!
```

## SSH Commands (From Anywhere - Your Mac)

```bash
# Connect to Pi (use your Tailscale IP)
ssh pi@100.x.x.x

# Check if collectors are running
ssh pi@100.x.x.x "ps aux | grep -E 'collect.*_pi.py' | grep -v grep"

# View recent logs
ssh pi@100.x.x.x "tail -20 ~/quant_collector/spy_collector.log"
ssh pi@100.x.x.x "tail -20 ~/quant_collector/options_collector.log"

# Check disk space
ssh pi@100.x.x.x "df -h"
ssh pi@100.x.x.x "du -sh ~/quant_collector/data/*"

# Reboot if needed
ssh pi@100.x.x.x "sudo reboot"
```

## Tailscale Status (On Your Mac)

```bash
# Check if Tailscale is running
tailscale status

# Start Tailscale if not running
sudo tailscale up

# List all your Tailscale devices
tailscale status

# Ping the Pi
ping 100.x.x.x  # Use your actual IP
```

```bash
# Connect to Pi
ssh pi@raspberrypi.local

# Check if collectors are running
ssh pi@raspberrypi.local "ps aux | grep -E 'collect.*_pi.py' | grep -v grep"

# View recent logs
ssh pi@raspberrypi.local "tail -20 ~/quant_collector/spy_collector.log"
ssh pi@raspberrypi.local "tail -20 ~/quant_collector/options_collector.log"

# Check disk space
ssh pi@raspberrypi.local "df -h"
ssh pi@raspberrypi.local "du -sh ~/quant_collector/data/*"
```

## Download Data (From Your Mac)

```bash
# Download all data
./download_pi_data.sh

# Download only SPY data (faster)
./download_pi_data.sh spy

# Download only today's data
./download_pi_data.sh today

# Check logs without downloading
./download_pi_data.sh logs

# See Pi statistics
./download_pi_data.sh stats
```

## On the Raspberry Pi

```bash
# View cron jobs
crontab -l

# Test SPY collector manually
cd ~/quant_collector
source venv/bin/activate
python collect_spy_1sec_pi.py

# Test options collector manually
python collect_options_5min_pi.py

# Check if cron is running
sudo systemctl status cron

# View cron execution logs
grep CRON /var/log/syslog | tail -20

# Check network
ping -c 3 google.com
iwconfig  # WiFi status

# Clean old logs (if they get too large)
> ~/quant_collector/spy_collector.log
> ~/quant_collector/options_collector.log

# List recent data files
ls -lht ~/quant_collector/data/spy_1sec/ | head -10
find ~/quant_collector/data/options/ -name "*.csv" -mtime -1  # Last 24 hours
```

## Troubleshooting

### Collectors not running
```bash
# On Pi - Check cron logs
grep collect /var/log/syslog | tail -20

# Test manually
cd ~/quant_collector
source venv/bin/activate
python collect_spy_1sec_pi.py  # Should run for 30 sec, then Ctrl+C
```

### Can't SSH from Mac
```bash
# First, check Tailscale is running on your Mac
tailscale status

# If not running, start it
sudo tailscale up

# Verify Pi is online
tailscale status | grep raspberrypi

# Try ping
ping 100.x.x.x  # Your Tailscale IP

# If ping fails, Pi might be offline
# Text your brother: "Can you check if Pi is plugged in?"

# If you lost the Tailscale IP:
# Go to: https://login.tailscale.com/admin/machines
```

### Out of disk space
```bash
# Check space
df -h

# Clean old data (keep last 30 days)
find ~/quant_collector/data/spy_1sec/ -type f -mtime +30 -delete
find ~/quant_collector/data/options/ -type f -mtime +30 -delete

# Clean logs
> ~/quant_collector/spy_collector.log
> ~/quant_collector/options_collector.log
```

### WiFi issues
```bash
# Check connection
iwconfig

# Restart network
sudo systemctl restart NetworkManager

# Test internet
ping -c 3 google.com
```

## File Locations

### On Raspberry Pi:
- Scripts: `~/quant_collector/`
- SPY data: `~/quant_collector/data/spy_1sec/`
- Options data: `~/quant_collector/data/options/`
- Logs: `~/quant_collector/*.log`
- Cron jobs: `crontab -l`

### On Your Mac:
- Download script: `/Users/nate/quant/thats_my_quantv1/download_pi_data.sh`
- SPY data: `/Users/nate/SPY_data/1sec/`
- Options data: `/Users/nate/Options_data/intraday/`

## Cron Schedule

```bash
# SPY 1-second collector
# Runs at 6:25 AM PT Monday-Friday
25 6 * * 1-5 ...collect_spy_1sec_pi.py

# Options 5-minute collector  
# Runs every 5 minutes, 7:00 AM - 12:30 PM PT Monday-Friday
*/5 7-12 * * 1-5 ...collect_options_5min_pi.py
30 12 * * 1-5 ...collect_options_5min_pi.py
```

## Daily Workflow

1. **Morning** (optional): Check collectors started
   ```bash
   ./download_pi_data.sh logs
   ```

2. **After market close**: Download data for backtesting
   ```bash
   ./download_pi_data.sh
   ```

3. **Weekly**: Download all data and clean old Pi files
   ```bash
   ./download_pi_data.sh
   ssh pi@raspberrypi.local "find ~/quant_collector/data -mtime +30 -delete"
   ```

## Remote Access Setup (Optional - For Advanced Users)

If you want to SSH from anywhere (not just your brother's WiFi):

1. **Get your brother's router's public IP**: whatismyip.com (from his network)
2. **Set up port forwarding** on his router:
   - External port: 2222
   - Internal IP: Pi's IP (e.g., 192.168.1.X)
   - Internal port: 22
3. **SSH from anywhere**:
   ```bash
   ssh -p 2222 pi@YOUR_BROTHER_PUBLIC_IP
   ```

⚠️ **Security note**: Use strong password or SSH keys for remote access!

## Maintenance Schedule

- **Daily**: Check logs (optional)
- **Weekly**: Download data
- **Monthly**: Clean old files on Pi
- **Quarterly**: Update Pi software: `sudo apt update && sudo apt upgrade`

## Support

If something breaks:
1. Check logs: `./download_pi_data.sh logs`
2. SSH in and test manually
3. Check cron is running: `sudo systemctl status cron`
4. Restart Pi if needed: `ssh pi@raspberrypi.local sudo reboot`
