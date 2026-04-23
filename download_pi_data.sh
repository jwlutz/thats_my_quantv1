#!/bin/bash
#
# Download Data from Raspberry Pi (Works Locally or Remote via Tailscale)
#
# This script downloads collected SPY and options data from your Raspberry Pi
# to your Mac for backtesting.
#
# Usage:
#   ./download_pi_data.sh           # Download all data
#   ./download_pi_data.sh spy        # Download only SPY data
#   ./download_pi_data.sh options    # Download only options data
#   ./download_pi_data.sh today      # Download only today's data
#

# Configuration
# UPDATE THIS: Use Tailscale IP if Pi is remote (100.x.x.x)
# or use raspberrypi.local if on same network
PI_HOST="andrewcopeland@100.122.215.39"  # Tailscale IP for remote access

PI_DATA_DIR="~/IBKR/quant_collector/data"

LOCAL_SPY_DIR="/Users/nate/SPY_data/1sec"
LOCAL_OPTIONS_DIR="/Users/nate/Options_data/intraday"

# Colors for output
GREEN='\033[0;32m'
BLUE='\033[0;34m'
RED='\033[0;31m'
YELLOW='\033[1;33m'
NC='\033[0m' # No Color

# Functions
print_header() {
    echo -e "${BLUE}========================================${NC}"
    echo -e "${BLUE}  Downloading Data from Raspberry Pi${NC}"
    echo -e "${BLUE}========================================${NC}"
}

print_success() {
    echo -e "${GREEN}✓ $1${NC}"
}

print_error() {
    echo -e "${RED}✗ $1${NC}"
}

print_info() {
    echo -e "${YELLOW}ℹ $1${NC}"
}

check_connection() {
    echo -e "\n${YELLOW}Checking connection to Pi...${NC}"
    
    # Extract hostname from PI_HOST (remove pi@ prefix)
    PI_HOSTNAME=$(echo "$PI_HOST" | cut -d'@' -f2)
    
    # Try to ping (works for .local and Tailscale IPs)
    if ping -c 1 -W 3 "$PI_HOSTNAME" > /dev/null 2>&1; then
        print_success "Pi is reachable at $PI_HOSTNAME"
        return 0
    else
        print_error "Cannot reach Pi at $PI_HOSTNAME"
        echo ""
        print_info "Troubleshooting:"
        echo "  1. If using raspberrypi.local: Make sure you're on same network"
        echo "  2. If using Tailscale IP (100.x.x.x): Make sure Tailscale is running on your Mac"
        echo "  3. Try SSH manually: ssh $PI_HOST"
        echo "  4. Update PI_HOST in this script if Pi's address changed"
        return 1
    fi
}

