"""
SPY 1-second data collector using Interactive Brokers API
Requires: ib_insync library and IBKR account with market data subscription
"""

import os
from datetime import datetime, time
import pandas as pd
from ib_insync import IB, Stock, util
import time as time_module
import pytz
from pathlib import Path

class IBKRSPYCollector:
    def __init__(self, data_dir='~/SPY_data/1sec'):
        self.ib = IB()
        self.data_dir = Path(data_dir).expanduser()
        self.data_dir.mkdir(parents=True, exist_ok=True)
        
        # Market hours (Eastern Time)
        self.market_start = time(9, 30)
        self.market_end = time(16, 0)
        self.et_tz = pytz.timezone('US/Eastern')
        
        # Buffer for collecting ticks
        self.tick_buffer = []
        self.bars = []
        
        print(f"[{datetime.now()}] IBKR SPY Collector initialized")
        print(f"Data directory: {self.data_dir}")
    
    def connect(self, host='127.0.0.1', port=7497, client_id=1):
        """
        Connect to IB Gateway or TWS
        
        Ports:
        - 7497: TWS Live
        - 7496: TWS Paper Trading
        - 4002: IB Gateway Live  
        - 4001: IB Gateway Paper Trading
        """
        try:
            self.ib.connect(host, port, clientId=client_id)
            print(f"[{datetime.now()}] Connected to IBKR on {host}:{port}")
            return True
        except Exception as e:
            print(f"[{datetime.now()}] Failed to connect: {e}")
            return False
    
    def is_market_hours(self):
        """Check if current time is within market hours"""
        now = datetime.now(self.et_tz)
        current_time = now.time()
        current_day = now.weekday()
        
        # Monday = 0, Friday = 4
        if current_day > 4:
            return False
        
        return self.market_start <= current_time <= self.market_end
    
    def on_tick(self, ticks, contract):
        """Callback for real-time tick data"""
        for tick in ticks:
            if tick.tickType == 1:  # Last trade
                tick_data = {
                    'timestamp': datetime.fromtimestamp(tick.time, tz=self.et_tz),
                    'price': tick.price,
                    'size': tick.size
                }
                self.tick_buffer.append(tick_data)
    
    def aggregate_to_bars(self):
        """Aggregate ticks into 1-second OHLCV bars"""
        if not self.tick_buffer:
            return
        
        df = pd.DataFrame(self.tick_buffer)
        df['second'] = df['timestamp'].dt.floor('S')
        
        # Group by second and create OHLCV
        bars = df.groupby('second').agg({
            'price': ['first', 'max', 'min', 'last'],
            'size': 'sum'
        })
        
        bars.columns = ['open', 'high', 'low', 'close', 'volume']
        bars['num_trades'] = df.groupby('second').size()
        bars.reset_index(inplace=True)
        bars.rename(columns={'second': 'timestamp'}, inplace=True)
        
        self.bars.extend(bars.to_dict('records'))
        self.tick_buffer = []  # Clear buffer
        
        print(f"[{datetime.now()}] Aggregated {len(bars)} bars, Total: {len(self.bars)}")
    
    def save_data(self):
        """Save collected data to CSV"""
        if not self.bars:
            print(f"[{datetime.now()}] No data to save")
            return
        
        df = pd.DataFrame(self.bars)
        today = datetime.now().strftime('%Y-%m-%d')
        filename = self.data_dir / f'spy_1sec_ibkr_{today}.csv'
        
        df.to_csv(filename, index=False)
        print(f"[{datetime.now()}] Saved {len(df)} bars to {filename}")
        
        return filename
    
    def collect(self):
        """Main collection loop"""
        # Define SPY contract
        spy = Stock('SPY', 'SMART', 'USD')
        self.ib.qualifyContracts(spy)
        
        print(f"[{datetime.now()}] Starting real-time data collection for SPY")
        print(f"Market hours: {self.market_start} - {self.market_end} ET")
        
        # Request real-time tick data
        self.ib.reqMktData(spy, '', False, False)
        
        # Subscribe to tick events
        spy.updateEvent += self.on_tick
        
        last_aggregate = time_module.time()
        last_save = time_module.time()
        
        try:
            while True:
                # Check if market is open
                if not self.is_market_hours():
                    print(f"[{datetime.now()}] Outside market hours, stopping collection")
                    break
                
                # Process any pending messages
                self.ib.sleep(0.1)
                
                # Aggregate ticks every second
                if time_module.time() - last_aggregate >= 1.0:
                    self.aggregate_to_bars()
                    last_aggregate = time_module.time()
                
                # Save data every 5 minutes
                if time_module.time() - last_save >= 300:
                    self.save_data()
                    last_save = time_module.time()
        
        except KeyboardInterrupt:
            print(f"\n[{datetime.now()}] Collection interrupted by user")
        finally:
            # Final save
            self.aggregate_to_bars()
            self.save_data()
            
            # Disconnect
            self.ib.disconnect()
            print(f"[{datetime.now()}] Disconnected from IBKR")
            print(f"Total bars collected: {len(self.bars)}")

def main():
    """Main entry point for IBKR collector"""
    
    # Configuration
    HOST = '127.0.0.1'
    PORT = 4001  # IB Gateway Paper Trading (change to 4002 for live)
    CLIENT_ID = 1
    
    collector = IBKRSPYCollector()
    
    if not collector.is_market_hours():
        print("Market is closed. Exiting.")
        return
    
    if collector.connect(HOST, PORT, CLIENT_ID):
        collector.collect()
    else:
        print("Failed to connect to IBKR. Make sure TWS or IB Gateway is running.")

if __name__ == '__main__':
    main()
