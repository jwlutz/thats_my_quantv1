"""
analyze_nvda_options.py

Usage:
    python -m scripts.analyze_nvda_options --data-dir /Users/nate/Options_data

What it does (assumptions; read before running):
- The script can't read files outside your machine from here; run it locally where your data lives.
- It searches the given directory (recursively) for files with "NVDA" in the filename and reads CSV files.
- For each date (trade date) it picks the nearest expiration after that date (smallest positive days-to-expiry) if expiry is present.
- "Within 5 strikes" is interpreted as: take the strike list for the chosen expiration, find the strike index closest to the underlying open price, and include strikes at indices [idx-5, idx+5]. This handles non-uniform strike increments.
- Underlying move is computed as (close - open) / open for the underlying on that same trade date. Threshold: absolute > 0.02.
- Option price used: mid = (bid + ask)/2 when available, else 'mid' column, else 'last'/'last_price'/'close'. We use open_mid and close_mid on the same trade date (if both available) to compute option return: (close_mid - open_mid)/open_mid.

Outputs:
- Average option return for NVDA CALLs (overall) on days with |underlying move| > 2%.
- Frequency: number of trade dates with |underlying move| > 2% divided by total unique trade dates in the dataset.
- Also outputs separate stats for up moves and down moves and the number of option contracts/days considered.

Notes and limitations:
- Because file schemas vary, the script attempts to infer column names. If your files use uncommon names, adapt the mapping in `infer_columns()` below.
- The script does not modify your files.

"""

import argparse
import os
import glob
import sys
try:
    import pandas as pd
    import numpy as np
except ImportError as e:
    print("Missing Python dependency:", e)
    print()
    print("Please install the required packages before running this script.")
    print("If you use conda (recommended for Miniconda):")
    print("  conda install -c conda-forge pandas numpy")
    print()
    print("Or with pip:")
    print("  python -m pip install pandas numpy")
    print()
    print("Or create a virtual environment and install from requirements.txt:")
    print("  python -m venv .venv && source .venv/bin/activate && pip install -r requirements.txt")
    sys.exit(1)
from datetime import datetime


def find_nvda_files(data_dir):
    # Recursively find files with NVDA in the filename (case-insensitive)
    pattern = os.path.join(os.path.abspath(data_dir), "**", "*NVDA*.*")
    files = glob.glob(pattern, recursive=True)
    # keep only CSV-like for now
    csvs = [f for f in files if f.lower().endswith('.csv')]
    return csvs


def infer_columns(df):
    # Return a mapping of normalized names we use to the actual column names found in df.
    cols = {c.lower(): c for c in df.columns}

    def find_any(candidates):
        for c in candidates:
            if c in cols:
                return cols[c]
        return None

    mapping = {
        'trade_date': find_any(['date', 'trade_date', 'datetime', 'timestamp']),
        'expiration': find_any(['expiration', 'expiry', 'exp_date', 'expir_date']),
        'strike': find_any(['strike', 'strike_price']),
        'option_type': find_any(['type', 'option_type', 'contract_type', 'side']),
        'bid': find_any(['bid']),
        'ask': find_any(['ask']),
        'mid': find_any(['mid', 'mark']),
        'last': find_any(['last', 'last_price', 'close', 'last_trade_price']),
        'underlying_open': find_any(['underlying_open', 'stock_open', 'underlying_open_price', 'open']),
        'underlying_close': find_any(['underlying_close', 'underlying_price', 'stock_close', 'close']),
        'symbol': find_any(['symbol', 'contractsymbol', 'contract_symbol']),
    }
    return mapping