download_spy_data() {
    echo -e "\n${YELLOW}Downloading SPY 1-second data...${NC}"
    
    # Create local directory
    mkdir -p "$LOCAL_SPY_DIR"
    
    # Download with rsync (preserves timestamps, resumes interrupted transfers)
    if rsync -avz --progress "$PI_HOST:$PI_DATA_DIR/spy_1sec/" "$LOCAL_SPY_DIR/"; then
        print_success "SPY data downloaded"
        
        # Show file count
        file_count=$(ls -1 "$LOCAL_SPY_DIR"/*.csv 2>/dev/null | wc -l)
        total_size=$(du -sh "$LOCAL_SPY_DIR" | cut -f1)
        print_info "$file_count files, $total_size total"
    else
        print_error "Failed to download SPY data"
        return 1
    fi
}

download_options_data() {
    echo -e "\n${YELLOW}Downloading options data...${NC}"
    
    # Create local directory
    mkdir -p "$LOCAL_OPTIONS_DIR"
    
    # Download with rsync
    if rsync -avz --progress "$PI_HOST:$PI_DATA_DIR/options/" "$LOCAL_OPTIONS_DIR/"; then
        print_success "Options data downloaded"
        
        # Show file count
        file_count=$(find "$LOCAL_OPTIONS_DIR" -name "*.csv" 2>/dev/null | wc -l)
        total_size=$(du -sh "$LOCAL_OPTIONS_DIR" 2>/dev/null | cut -f1)
        print_info "$file_count files, $total_size total"
    else
        print_error "Failed to download options data"
        return 1
    fi
}

download_today_only() {
    TODAY=$(date +%Y-%m-%d)
    echo -e "\n${YELLOW}Downloading today's data ($TODAY)...${NC}"
    
    # SPY data for today
    echo "Downloading SPY data for $TODAY..."
    mkdir -p "$LOCAL_SPY_DIR"
    scp "$PI_HOST:$PI_DATA_DIR/spy_1sec/spy_1sec_$TODAY.csv" "$LOCAL_SPY_DIR/" 2>/dev/null
    
    if [ $? -eq 0 ]; then
        print_success "SPY data for $TODAY downloaded"
    else
        print_info "No SPY data found for $TODAY"
    fi
    
    # Options data for today
    echo "Downloading options data for $TODAY..."
    mkdir -p "$LOCAL_OPTIONS_DIR"
    rsync -avz --progress "$PI_HOST:$PI_DATA_DIR/options/*/$TODAY/" "$LOCAL_OPTIONS_DIR/" 2>/dev/null
    
    if [ $? -eq 0 ]; then
        print_success "Options data for $TODAY downloaded"
    else
        print_info "No options data found for $TODAY"
    fi
}

show_logs() {
    echo -e "\n${YELLOW}Recent collector logs:${NC}"
    echo -e "\n${BLUE}--- SPY Collector (last 10 lines) ---${NC}"
    ssh "$PI_HOST" "tail -10 ~/quant_collector/spy_collector.log" 2>/dev/null
    
    echo -e "\n${BLUE}--- Options Collector (last 10 lines) ---${NC}"
    ssh "$PI_HOST" "tail -10 ~/quant_collector/options_collector.log" 2>/dev/null
}

show_stats() {
    echo -e "\n${YELLOW}Raspberry Pi data statistics:${NC}"
    
    echo -e "\n${BLUE}SPY 1-second data:${NC}"
    ssh "$PI_HOST" "ls -lh ~/quant_collector/data/spy_1sec/ 2>/dev/null | tail -5"
    ssh "$PI_HOST" "du -sh ~/quant_collector/data/spy_1sec/ 2>/dev/null"
    
    echo -e "\n${BLUE}Options data:${NC}"
    ssh "$PI_HOST" "find ~/quant_collector/data/options/ -name '*.csv' | wc -l" 2>/dev/null | xargs echo "Total files:"
    ssh "$PI_HOST" "du -sh ~/quant_collector/data/options/ 2>/dev/null"
}

show_help() {
    echo "Usage: $0 [option]"
    echo ""
    echo "Options:"
    echo "  (no args)    Download all data"
    echo "  spy          Download only SPY 1-second data"
    echo "  options      Download only options data"
    echo "  today        Download only today's data"
    echo "  logs         Show recent collector logs"
    echo "  stats        Show Pi data statistics"
    echo "  help         Show this help message"
    echo ""
    echo "Examples:"
    echo "  $0                 # Download everything"
    echo "  $0 spy             # Quick SPY data sync"
    echo "  $0 today           # Get just today's data"
    echo "  $0 logs            # Check if collectors are working"
}

# Main script
print_header

# Check connection first
if ! check_connection; then
    exit 1
fi

# Parse command
case "${1:-all}" in
    spy)
        download_spy_data
        ;;
    options)
        download_options_data
        ;;
    today)
        download_today_only
        ;;
    logs)
        show_logs
        ;;
    stats)
        show_stats
        ;;
    help)
        show_help
        ;;
    all|"")
        download_spy_data
        download_options_data
        echo -e "\n${GREEN}========================================${NC}"
        echo -e "${GREEN}  Download Complete!${NC}"
        echo -e "${GREEN}========================================${NC}"
        ;;
    *)
        print_error "Unknown option: $1"
        show_help
        exit 1
        ;;
esac

echo ""
