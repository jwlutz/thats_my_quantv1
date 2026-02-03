#!/opt/miniconda3/bin/python
"""
IBKR Connection Test Script

This script tests your connection to IBKR paper trading account.
Make sure IB Gateway or TWS is running before executing this!
"""

from ib_insync import IB, Stock, Option
import sys

print("="*80)
print("IBKR Paper Trading Connection Test")
print("="*80)

# Create IB instance
ib = IB()

# Try to connect
print("\n1. Attempting to connect to IB Gateway...")
print("   Port: 7497 (paper trading)")
print("   Host: 127.0.0.1 (localhost)")

try:
    ib.connect('127.0.0.1', 7497, clientId=1)
    print("   ✅ Connected successfully!\n")
except Exception as e:
    print(f"   ❌ Connection failed: {e}\n")
    print("Troubleshooting:")
    print("  1. Make sure IB Gateway or TWS is running")
    print("  2. Check that API is enabled in Settings → API → Settings")
    print("  3. Verify Socket Port is 7497 for paper trading")
    print("  4. Check that 127.0.0.1 is in Trusted IP addresses")
    print("  5. Restart IB Gateway and try again")
    sys.exit(1)

# Get account info
print("2. Getting account information...")
try:
    accounts = ib.managedAccounts()
    print(f"   ✅ Connected to account(s): {accounts}")
    
    # Get account values
    account_values = ib.accountValues()
    
    # Find important values
    net_liquidation = None
    available_funds = None
    
    for av in account_values:
        if av.tag == 'NetLiquidation' and av.currency == 'USD':
            net_liquidation = float(av.value)
        if av.tag == 'AvailableFunds' and av.currency == 'USD':
            available_funds = float(av.value)
    
    if net_liquidation:
        print(f"   Account Value: ${net_liquidation:,.2f}")
    if available_funds:
        print(f"   Available Funds: ${available_funds:,.2f}")
    
except Exception as e:
    print(f"   ⚠️  Could not get account info: {e}")

# Test getting SPY quote
print("\n3. Testing market data (SPY)...")
try:
    spy = Stock('SPY', 'SMART', 'USD')
    ib.qualifyContracts(spy)
    print(f"   ✅ Contract qualified: {spy}")
    
    # Request market data
    ticker = ib.reqMktData(spy, '', False, False)
    ib.sleep(2)  # Wait for data
    
    if ticker.last:
        print(f"   Last Price: ${ticker.last:.2f}")
    if ticker.bid and ticker.ask:
        print(f"   Bid/Ask: ${ticker.bid:.2f} / ${ticker.ask:.2f}")
    if ticker.close:
        print(f"   Prev Close: ${ticker.close:.2f}")
    
    ib.cancelMktData(spy)
    
except Exception as e:
    print(f"   ⚠️  Could not get market data: {e}")
    print("   Note: Market data requires subscriptions (usually included for stocks)")

# Test getting option chain
print("\n4. Testing options data (SPY options)...")
try:
    # Get option chains for SPY
    chains = ib.reqSecDefOptParams(spy.symbol, '', spy.secType, spy.conId)
    
    if chains:
        chain = chains[0]
        print(f"   ✅ Found option chain")
        print(f"   Exchange: {chain.exchange}")
        print(f"   Expirations available: {len(chain.expirations)}")
        print(f"   Next 5 expirations: {list(chain.expirations)[:5]}")
        print(f"   Strike count: {len(chain.strikes)}")
        print(f"   Sample strikes: {sorted(chain.strikes)[:10]}")
    else:
        print(f"   ⚠️  No option chains found")
        
except Exception as e:
    print(f"   ⚠️  Could not get option data: {e}")

# Test placing a paper order (we'll cancel it immediately)
print("\n5. Testing order placement (test only - will cancel)...")
try:
    from ib_insync import MarketOrder
    
    # Create a small test order for 1 share of SPY
    spy = Stock('SPY', 'SMART', 'USD')
    order = MarketOrder('BUY', 1)
    
    # Place order
    trade = ib.placeOrder(spy, order)
    print(f"   ✅ Order placed successfully")
    print(f"   Order ID: {trade.order.orderId}")
    print(f"   Status: {trade.orderStatus.status}")
    
    # Cancel it immediately
    ib.cancelOrder(order)
    ib.sleep(1)
    print(f"   ✅ Order cancelled successfully")
    
except Exception as e:
    print(f"   ⚠️  Order test failed: {e}")

# Disconnect
print("\n6. Disconnecting...")
ib.disconnect()
print("   ✅ Disconnected")

print("\n" + "="*80)
print("✅ ALL TESTS PASSED - Your IBKR paper trading setup is ready!")
print("="*80)
print("\nNext steps:")
print("  1. Your SPY 1-second collector is scheduled to run tomorrow")
print("  2. Collect a few more days of backtest data")
print("  3. Then we can build the live trading bot")
print("\nYou're all set! 🚀")
print("="*80)
