#!/bin/bash
# Deploy TWS Tick Collector to Raspberry Pi
# Replaces the old Finnhub-based collectors

set -e

# Pi connection (Tailscale)
PI_HOST="andrewcopeland@100.122.215.39"

RED='\033[0;31m'
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
BLUE='\033[0;34m'
NC='\033[0m'

echo -e "${BLUE}========================================${NC}"
echo -e "${BLUE}  Deploy TWS Tick Collector to Pi${NC}"
echo -e "${BLUE}========================================${NC}"
echo ""

# Step 1: Copy the new script
echo -e "${YELLOW}Step 1: Copying TWS tick collector to Pi...${NC}"
scp collect_spy_ticks_tws_pi.py ${PI_HOST}:~/quant_collector/
echo -e "${GREEN}✓ Script copied${NC}"
echo ""

# Step 2: SSH in and set up
echo -e "${YELLOW}Step 2: Setting up on Pi...${NC}"
ssh ${PI_HOST} << 'ENDSSH'
cd ~/quant_collector
source venv/bin/activate

echo "Installing ibapi..."
pip install ibapi 2>/dev/null || echo "ibapi may need manual install — see notes"

echo ""
echo "Creating data directory..."
mkdir -p ~/quant_collector/data/spy_ticks

echo ""
echo "Making script executable..."
chmod +x collect_spy_ticks_tws_pi.py

echo ""
echo "Stopping old Finnhub collectors..."
pkill -f "collect_spy_1sec_pi.py" 2>/dev/null && echo "  Stopped collect_spy_1sec_pi.py" || echo "  (not running)"
pkill -f "collect_spy_websocket_pi.py" 2>/dev/null && echo "  Stopped collect_spy_websocket_pi.py" || echo "  (not running)"

echo ""
echo "Updating crontab..."
# Remove old Finnhub collector cron jobs, add TWS collector
(crontab -l 2>/dev/null | grep -v 'collect_spy_1sec_pi.py' | grep -v 'collect_spy_websocket_pi.py' | grep -v 'collect_spy_ticks_tws_pi.py'; \
 echo "# TWS Tick Collector - starts at 6:20 AM PT (10 min before market open)"; \
 echo "20 6 * * 1-5 /home/andrewcopeland/quant_collector/venv/bin/python /home/andrewcopeland/quant_collector/collect_spy_ticks_tws_pi.py >> /home/andrewcopeland/quant_collector/tws_tick_cron.log 2>&1") | crontab -

echo ""
echo "✅ Updated crontab:"
crontab -l

echo ""
echo "Current data directories:"
ls -la ~/quant_collector/data/
ENDSSH

echo ""
echo -e "${GREEN}========================================${NC}"
echo -e "${GREEN}  ✅ Deployment Complete!${NC}"
echo -e "${GREEN}========================================${NC}"
echo ""
echo -e "${YELLOW}IMPORTANT: You still need IB Gateway running on the Pi!${NC}"
echo -e "See: IBKR_PI_DEPLOYMENT.md for IB Gateway + IBC setup"
echo ""
echo -e "The collector will auto-start at 6:20 AM PT on weekdays."
echo -e "It connects to IB Gateway on localhost:4001 (paper trading)."
echo ""
echo -e "${BLUE}Monitor with:${NC}"
echo -e "  ssh ${PI_HOST} \"tail -f ~/quant_collector/spy_ticks_tws.log\""
echo ""
echo -e "${BLUE}Check data:${NC}"
echo -e "  ssh ${PI_HOST} \"ls -lh ~/quant_collector/data/spy_ticks/\""
