#!/bin/bash
# Corrected deployment script - using 'pi' username

echo "🚀 Deploying WebSocket Collector to Raspberry Pi"
echo "Using username: pi (not nate!)"
echo ""

echo "Step 1: Copy script to Pi..."
scp /Users/nate/quant/thats_my_quantv1/collect_spy_websocket_pi.py pi@100.122.215.39:~/quant_collector/

echo ""
echo "Step 2: Install dependencies and set up cron..."
ssh pi@100.122.215.39 << 'ENDSSH'
cd ~/quant_collector
source venv/bin/activate

echo "Installing websocket-client..."
pip install websocket-client

echo ""
echo "Updating crontab..."
# Remove old spy collector entries and add new WebSocket one
(crontab -l 2>/dev/null | grep -v 'collect_spy_1sec_pi.py' | grep -v 'collect_spy_websocket_pi.py'; echo "25 6 * * 1-5 /home/pi/quant_collector/venv/bin/python /home/pi/quant_collector/collect_spy_websocket_pi.py >> /home/pi/quant_collector/websocket_cron.log 2>&1") | crontab -

echo ""
echo "✅ Current crontab:"
crontab -l

echo ""
echo "✅ Deployment complete!"
echo "The WebSocket collector will start at 6:25 AM PT (in ~6 hours)"
ENDSSH

echo ""
echo "🎉 All done! Your Pi is ready to collect real-time tick data!"