def read_and_standardize(path):
    df = pd.read_csv(path)
    mapping = infer_columns(df)

    # normalize trade_date and expiration to datetimes if present
    if mapping['trade_date']:
        try:
            df['trade_date'] = pd.to_datetime(df[mapping['trade_date']])
        except Exception:
            # try parse as string date
            df['trade_date'] = pd.to_datetime(df[mapping['trade_date']], errors='coerce')
    else:
        # if no trade date column, try to infer from filename or set NaT
        df['trade_date'] = pd.NaT

    if mapping['expiration']:
        df['expiration'] = pd.to_datetime(df[mapping['expiration']], errors='coerce')
    else:
        df['expiration'] = pd.NaT

    # strike
    if mapping['strike']:
        df['strike'] = pd.to_numeric(df[mapping['strike']], errors='coerce')
    else:
        df['strike'] = np.nan

    # option type
    if mapping['option_type']:
        df['opt_type'] = df[mapping['option_type']].astype(str).str.lower()
    else:
        # attempt to infer CALL/PUT from 'symbol' if present (common in many chains: NVDA201216C150)
        if mapping['symbol']:
            symcol = mapping['symbol']
            df['opt_type'] = df[symcol].astype(str).str.upper().str.contains('C').map({True: 'call', False: 'put'})
        else:
            df['opt_type'] = None

    # price columns
    bid_col = mapping['bid']
    ask_col = mapping['ask']
    mid_col = mapping['mid']
    last_col = mapping['last']

    def safe_num(col):
        if col and col in df.columns:
            return pd.to_numeric(df[col], errors='coerce')
        return None

    bid = safe_num(bid_col)
    ask = safe_num(ask_col)
    mid = safe_num(mid_col)
    last = safe_num(last_col)

    if mid is None and (bid is not None and ask is not None):
        df['mid_price'] = (bid + ask) / 2.0
    elif mid is not None:
        df['mid_price'] = mid
    elif last is not None:
        df['mid_price'] = last
    else:
        df['mid_price'] = np.nan

    # underlying prices
    if mapping['underlying_open'] and mapping['underlying_open'] in df.columns:
        df['underlying_open'] = pd.to_numeric(df[mapping['underlying_open']], errors='coerce')
    else:
        df['underlying_open'] = np.nan
    if mapping['underlying_close'] and mapping['underlying_close'] in df.columns:
        df['underlying_close'] = pd.to_numeric(df[mapping['underlying_close']], errors='coerce')
    else:
        df['underlying_close'] = np.nan

    return df


