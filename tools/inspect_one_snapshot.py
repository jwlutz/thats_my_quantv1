import sys
sys.path.insert(0, '/Users/nate/quant/thats_my_quantv1')
import pandas as pd
from backtest_with_stops import find_atm_option

path = '/Users/nate/Options_data/intraday/0725/2026-02-02/SPY_options_20260202_0725.csv'
print('Reading', path)
df = pd.read_csv(path)
print('Columns:', df.columns.tolist())
print('Rows:', len(df))
print(df.head().to_string())
# Try find atm around 696 for calls
print('\nSample date/expiration values:')
print(df['date'].iloc[0], type(df['date'].iloc[0]))
print(df['expiration'].iloc[0], type(df['expiration'].iloc[0]))
bid,strike,strikes_otm = find_atm_option(df, 696.05, 'C', max_strikes_otm=2, min_price=0.01)
print('\nfind_atm_option result (min_price=0.01):', bid, strike, strikes_otm)

bid2,strike2,strikes_otm2 = find_atm_option(df, 696.05, 'C', max_strikes_otm=2, min_price=0.10)
print('find_atm_option result (min_price=0.10):', bid2, strike2, strikes_otm2)
