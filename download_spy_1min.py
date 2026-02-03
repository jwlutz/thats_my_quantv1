#!/usr/bin/env python
"""
Download SPY 1-minute candle data for the last 6 months.
Yahoo Finance only allows 7 days of 1-minute data per request,
so we download in chunks and combine them.
"""

import yfinance as yf
from datetime import datetime, timedelta
import pandas as pd
import time

def download_spy_1min_data(months=6, output_file='spy_1min_6months.csv'):
    """
    Download SPY 1-minute data for the specified number of months.
    
    Args:
        months: Number of months to look back (default 6)
        output_file: Output CSV filename
    """
    end_date = datetime.now()
    start_date = end_date - timedelta(days=30 * months)
    
    print(f'Downloading SPY 1-minute data from {start_date.date()} to {end_date.date()}...')
    print(f'Note: Yahoo Finance limits 1-minute data to 7 days per request.')
    print(f'Will download in 7-day chunks...\n')
    
    spy = yf.Ticker('SPY')
    all_data = []
    
    # Download in 7-day chunks (Yahoo limit is ~7-8 days)
    chunk_days = 7
    current_date = start_date
    chunk_num = 0
    
    while current_date < end_date:
        chunk_end = min(current_date + timedelta(days=chunk_days), end_date)
        chunk_num += 1
        
        print(f'Chunk {chunk_num}: {current_date.date()} to {chunk_end.date()}...', end=' ')
        
        try:
            df = spy.history(start=current_date, end=chunk_end, interval='1m')
            
            if not df.empty:
                all_data.append(df)
                print(f'✓ {len(df)} rows')
            else:
                print('✗ No data (weekend/holiday)')
                
            # Small delay to avoid rate limiting
            time.sleep(0.5)
            
        except Exception as e:
            print(f'✗ Error: {e}')
        
        current_date = chunk_end
    
    if not all_data:
        print('\n❌ No data downloaded!')
        return None
    
    # Combine all chunks
    print(f'\nCombining {len(all_data)} chunks...')
    full_df = pd.concat(all_data)
    
    # Remove duplicates (might occur at chunk boundaries)
    full_df = full_df[~full_df.index.duplicated(keep='first')]
    full_df = full_df.sort_index()
    
    print(f'\n✅ Downloaded {len(full_df):,} total rows')
    print(f'Date range: {full_df.index[0]} to {full_df.index[-1]}')
    print(f'Columns: {list(full_df.columns)}')
    print(f'\nFirst few rows:')
    print(full_df.head())
    print(f'\nLast few rows:')
    print(full_df.tail())
    
    # Save to CSV
    full_df.to_csv(output_file)
    print(f'\n✅ Saved to {output_file}')
    
    return full_df

if __name__ == '__main__':
    download_spy_1min_data(months=6, output_file='spy_1min_6months.csv')