def analyze(data_dir, verbose=False, threshold=0.02, direction='abs'):
    csvs = find_nvda_files(data_dir)
    if len(csvs) == 0:
        print(f"No NVDA CSV files found under {data_dir}. Make sure files contain 'NVDA' in filename and are CSVs.")
        return

    # We'll aggregate rows by trade_date and expiration.
    frames = []
    for f in csvs:
        try:
            df = read_and_standardize(f)
            df['_source_file'] = f
            frames.append(df)
            if verbose:
                print(f"Read {len(df)} rows from {f}")
        except Exception as e:
            print(f"Failed to read {f}: {e}")

    if len(frames) == 0:
        print("No parsable NVDA CSVs found.")
        return

    # Build a mapping from source file -> dataframe so we can pair snapshots (e.g., 10AM vs 1230PM)
    file_to_df = {df['_source_file'].iloc[0]: df for df in frames}

    # helper to extract time label from file path (parent directory name)
    def time_label_from_path(path):
        return os.path.basename(os.path.dirname(path))

    # group files by normalized trade_date and categorize as options vs underlying
    date_to_files = {}
    for fpath, df in file_to_df.items():
        # try to get a single date representative for this file
        td_vals = pd.to_datetime(df.get('trade_date', pd.NaT), errors='coerce')
        td = pd.NaT
        if td_vals.notna().any():
            td = td_vals.dropna().iloc[0]
        else:
            # fallback to filename
            basename = os.path.basename(fpath)
            for part in basename.replace('-', '_').split('_'):
                if len(part) >= 8 and part[:8].isdigit():
                    try:
                        td = pd.to_datetime(part[:8], format='%Y%m%d')
                        break
                    except Exception:
                        continue
        if pd.isna(td):
            continue
        nd = pd.to_datetime(td).date()
        entry = date_to_files.setdefault(nd, {'options': [], 'underlying': []})
        fname = os.path.basename(fpath).lower()
        if 'option' in fname:
            entry['options'].append(fpath)
        elif 'underlying' in fname:
            entry['underlying'].append(fpath)
        else:
            # heuristics: if file has a 'strike' column it's an options snapshot
            if 'strike' in df.columns:
                entry['options'].append(fpath)
            else:
                entry['underlying'].append(fpath)

    result_rows = []

    for nd, files in sorted(date_to_files.items()):
        opts = files.get('options', [])
        unds = files.get('underlying', [])
        if len(opts) < 2:
            # need at least two option snapshots to compute an open->close option return
            continue
        # sort option snapshots by parent directory/time label
        opts_sorted = sorted(opts, key=lambda p: time_label_from_path(p))
        open_file = opts_sorted[0]
        close_file = opts_sorted[-1]
        df_open = file_to_df[open_file].copy()
        df_close = file_to_df[close_file].copy()
        # find underlying files matching the same parent dir names if possible
        def pick_underlying_for_snapshot(snapshot_path):
            snap_label = time_label_from_path(snapshot_path)
            for u in unds:
                if time_label_from_path(u) == snap_label:
                    return file_to_df[u]
            # fallback: if only one underlying file exists for the date, use it
            if len(unds) == 1:
                return file_to_df[unds[0]]
            # fallback: return None
            return None

        df_under_open = pick_underlying_for_snapshot(open_file)
        df_under_close = pick_underlying_for_snapshot(close_file)

        # extract underlying prices from each snapshot (look for underlying_open/close or any numeric price)
        def extract_underlying_price(df):
            for col in ('underlying_open', 'underlying_close', 'underlying_price', 'spot'):
                if col in df.columns and df[col].notna().any():
                    return float(df[col].dropna().iloc[0])
            # fallback: try 'last' or 'mid_price' in rows that look like underlying file (single-row files)
            for col in ('last', 'mid_price'):
                if col in df.columns and df[col].notna().any():
                    return float(df[col].dropna().iloc[0])
            # no underlying price found
            return None

        u_open_val = extract_underlying_price(df_open)
        u_close_val = extract_underlying_price(df_close)
        if u_open_val is None or u_close_val is None:
            # can't compute underlying move for this date
            continue
        underlying_return = (float(u_close_val) - float(u_open_val)) / float(u_open_val)

        # filter CALLS in each snapshot
        def filter_calls(df):
            df = df.copy()
            df['opt_type_norm'] = df.get('opt_type', '').astype(str).str.lower().fillna('')
            calls = df[df['opt_type_norm'].str.contains('call|c', na=False)].copy()
            # If we couldn't identify calls from an opt_type column or symbol (common when files are call-only),
            # assume the file contains only calls and return all rows.
            if calls.empty:
                if 'symbol' in df.columns:
                    syms = df['symbol'].astype(str).unique()
                    # if symbol column contains only 'NVDA' (or the underlying) it's not a contract symbol
                    if len(syms) == 1 and syms[0].upper() == 'NVDA':
                        return df
                    # otherwise try to detect 'C' inside symbol strings
                    contains_c = df['symbol'].astype(str).str.contains('C', na=False)
                    if contains_c.any():
                        return df[contains_c].copy()
                    # fallback: assume call-only
                    return df
                # no symbol column; assume call-only
                return df
            return calls

        calls_open = filter_calls(df_open)
        calls_close = filter_calls(df_close)
        if calls_open.empty or calls_close.empty:
            continue

        # ensure strike and mid_price exist
        calls_open['strike'] = pd.to_numeric(calls_open.get('strike', pd.Series(dtype=float)), errors='coerce')
        calls_close['strike'] = pd.to_numeric(calls_close.get('strike', pd.Series(dtype=float)), errors='coerce')
        calls_open['mid_price'] = pd.to_numeric(calls_open.get('mid_price', pd.Series(dtype=float)), errors='coerce')
        calls_close['mid_price'] = pd.to_numeric(calls_close.get('mid_price', pd.Series(dtype=float)), errors='coerce')

        # merge on strike by nearest match (handles small differences in strike lists between snapshots)
        open_df = calls_open[['strike', 'mid_price']].dropna()
        close_df = calls_close[['strike', 'mid_price']].dropna()
        if open_df.empty or close_df.empty:
            continue

        merged_rows = []
        close_strikes = close_df['strike'].values
        close_mids = close_df['mid_price'].values
        for _, orow in open_df.iterrows():
            o_strike = orow['strike']
            o_mid = orow['mid_price']
            # find closest strike in the close snapshot
            j = int(np.argmin(np.abs(close_strikes - o_strike)))
            c_strike = float(close_strikes[j])
            c_mid = float(close_mids[j])
            merged_rows.append({'strike_open': float(o_strike), 'mid_price_open': float(o_mid), 'strike_close': c_strike, 'mid_price_close': c_mid})

        merged = pd.DataFrame(merged_rows)
        if merged.empty:
            continue
        # canonical strike: use the close snapshot strike for alignment
        merged['strike'] = merged['strike_close']

        # pick strikes near the underlying open by index
        strikes = np.sort(merged['strike'].dropna().unique())
        if len(strikes) == 0:
            continue
        idx = (np.abs(strikes - float(u_open_val))).argmin()
        idx_pos = int(idx)
        low = max(0, idx_pos - 5)
        high = min(len(strikes) - 1, idx_pos + 5)
        chosen_strikes = strikes[low:high+1]

        merged_near = merged[merged['strike'].isin(chosen_strikes)].copy()
        if merged_near.empty:
            continue

        for _, row in merged_near.iterrows():
            open_mid = row['mid_price_open']
            close_mid = row['mid_price_close']
            if pd.isna(open_mid) or open_mid == 0:
                continue
            opt_return = (close_mid - open_mid) / open_mid
            result_rows.append({
                'trade_date': nd,
                'strike': row['strike'],
                'underlying_open': float(u_open_val),
                'underlying_close': float(u_close_val),
                'underlying_return': underlying_return,
                'option_open_mid': open_mid,
                'option_close_mid': close_mid,
                'option_return': opt_return,
                'open_file': open_file,
                'close_file': close_file
            })

    if len(result_rows) == 0:
        print("No matching option records found to compute returns. Check your files and column names.")
        return

    res_df = pd.DataFrame(result_rows)
    # save detailed per-contract results so we can inspect option returns later
    out_details = os.path.join(os.path.abspath(data_dir), 'nvda_options_analysis_detailed.csv')
    try:
        res_df.to_csv(out_details, index=False)
        if verbose:
            print(f"Detailed per-contract results saved to {out_details}")
    except Exception:
        pass

    # compute per-date underlying return criterion depending on `direction`:
    # - 'abs' (default): |underlying_return_mean| > threshold
    # - 'up': underlying_return_mean > threshold
    # - 'down': underlying_return_mean < -threshold
    per_date = res_df.groupby('trade_date').agg(
        underlying_return_mean=('underlying_return', 'mean'),
        n_contracts=('strike', 'count')
    ).reset_index()
    if direction == 'abs':
        per_date['qualifies'] = per_date['underlying_return_mean'].abs() > float(threshold)
    elif direction == 'up':
        per_date['qualifies'] = per_date['underlying_return_mean'] > float(threshold)
    elif direction == 'down':
        per_date['qualifies'] = per_date['underlying_return_mean'] < -float(threshold)
    else:
        raise ValueError(f"Unknown direction: {direction}")

    n_dates_gt_threshold = int(per_date['qualifies'].sum())
    freq = float(n_dates_gt_threshold) / float(per_date.shape[0]) if per_date.shape[0] > 0 else 0.0

    # Filter rows where the corresponding date matched the chosen criteria
    good_dates = per_date[per_date['qualifies']].trade_date.tolist()
    res_good = res_df[res_df['trade_date'].isin(good_dates)].copy()

    overall_avg_return = res_good['option_return'].mean()
    median_return = res_good['option_return'].median()
    count_contracts = len(res_good)

    # separate up and down
    per_date['sign'] = per_date['underlying_return_mean'].apply(lambda x: 'up' if x > 0 else ('down' if x < 0 else 'flat'))
    up_dates = per_date[per_date['sign'] == 'up'].trade_date.tolist()
    down_dates = per_date[per_date['sign'] == 'down'].trade_date.tolist()
    res_up = res_df[res_df['trade_date'].isin(up_dates)].copy()
    res_down = res_df[res_df['trade_date'].isin(down_dates)].copy()

    stats = {
        'total_trade_dates': int(per_date.shape[0]),
        'dates_matching_threshold': int(n_dates_gt_threshold),
        'frequency_matching_threshold': float(freq),
        'contracts_considered': int(count_contracts),
        'avg_option_return_on_matching_dates': float(overall_avg_return) if not pd.isna(overall_avg_return) else None,
        'median_option_return_on_matching_dates': float(median_return) if not pd.isna(median_return) else None,
        'avg_option_return_up_moves': float(res_up['option_return'].mean()) if not res_up.empty else None,
        'avg_option_return_down_moves': float(res_down['option_return'].mean()) if not res_down.empty else None,
    }

    # Stats for dates where the criterion is not met (the "non-matching" days)
    bad_dates = per_date[~per_date['qualifies']].trade_date.tolist()
    res_bad = res_df[res_df['trade_date'].isin(bad_dates)].copy()
    avg_option_return_non2 = float(res_bad['option_return'].mean()) if not res_bad.empty else None
    median_option_return_non2 = float(res_bad['option_return'].median()) if not res_bad.empty else None
    count_contracts_non2 = int(len(res_bad))
    stats.update({
        'contracts_considered_non2pct': count_contracts_non2,
        'avg_option_return_on_non_gt2pct': avg_option_return_non2,
        'median_option_return_on_non_gt2pct': median_option_return_non2,
    })

    print("\n=== NVDA Calls within ±5 strikes analysis ===")
    print(f"Total trade dates with data: {stats['total_trade_dates']}")
    # readable description depending on direction
    if direction == 'abs':
        print(f"Dates with |underlying move| > {threshold*100:.2f}%: {stats['dates_matching_threshold']} ({stats['frequency_matching_threshold']*100:.2f}%)")
    elif direction == 'up':
        print(f"Dates with underlying move > {threshold*100:.2f}% (positive moves): {stats['dates_matching_threshold']} ({stats['frequency_matching_threshold']*100:.2f}%)")
    else:
        print(f"Dates with underlying move < -{threshold*100:.2f}% (negative moves): {stats['dates_matching_threshold']} ({stats['frequency_matching_threshold']*100:.2f}%)")
    print(f"Option contracts considered (on those dates): {stats['contracts_considered']}")
    print(f"Average option return on those dates: {stats['avg_option_return_on_matching_dates']}")
    print(f"Median option return on those dates: {stats['median_option_return_on_matching_dates']}")
    print(f"Average option return (up moves): {stats['avg_option_return_up_moves']}")
    print(f"Average option return (down moves): {stats['avg_option_return_down_moves']}")

    # also save CSV summary
    out_summary = os.path.join(os.path.abspath(data_dir), 'nvda_options_analysis_summary.csv')
    per_date.to_csv(out_summary, index=False)
    print(f"Per-date summary saved to {out_summary}")

    return stats


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description='Analyze NVDA options returns for underlying moves > 2%')
    parser.add_argument('--data-dir', required=True, help='Directory containing NVDA CSV option chain files')
    parser.add_argument('--verbose', action='store_true')
    parser.add_argument('--threshold', type=float, default=0.02, help='Absolute underlying move threshold (as decimal). Default 0.02 = 2%')
    parser.add_argument('--direction', choices=['abs', 'up', 'down'], default='abs', help="Direction to test: 'abs' = magnitude, 'up' = positive moves only, 'down' = negative moves only")
    args = parser.parse_args()

    analyze(args.data_dir, verbose=args.verbose, threshold=args.threshold, direction=args.direction)
