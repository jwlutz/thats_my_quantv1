import pandas as pd

df = pd.read_csv('/Users/nate/Options_data/intraday/1015/2026-01-23/options_SPY_2026-01-23.csv')
df['expiration'] = pd.to_datetime(df['expiration'])

dte0 = df[df['expiration'].dt.date == pd.to_datetime('2026-01-23').date()]

print(f'0-DTE options: {len(dte0)}')
print(f'Strike range: ${dte0["strike"].min():.2f} to ${dte0["strike"].max():.2f}')
print(f'\nAll unique 0-DTE strikes:')
print(sorted(dte0['strike'].unique()))
print(f'\n SPY was at ~$688.91 at 10:15 AM')
print(f'\nStrikes near ATM (680-700):')
near_atm = dte0[(dte0['strike'] >= 680) & (dte0['strike'] <= 700)]
if len(near_atm) > 0:
    print(near_atm[['type', 'strike', 'bid', 'ask', 'close']].sort_values('strike'))
else:
    print("No strikes in this range!")
