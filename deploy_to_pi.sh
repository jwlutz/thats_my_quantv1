#!/bin/bash
# Quick deployment script for Raspberry Pi

echo "🚀 Deploying WebSocket Collector to Raspberry Pi..."
echo ""
echo "Step 1: Copy script to Pi"
scp collect_spy_websocket_pi.py raspberrypi:~/quant_collector/

echo ""
echo "Step 2: SSH into Pi and set up..."
ssh raspberrypi << 'ENDSSH'
cd ~/quant_collector
source venv/bin/activate
echo "Installing websocket-client..."
pip install websocket-client
echo ""
echo "Testing if script runs..."
python -c "import websocket; print('✅ websocket-client installed!')"
echo ""
echo "Setting up cron job..."
# Backup existing crontab
crontab -l > crontab_backup_$(date +%Y%m%d_%H%M%S).txt 2>/dev/null || true

# Add new cron job (removes old spy collector lines first)
(crontab -l 2>/dev/null | grep -v 'collect_spy_1sec_pi.py' | grep -v 'collect_spy_websocket_pi.py'; echo "25 6 * * 1-5 /home/nate/quant_collector/venv/bin/python /home/nate/quant_collector/collect_spy_websocket_pi.py >> /home/nate/quant_collector/websocket_cron.log 2>&1") | crontab -

echo "✅ Cron job updated!"
echo ""
echo "Current crontab:"
crontab -l
ENDSSH

echo ""
echo "✅ Deployment complete!"
echo ""
echo "The collector will run automatically at 6:25 AM PT (9:25 AM ET)"
echo "That's about 6 hours from now!"
