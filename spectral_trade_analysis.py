#!/usr/bin/env python3
"""
Correlate Spectral Features with Trade Outcomes
================================================
For each trade entry, compute sliding-window spectral metrics from the 
preceding N minutes of 1-sec data, then test whether these metrics 
predict trade P&L.

This is the key question: can frequency-domain features (from the LFP pipeline)
predict whether a trade will win or lose?
"""

import numpy as np
import pandas as pd
from scipy import signal as sig
from scipy import stats
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
from pathlib import Path
from datetime import datetime, timedelta
import warnings
warnings.filterwarnings('ignore')

# ── Config ────────────────────────────────────────────────────────────────
DATA_DIR = Path(__file__).parent / "1_month_data"
LOGS_DIR = Path(__file__).parent / "paper_trading_logs"
OUTPUT_DIR = Path(__file__).parent / "spectral_results"
OUTPUT_DIR.mkdir(exist_ok=True)

FS = 1.0  # 1 Hz sampling

# Lookback windows to test (seconds before trade entry)
LOOKBACK_WINDOWS = [120, 300, 600, 900, 1800]  # 2min, 5min, 10min, 15min, 30min

# Welch params for windowed analysis
NPERSEG = 60   # 1-min segments within lookback
NOVERLAP = 30  # 50% overlap

# Frequency bands
FREQ_BANDS = {
    'ultra_low':  (0.001, 0.005),
    'low':        (0.005, 0.02),
    'mid':        (0.02,  0.05),
    'high':       (0.05,  0.2),
    'ultra_high': (0.2,   0.5),
}

# Dates with paired SPY+QQQ 1-sec data and live trades
PAIRED_DATES = {
    'feb24': {'date': '2026-02-24', 'trade_file': 'trades_2026-02-24.csv'},
    'feb25': {'date': '2026-02-25', 'trade_file': 'trades_2026-02-25.csv'},
    'feb26': {'date': '2026-02-26', 'trade_file': 'trades_2026-02-26.csv'},
    'feb27': {'date': '2026-02-27', 'trade_file': 'trades_2026-02-27.csv'},
}


# ── Data Loading ──────────────────────────────────────────────────────────

def load_1sec_prices(symbol: str, date_key: str) -> pd.Series:
    """Load 1-sec close prices with datetime index (Eastern Time)."""
    fname = f"{symbol.lower()}_1sec_{date_key}.csv"
    fpath = DATA_DIR / fname
    if not fpath.exists():
        return None
    df = pd.read_csv(fpath, parse_dates=['Datetime'])
    df = df.set_index('Datetime').sort_index()
    return df['Close']


def load_trades(trade_file: str) -> pd.DataFrame:
    """Load trade CSV. entry_time is HH:MM:SS Pacific Time."""
    fpath = LOGS_DIR / trade_file
    if not fpath.exists():
        return None
    df = pd.read_csv(fpath)
    return df


def pt_to_et_seconds(pt_time_str: str) -> int:
    """
    Convert Pacific Time HH:MM:SS to seconds from ET market open (09:30 ET).
    PT + 3h = ET.
    """
    parts = pt_time_str.strip().split(':')
    pt_hour = int(parts[0])
    pt_min = int(parts[1])
    pt_sec = int(parts[2]) if len(parts) > 2 else 0
    
    et_hour = pt_hour + 3
    et_total_sec = et_hour * 3600 + pt_min * 60 + pt_sec
    
    # Seconds from market open (09:30 ET = 34200 sec from midnight)
    market_open_sec = 9 * 3600 + 30 * 60  # 34200
    return et_total_sec - market_open_sec


