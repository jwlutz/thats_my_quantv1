import sys
sys.path.insert(0, '/Users/nate/quant/thats_my_quantv1')

import pandas as pd
from pathlib import Path

# Load one snapshot
options_dir = Path('/Users/nate/Options_data/intraday')
jan23_dirs = sorted(options_dir.glob('*/2026-01-23'))

print(f"Found {len(jan23_dirs)} snapshots")

# Check first snapshot with SPY data
df = None
for dir_path in jan23_dirs:
    time_str = dir_path.parent.name
    spy_file = dir_path / 'options_SPY_2026-01-23.csv'
    if spy_file.exists():
        df = pd.read_csv(spy_file)
        break

if df is None:
    print("No SPY files found!")
    sys.exit(1)
snapshot_time = pd.to_datetime(f'2026-01-23 {time_str[:2]}:{time_str[2:]}:00').tz_localize('America/New_York')

print(f'\nSnapshot at {snapshot_time}')
print(f'Total options in CSV: {len(df)}')

# Check expirations
df['expiration'] = pd.to_datetime(df['expiration'])
print(f'\nExpiration dates available:')
print(df['expiration'].value_counts().sort_index())

same_day = df[df['expiration'].dt.date == snapshot_time.date()]
print(f'\n0-DTE options (expiring {snapshot_time.date()}): {len(same_day)}')

# Check if they have valid prices
same_day_with_price = same_day[(same_day['bid'] > 0) & (same_day['bid'].notna())]
print(f'0-DTE with valid bid > 0: {len(same_day_with_price)}')

if len(same_day_with_price) > 0:
    print(f'\nSample 0-DTE options:')
    print(same_day_with_price[['type', 'strike', 'bid', 'ask', 'close']].head(10))
    
    # Check what the underlying price was
    spy_1min = pd.read_csv('/Users/nate/quant/thats_my_quantv1/1_month_data/spy_1min_jan23.csv',
                           index_col=0, parse_dates=True)
    spy_1min = spy_1min.loc['2026-01-23']
    
    if snapshot_time in spy_1min.index:
        underlying = spy_1min.loc[snapshot_time, 'Close']
        print(f'\nUnderlying SPY price at {snapshot_time}: ${underlying:.2f}')
        
        # Find ATM
        same_day_with_price['strike_diff'] = abs(same_day_with_price['strike'] - underlying)
        atm = same_day_with_price.sort_values('strike_diff').head(10)
        print(f'\nClosest strikes to ATM:')
        print(atm[['type', 'strike', 'strike_diff', 'bid', 'ask', 'close']])
