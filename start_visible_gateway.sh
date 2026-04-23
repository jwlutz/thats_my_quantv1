#!/bin/bash
pkill -f "java.*ibgateway"
pkill -f "java.*ibc"
pkill -f "Xvfb"
sleep 2
export JAVA_PATH=$(find ~/.local/share/i4j_jres -name "java" -type f 2>/dev/null | head -1)
export JAVA_PATH=$(dirname "$JAVA_PATH")
DISPLAY=:0 ~/ibc/gatewaystart.sh --ibc-path ~/ibc --ibc-ini ~/ibc/config.ini --gateway-path ~/Jts --java-path "$JAVA_PATH" --mode paper --on2fatimeout restart