def get_lookback_slice(prices: pd.Series, date_str: str, 
                       entry_sec_from_open: int, lookback_sec: int) -> np.ndarray:
    """
    Extract lookback_sec of price data ending at entry time.
    Returns close prices as numpy array.
    """
    # Build the target ET datetime
    base_date = pd.Timestamp(date_str)
    market_open = base_date.replace(hour=9, minute=30, second=0)
    entry_time = market_open + pd.Timedelta(seconds=entry_sec_from_open)
    start_time = entry_time - pd.Timedelta(seconds=lookback_sec)
    
    # Localize to ET if needed
    if prices.index.tz is not None:
        import pytz
        et = pytz.timezone('US/Eastern')
        entry_time = et.localize(entry_time)
        start_time = et.localize(start_time)
    
    mask = (prices.index >= start_time) & (prices.index < entry_time)
    chunk = prices.loc[mask]
    
    if len(chunk) < 30:  # Need minimum data
        return None
    
    return chunk.values


# ── Spectral Feature Extraction ──────────────────────────────────────────

def extract_spectral_features(spy_prices: np.ndarray, qqq_prices: np.ndarray = None,
                              prefix: str = '') -> dict:
    """
    Extract all spectral features from a lookback window of prices.
    
    Returns dict of features:
      - beta: 1/f exponent
      - r2_fit: quality of 1/f fit
      - band_power_*: power in each frequency band (% of total)
      - return_std: volatility of log returns
      - coherence_*: SPY-QQQ coherence by band (if QQQ provided)
      - mean_coherence: overall coherence
    """
    features = {}
    
    # SPY log returns
    spy_ret = np.diff(np.log(spy_prices))
    spy_ret = spy_ret[np.isfinite(spy_ret)]
    
    if len(spy_ret) < NPERSEG:
        return None
    
    # PSD
    nperseg = min(NPERSEG, len(spy_ret) // 2)
    noverlap = nperseg // 2
    freqs, psd = sig.welch(spy_ret, fs=FS, nperseg=nperseg, noverlap=noverlap,
                           window='hann', detrend='linear')
    
    # 1/f fit
    fit_mask = (freqs >= 0.005) & (freqs <= 0.3) & (psd > 0) & (freqs > 0)
    if fit_mask.sum() >= 5:
        log_f = np.log10(freqs[fit_mask])
        log_p = np.log10(psd[fit_mask])
        slope, intercept, r_value, _, _ = stats.linregress(log_f, log_p)
        features[f'{prefix}beta'] = -slope
        features[f'{prefix}r2_fit'] = r_value**2
    else:
        features[f'{prefix}beta'] = np.nan
        features[f'{prefix}r2_fit'] = np.nan
    
    # Band powers
    trapz_fn = getattr(np, 'trapezoid', getattr(np, 'trapz', None))
    total_pwr = trapz_fn(psd[freqs > 0], freqs[freqs > 0]) if (freqs > 0).sum() > 0 else 1
    for bname, (flo, fhi) in FREQ_BANDS.items():
        mask = (freqs >= flo) & (freqs <= fhi)
        bp = trapz_fn(psd[mask], freqs[mask]) if mask.sum() > 0 else 0
        features[f'{prefix}pwr_{bname}'] = bp / total_pwr * 100 if total_pwr > 0 else 0
    
    # Volatility
    features[f'{prefix}return_std'] = np.std(spy_ret) * 1e4  # basis points
    
    # Autocorrelation at lag-1 (quick mean-reversion test)
    if len(spy_ret) > 2:
        features[f'{prefix}autocorr_1'] = np.corrcoef(spy_ret[:-1], spy_ret[1:])[0, 1]
    
    # Coherence with QQQ
    if qqq_prices is not None:
        qqq_ret = np.diff(np.log(qqq_prices))
        qqq_ret = qqq_ret[np.isfinite(qqq_ret)]
        min_len = min(len(spy_ret), len(qqq_ret))
        
        if min_len >= nperseg:
            sr = spy_ret[:min_len]
            qr = qqq_ret[:min_len]
            
            freqs_c, coh = sig.coherence(sr, qr, fs=FS, nperseg=nperseg,
                                         noverlap=noverlap, window='hann')
            
            pos_mask = (freqs_c > 0.001) & (freqs_c < 0.3)
            features[f'{prefix}coh_mean'] = np.mean(coh[pos_mask]) if pos_mask.sum() > 0 else np.nan
            
            for bname, (flo, fhi) in FREQ_BANDS.items():
                mask = (freqs_c >= flo) & (freqs_c <= fhi)
                features[f'{prefix}coh_{bname}'] = np.mean(coh[mask]) if mask.sum() > 0 else np.nan
            
            # Pearson correlation in time domain for comparison
            features[f'{prefix}pearson_r'] = np.corrcoef(sr, qr)[0, 1]
    
    return features


# ── Main Analysis ─────────────────────────────────────────────────────────

def analyze_all_trades():
    """
    For each trade on each day, extract spectral features from the lookback window
    preceding the entry, and correlate with trade P&L.
    """
    all_rows = []
    
    for date_key, info in PAIRED_DATES.items():
        date_str = info['date']
        trade_file = info['trade_file']
        
        print(f"\n  {date_str} ({date_key}):")
        
        # Load data
        spy_prices = load_1sec_prices('spy', date_key)
        qqq_prices = load_1sec_prices('qqq', date_key)
        trades = load_trades(trade_file)
        
        if spy_prices is None:
            print(f"    No SPY 1-sec data")
            continue
        if trades is None or len(trades) == 0:
            print(f"    No trade data")
            continue
        
        print(f"    {len(trades)} trades, SPY: {len(spy_prices)} bars" + 
              (f", QQQ: {len(qqq_prices)} bars" if qqq_prices is not None else ""))
        
        # Process each trade
        for idx, trade in trades.iterrows():
            entry_time = str(trade['entry_time']).strip()
            entry_sec = pt_to_et_seconds(entry_time)
            
            # Skip trades before 10:00 ET (30 min from open) - not enough lookback
            if entry_sec < 1800:
                continue
            
            row = {
                'date': date_str,
                'date_key': date_key,
                'entry_time_pt': entry_time,
                'entry_sec_from_open': entry_sec,
                'direction': trade.get('direction', ''),
                'net_pnl': trade['net_pnl'],
                'pnl_pct': trade['pnl_pct'],
                'signal_strength': trade.get('signal_strength', np.nan),
                'exit_reason': trade.get('exit_reason', ''),
                'win': 1 if trade['net_pnl'] > 0 else 0,
            }
            
            # Extract features at multiple lookback windows
            for lookback in LOOKBACK_WINDOWS:
                if entry_sec < lookback:
                    continue
                
                spy_chunk = get_lookback_slice(spy_prices, date_str, entry_sec, lookback)
                qqq_chunk = None
                if qqq_prices is not None:
                    qqq_chunk = get_lookback_slice(qqq_prices, date_str, entry_sec, lookback)
                
                if spy_chunk is None:
                    continue
                
                prefix = f'lb{lookback}_'
                features = extract_spectral_features(spy_chunk, qqq_chunk, prefix=prefix)
                if features:
                    row.update(features)
            
            all_rows.append(row)
    
    return pd.DataFrame(all_rows)


def correlation_analysis(df: pd.DataFrame):
    """Compute correlations between spectral features and trade outcomes."""
    print("\n\n" + "=" * 70)
    print("  CORRELATION: Spectral Features vs Trade P&L")
    print("=" * 70)
    
    # Get all spectral feature columns
    feature_cols = [c for c in df.columns if any(c.startswith(f'lb{lb}_') for lb in LOOKBACK_WINDOWS)]
    
    # Correlations with net_pnl and win rate
    results = []
    for col in feature_cols:
        valid = df[[col, 'net_pnl', 'win']].dropna()
        if len(valid) < 10:
            continue
        
        r_pnl, p_pnl = stats.pearsonr(valid[col], valid['net_pnl'])
        r_win, p_win = stats.pearsonr(valid[col], valid['win'])
        
        results.append({
            'feature': col,
            'r_pnl': r_pnl,
            'p_pnl': p_pnl,
            'r_win': r_win,
            'p_win': p_win,
            'n': len(valid),
        })
    
    results_df = pd.DataFrame(results)
    
    # Sort by absolute correlation with P&L
    results_df['abs_r_pnl'] = results_df['r_pnl'].abs()
    results_df = results_df.sort_values('abs_r_pnl', ascending=False)
    
    print("\n  Top 20 Features by |correlation with net P&L|:")
    print(f"  {'Feature':<35s} {'r(PnL)':>8s} {'p-val':>8s} {'r(Win)':>8s} {'p-val':>8s} {'N':>5s}")
    print("  " + "-" * 70)
    for _, row in results_df.head(20).iterrows():
        sig_pnl = "*" if row['p_pnl'] < 0.05 else " "
        sig_win = "*" if row['p_win'] < 0.05 else " "
        print(f"  {row['feature']:<35s} {row['r_pnl']:>+7.4f}{sig_pnl} {row['p_pnl']:>7.4f} "
              f"{row['r_win']:>+7.4f}{sig_win} {row['p_win']:>7.4f} {int(row['n']):>5d}")
    
    # Significant features only
    sig_features = results_df[results_df['p_pnl'] < 0.05]
    print(f"\n  Features with p < 0.05 for P&L correlation: {len(sig_features)}")
    if len(sig_features) > 0:
        for _, row in sig_features.iterrows():
            direction = "↑" if row['r_pnl'] > 0 else "↓"
            print(f"    {direction} {row['feature']}: r={row['r_pnl']:+.4f}, p={row['p_pnl']:.4f}")
    
    return results_df


def bucket_analysis(df: pd.DataFrame):
    """Bucket trades by coherence level and compare outcomes."""
    print("\n\n" + "=" * 70)
    print("  BUCKET ANALYSIS: Coherence Levels vs Trade Performance")
    print("=" * 70)
    
    # Use 5-min lookback coherence as the primary feature
    coh_col = 'lb300_coh_mean'
    if coh_col not in df.columns:
        print("  No coherence data available")
        return
    
    valid = df[[coh_col, 'net_pnl', 'win', 'pnl_pct']].dropna()
    if len(valid) < 20:
        print(f"  Only {len(valid)} trades with coherence data")
        return
    
    # Quartile buckets
    valid['coh_bucket'] = pd.qcut(valid[coh_col], q=4, labels=['Q1_low', 'Q2', 'Q3', 'Q4_high'])
    
    print(f"\n  Coherence Quartile Analysis (5-min lookback, {len(valid)} trades):")
    print(f"  {'Bucket':<12s} {'N':>5s} {'Win%':>7s} {'Avg PnL':>10s} {'Tot PnL':>10s} {'Avg Coh':>8s}")
    print("  " + "-" * 55)
    
    for bucket in ['Q1_low', 'Q2', 'Q3', 'Q4_high']:
        b = valid[valid['coh_bucket'] == bucket]
        if len(b) == 0:
            continue
        wr = b['win'].mean() * 100
        avg_pnl = b['net_pnl'].mean()
        tot_pnl = b['net_pnl'].sum()
        avg_coh = b[coh_col].mean()
        print(f"  {bucket:<12s} {len(b):>5d} {wr:>6.1f}% ${avg_pnl:>+8.2f} ${tot_pnl:>+8.2f} {avg_coh:>7.3f}")
    
    # Also bucket by beta
    beta_col = 'lb300_beta'
    if beta_col in df.columns:
        valid2 = df[[beta_col, 'net_pnl', 'win']].dropna()
        if len(valid2) >= 20:
            valid2['beta_bucket'] = pd.qcut(valid2[beta_col], q=4, 
                                           labels=['Q1_low_β', 'Q2', 'Q3', 'Q4_high_β'])
            
            print(f"\n  β (1/f exponent) Quartile Analysis (5-min lookback, {len(valid2)} trades):")
            print(f"  {'Bucket':<12s} {'N':>5s} {'Win%':>7s} {'Avg PnL':>10s} {'Tot PnL':>10s} {'Avg β':>8s}")
            print("  " + "-" * 55)
            
            for bucket in ['Q1_low_β', 'Q2', 'Q3', 'Q4_high_β']:
                b = valid2[valid2['beta_bucket'] == bucket]
                if len(b) == 0:
                    continue
                wr = b['win'].mean() * 100
                avg_pnl = b['net_pnl'].mean()
                tot_pnl = b['net_pnl'].sum()
                avg_beta = b[beta_col].mean()
                print(f"  {bucket:<12s} {len(b):>5d} {wr:>6.1f}% ${avg_pnl:>+8.2f} ${tot_pnl:>+8.2f} {avg_beta:>+7.3f}")
    
    # Volatility buckets
    vol_col = 'lb300_return_std'
    if vol_col in df.columns:
        valid3 = df[[vol_col, 'net_pnl', 'win']].dropna()
        if len(valid3) >= 20:
            valid3['vol_bucket'] = pd.qcut(valid3[vol_col], q=4,
                                          labels=['Q1_calm', 'Q2', 'Q3', 'Q4_volatile'])
            
            print(f"\n  Volatility Quartile Analysis (5-min lookback, {len(valid3)} trades):")
            print(f"  {'Bucket':<12s} {'N':>5s} {'Win%':>7s} {'Avg PnL':>10s} {'Tot PnL':>10s} {'σ (bp)':>8s}")
            print("  " + "-" * 55)
            
            for bucket in ['Q1_calm', 'Q2', 'Q3', 'Q4_volatile']:
                b = valid3[valid3['vol_bucket'] == bucket]
                if len(b) == 0:
                    continue
                wr = b['win'].mean() * 100
                avg_pnl = b['net_pnl'].mean()
                tot_pnl = b['net_pnl'].sum()
                avg_vol = b[vol_col].mean()
                print(f"  {bucket:<12s} {len(b):>5d} {wr:>6.1f}% ${avg_pnl:>+8.2f} ${tot_pnl:>+8.2f} {avg_vol:>7.2f}")


def plot_feature_scatter(df: pd.DataFrame):
    """Scatter plots of key spectral features vs P&L."""
    features_to_plot = [
        ('lb300_coh_mean', 'Mean Coherence (5min LB)'),
        ('lb300_beta', 'β Exponent (5min LB)'),
        ('lb300_return_std', 'Volatility σ (5min LB)'),
        ('lb300_autocorr_1', 'Autocorr lag-1 (5min LB)'),
        ('lb600_coh_mean', 'Mean Coherence (10min LB)'),
        ('lb600_beta', 'β Exponent (10min LB)'),
    ]
    
    available = [(col, label) for col, label in features_to_plot if col in df.columns]
    if not available:
        return
    
    n_plots = len(available)
    fig, axes = plt.subplots(2, 3, figsize=(16, 10))
    fig.suptitle('Spectral Features vs Trade P&L', fontsize=14, fontweight='bold')
    axes = axes.flatten()
    
    for i, (col, label) in enumerate(available):
        if i >= 6:
            break
        ax = axes[i]
        valid = df[[col, 'net_pnl', 'win']].dropna()
        
        wins = valid[valid['win'] == 1]
        losses = valid[valid['win'] == 0]
        
        ax.scatter(losses[col], losses['net_pnl'], s=15, alpha=0.5, color='red', label='Loss')
        ax.scatter(wins[col], wins['net_pnl'], s=15, alpha=0.5, color='green', label='Win')
        
        # Regression line
        if len(valid) > 5:
            z = np.polyfit(valid[col], valid['net_pnl'], 1)
            p = np.poly1d(z)
            x_line = np.linspace(valid[col].min(), valid[col].max(), 100)
            ax.plot(x_line, p(x_line), '--', color='blue', linewidth=1.5)
            r, pval = stats.pearsonr(valid[col], valid['net_pnl'])
            ax.set_title(f'{label}\nr={r:.3f}, p={pval:.3f}', fontsize=10)
        else:
            ax.set_title(label, fontsize=10)
        
        ax.set_xlabel(col.split('_', 1)[1] if '_' in col else col)
        ax.set_ylabel('Net P&L ($)')
        ax.axhline(0, color='gray', linewidth=0.5)
        ax.legend(fontsize=8)
    
    # Hide unused axes
    for j in range(len(available), 6):
        axes[j].set_visible(False)
    
    plt.tight_layout()
    outfile = OUTPUT_DIR / 'spectral_vs_pnl_scatter.png'
    plt.savefig(outfile, dpi=150, bbox_inches='tight')
    plt.close()
    print(f"\n  Saved: {outfile}")


def plot_coherence_over_day(df: pd.DataFrame):
    """Plot how coherence changes throughout the day, with trade overlay."""
    fig, axes = plt.subplots(2, 2, figsize=(16, 10))
    fig.suptitle('Intraday Coherence with Trade Overlay', fontsize=14, fontweight='bold')
    axes = axes.flatten()
    
    for i, (date_key, info) in enumerate(PAIRED_DATES.items()):
        if i >= 4:
            break
        ax = axes[i]
        day_trades = df[df['date_key'] == date_key].copy()
        
        if len(day_trades) == 0 or 'lb300_coh_mean' not in day_trades.columns:
            ax.text(0.5, 0.5, f'No data for {date_key}', transform=ax.transAxes, ha='center')
            continue
        
        valid = day_trades.dropna(subset=['lb300_coh_mean'])
        
        # Convert entry_sec_from_open to hours
        hours = valid['entry_sec_from_open'] / 3600
        
        # Color by win/loss
        wins = valid[valid['win'] == 1]
        losses = valid[valid['win'] == 0]
        
        ax.scatter(losses['entry_sec_from_open'] / 3600, losses['lb300_coh_mean'], 
                  s=30, color='red', alpha=0.6, marker='v', label='Loss')
        ax.scatter(wins['entry_sec_from_open'] / 3600, wins['lb300_coh_mean'],
                  s=30, color='green', alpha=0.6, marker='^', label='Win')
        
        # Trend line
        if len(valid) > 3:
            z = np.polyfit(hours, valid['lb300_coh_mean'], 2)
            p = np.poly1d(z)
            x_smooth = np.linspace(hours.min(), hours.max(), 100)
            ax.plot(x_smooth, p(x_smooth), '--', color='blue', linewidth=1.5, alpha=0.7)
        
        ax.set_xlabel('Hours from Market Open (ET)')
        ax.set_ylabel('5-min Lookback Coherence')
        ax.set_title(f'{info["date"]} ({len(valid)} trades)')
        ax.set_ylim(0, 1)
        ax.legend(fontsize=8)
        ax.grid(True, alpha=0.3)
    
    plt.tight_layout()
    outfile = OUTPUT_DIR / 'intraday_coherence_trades.png'
    plt.savefig(outfile, dpi=150, bbox_inches='tight')
    plt.close()
    print(f"  Saved: {outfile}")


# ── Main ─────────────────────────────────────────────────────────────────

def main():
    print("=" * 70)
    print("  SPECTRAL TRADE ANALYSIS — Frequency Features vs P&L")
    print("=" * 70)
    
    # Extract features for all trades
    print("\nExtracting spectral features per trade...")
    df = analyze_all_trades()
    
    if len(df) == 0:
        print("No trades with spectral data!")
        return
    
    print(f"\n  Total trades with spectral features: {len(df)}")
    print(f"  Dates: {df['date'].unique()}")
    print(f"  Win rate: {df['win'].mean()*100:.1f}%")
    print(f"  Total P&L: ${df['net_pnl'].sum():,.2f}")
    
    # Save raw data
    csv_path = OUTPUT_DIR / 'trades_with_spectral.csv'
    df.to_csv(csv_path, index=False)
    print(f"  Saved trade-level data: {csv_path}")
    
    # Correlation analysis
    results_df = correlation_analysis(df)
    results_df.to_csv(OUTPUT_DIR / 'spectral_correlations.csv', index=False)
    
    # Bucket analysis
    bucket_analysis(df)
    
    # Plots
    print("\n\nGenerating plots...")
    plot_feature_scatter(df)
    plot_coherence_over_day(df)
    
    print(f"\n\nAll outputs in: {OUTPUT_DIR}/")
    print("Done!")


if __name__ == "__main__":
    main()
