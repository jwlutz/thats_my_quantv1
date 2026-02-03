"""
Test script to check if IBKR market data subscriptions are active
"""

from ib_insync import IB, Stock
import sys

def test_market_data_subscription():
    """Test if market data subscription is active"""
    
    print("=" * 60)
    print("IBKR Market Data Subscription Test")
    print("=" * 60)
    
    ib = IB()
    
    # Try to connect
    print("\n1. Testing connection to IB Gateway/TWS...")
    try:
        # Try TWS live port first
        ib.connect('127.0.0.1', 7497, clientId=1)
        print("   ✅ Connected to TWS (Live Trading - Port 7497)")
    except:
        try:
            # Try paper trading port
            ib.connect('127.0.0.1', 7496, clientId=1)
            print("   ✅ Connected to TWS (Paper Trading - Port 7496)")
        except:
            try:
                # Try IB Gateway ports
                ib.connect('127.0.0.1', 4001, clientId=1)
                print("   ✅ Connected to IB Gateway (Paper Trading - Port 4001)")
            except Exception as e:
                print(f"   ❌ Connection failed: {e}")
                print("\n   Make sure IB Gateway or TWS is running!")
                return False
    
    # Check account
    print("\n2. Checking account information...")
    accounts = ib.managedAccounts()
    print(f"   Account(s): {accounts}")
    
    # Test market data for SPY
    print("\n3. Testing market data access for SPY...")
    spy = Stock('SPY', 'SMART', 'USD')
    
    try:
        ib.qualifyContracts(spy)
        print(f"   ✅ SPY contract qualified: {spy}")
    except Exception as e:
        print(f"   ❌ Failed to qualify SPY: {e}")
        ib.disconnect()
        return False
    
    # Request market data
    print("\n4. Requesting real-time market data...")
    try:
        ticker = ib.reqMktData(spy, '', False, False)
        ib.sleep(2)  # Wait for data
        
        print(f"\n   Market Data Response:")
        print(f"   Last Price: {ticker.last}")
        print(f"   Bid: {ticker.bid} x {ticker.bidSize}")
        print(f"   Ask: {ticker.ask} x {ticker.askSize}")
        print(f"   Volume: {ticker.volume}")
        print(f"   Last Trade Time: {ticker.time}")
        
        # Check if we got real data
        if ticker.last and ticker.last > 0:
            print("\n   ✅ SUCCESS! Market data is flowing!")
            print("   Your subscription is ACTIVE and working!")
            result = True
        elif hasattr(ticker, 'lastGreeks'):
            print("\n   ✅ Getting data, but market may be closed")
            print("   Your subscription appears to be active")
            result = True
        else:
            print("\n   ⚠️  No market data received")
            print("   Possible reasons:")
            print("   - Market is closed (need to test during market hours)")
            print("   - Subscription not active yet (can take 5-10 minutes)")
            print("   - Subscription payment pending")
            result = False
            
    except Exception as e:
        print(f"\n   ❌ Market data request failed: {e}")
        
        # Check for specific error messages
        error_str = str(e).lower()
        if 'market data' in error_str or 'subscription' in error_str:
            print("\n   ❌ Market data subscription NOT active!")
            print("   Go to: Account Management → Market Data Subscriptions")
            print("   Subscribe to: US Equity and Options Add-On ($14.50/month)")
        elif 'no funds' in error_str or 'payment' in error_str:
            print("\n   ⚠️  Payment issue detected")
            print("   Note: IBKR charges market data monthly to your account")
            print("   You need at least $15 in your account to cover the subscription")
        
        result = False
    
    # Disconnect
    ib.disconnect()
    print("\n" + "=" * 60)
    
    return result

def main():
    print("\nMake sure IB Gateway or TWS is running before proceeding!")
    print("Press Enter to continue or Ctrl+C to cancel...")
    try:
        input()
    except KeyboardInterrupt:
        print("\nTest cancelled")
        sys.exit(0)
    
    success = test_market_data_subscription()
    
    if success:
        print("\n🎉 You're all set! Ready to collect data!")
    else:
        print("\n❌ Setup incomplete. See messages above for next steps.")
        print("\nKey Points:")
        print("- Paper trading accounts still need paid market data subscriptions")
        print("- Subscriptions are billed monthly ($14.50)")
        print("- You need funds in account to cover the subscription")
        print("- Subscriptions can take 5-10 minutes to activate after signup")

if __name__ == '__main__':
    main()
