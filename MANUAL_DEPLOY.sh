#!/bin/bash
# Manual deployment instructions

echo "🚀 Manual Deployment to Raspberry Pi"
echo "===================================="
echo ""
echo "Password from your docs: G2MFmrmj34u6TcQ"
echo ""
echo "Step 1: Copy the WebSocket collector"
echo "--------------------------------------"
echo "Run this command and enter password when prompted:"
echo ""
echo "scp /Users/nate/quant/thats_my_quantv1/collect_spy_websocket_pi.py nate@100.122.215.39:~/quant_collector/"
echo ""
echo "Step 2: SSH into the Pi"
echo "------------------------"
echo "ssh nate@100.122.215.39"
echo ""
echo "Step 3: Once connected, run these commands:"
echo "-------------------------------------------"
cat << 'EOF'
cd ~/quant_collector
source venv/bin/activate
pip install websocket-client

# Test the script exists
ls -l collect_spy_websocket_pi.py

# Update crontab
crontab -e
# Add this line:
25 6 * * 1-5 /home/nate/quant_collector/venv/bin/python /home/nate/quant_collector/collect_spy_websocket_pi.py >> /home/nate/quant_collector/websocket_cron.log 2>&1

# Verify crontab
crontab -l

# Test API key is set
echo $FINNHUB_API_KEY

# If not set, add it:
echo 'export FINNHUB_API_KEY="YOUR_KEY"' >> ~/.bashrc
source ~/.bashrc
EOF
echo ""
echo "Step 4: Test the collector (optional)"
echo "--------------------------------------"
echo "python collect_spy_websocket_pi.py"
echo "(It will run until 1 PM PT, or Ctrl+C to stop)"
echo ""
echo "===================================="
echo "Ready? Let's try step 1 first!"
