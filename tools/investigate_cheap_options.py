#!/usr/bin/env python3
"""Investigate why some selected options are so cheap despite ATM filters.
Check a few low-price trades to see:
- What strike was selected vs underlying price
- How many strikes OTM it actually was
- What the ATM option price was vs what we got
- Expiration date vs trade date
"""
import sys
sys.path.insert(0, '/Users/nate/quant/thats_my_quantv1')
import pandas as pd
import numpy as np
from backtest_with_stops import load_options_data_before

# Load the original greeks backtest (with low-price trades)
df = pd.read_csv('/Users/nate/quant/thats_my_quantv1/1_month_data/backtest_feb2_greeks.csv')
low = df[df['entry_price'] < 0.50].copy()

print("="*80)
print("INVESTIGATING LOW-PRICE OPTIONS")
print("="*80)

# Pick a few examples to inspect
examples = low.nsmallest(5, 'entry_price')

for idx, trade in examples.iterrows():
    print(f"\n{'='*80}")
    print(f"Trade at {trade['entry_time']}")
    print(f"Entry price: ${trade['entry_price']:.2f}")
    print(f"Strike: ${trade['strike']:.2f}")
    print(f"Underlying (SPY): ${trade['entry_spy']:.2f}")
    print(f"Strikes OTM: {(trade['strike'] - trade['entry_spy']):.2f} (calls) or {(trade['entry_spy'] - trade['strike']):.2f} (puts)")
    
    # Load the snapshot
    entry_ts = pd.Timestamp(trade['entry_time'])
    if entry_ts.tzinfo is None:
        import pytz
        est = pytz.timezone('America/New_York')
        entry_ts = est.localize(entry_ts)
    
    opts, snap_str, snap_ts = load_options_data_before(entry_ts, symbol='SPY', max_delay_minutes=10)
    
    if opts is not None:
        # Normalize columns
        opts.columns = opts.columns.str.strip().str.lower()
        opts['expiration'] = pd.to_datetime(opts['expiration'])
        opts['date'] = pd.to_datetime(opts['date'])
        
        # Show selected option details
        selected = opts[opts['strike'] == trade['strike']]
        if not selected.empty:
            sel = selected.iloc[0]
            print(f"\nSelected option details:")
            print(f"  Type: {sel.get('type', 'N/A')}")
            print(f"  Date: {sel.get('date', 'N/A')}")
            print(f"  Expiration: {sel.get('expiration', 'N/A')}")
            print(f"  Bid: ${sel.get('bid', np.nan):.2f}, Ask: ${sel.get('ask', np.nan):.2f}, Close: ${sel.get('close', np.nan):.2f}")
            print(f"  IV: {sel.get('implied_volatility', np.nan):.4f}")
        
        # Find actual ATM strike and show those options
        underlying = trade['entry_spy']
        strikes = sorted(opts['strike'].unique())
        distances = [abs(s - underlying) for s in strikes]
        atm_strike = strikes[distances.index(min(distances))]
        
        print(f"\nActual ATM strike: ${atm_strike:.2f} (distance from underlying: ${abs(atm_strike - underlying):.2f})")
        
        # Show ATM options for both call and put
        atm_opts = opts[opts['strike'] == atm_strike].copy()
        atm_opts['expiration_date'] = atm_opts['expiration'].dt.date
        atm_opts['trade_date'] = atm_opts['date'].dt.date
        atm_opts['same_day'] = atm_opts['expiration_date'] == atm_opts['trade_date']
        
        print(f"\nATM options at strike ${atm_strike}:")
        for _, opt in atm_opts.iterrows():
            print(f"  {opt['type']}: bid=${opt.get('bid', np.nan):.2f}, ask=${opt.get('ask', np.nan):.2f}, close=${opt.get('close', np.nan):.2f}, IV={opt.get('implied_volatility', np.nan):.4f}, same_day={opt['same_day']}")
        
        # Calculate strike interval
        if len(strikes) >= 2:
            strike_interval = strikes[1] - strikes[0]
            print(f"\nStrike interval: ${strike_interval:.2f}")
            
            # Check how many strikes away the selected strike is
            if trade['strike'] > underlying:
                strikes_away = (trade['strike'] - atm_strike) / strike_interval
                print(f"Selected strike is {strikes_away:.1f} strikes ABOVE ATM (call is OTM)")
            elif trade['strike'] < underlying:
                strikes_away = (atm_strike - trade['strike']) / strike_interval
                print(f"Selected strike is {strikes_away:.1f} strikes BELOW ATM (put is OTM)")
            else:
                print(f"Selected strike IS ATM")

print(f"\n{'='*80}")
