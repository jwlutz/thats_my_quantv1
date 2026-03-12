#!/usr/bin/env python3
"""
Spectral Analysis of Intraday Market Data
==========================================
Applying neuroscience LFP analysis techniques to financial time series:
  - Power Spectral Density (PSD) via Welch's method
  - Cross-spectral density (CSD) between SPY and QQQ
  - Magnitude-squared coherence (like cross-channel LFP coherence)
  - Time-varying coherence via sliding-window Welch
  - 1/f power law fitting and deviation detection

Analogy to LFP pipeline:
  Single electrode LFP  →  Single stock's log-return series
  Multi-electrode array  →  Basket of correlated stocks (SPY, QQQ, sector ETFs)
  Low-freq oscillations  →  Intraday momentum / reversion cycles
  Cross-channel coherence →  Stock correlation in frequency domain
  PSD peaks              →  Meaningful market oscillation frequencies
"""

import numpy as np
import pandas as pd
from scipy import signal as sig
from scipy import stats
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
import matplotlib.gridspec as gridspec
from pathlib import Path
import warnings
warnings.filterwarnings('ignore')

# ── Config ────────────────────────────────────────────────────────────────
DATA_DIR = Path(__file__).parent / "1_month_data"
OUTPUT_DIR = Path(__file__).parent / "spectral_results"
OUTPUT_DIR.mkdir(exist_ok=True)

# Sampling: 1-sec bars → fs = 1 Hz
FS = 1.0  # 1 sample per second

# Welch parameters (analogous to LFP PSD settings)
# nperseg = 300 → 5-minute windows (like epoch length in EEG)
# noverlap = 150 → 50% overlap
NPERSEG = 300
NOVERLAP = 150

# Sliding window for time-varying analysis
# 600 sec = 10-minute sliding window (like short-time Fourier transform)
SLIDE_WINDOW = 600
SLIDE_STEP = 60  # 1-minute step

# Frequency bands of interest (in Hz = cycles/second)
# At 1 Hz sampling, Nyquist = 0.5 Hz
FREQ_BANDS = {
    'ultra_low':  (0.001, 0.005),  # 200–1000 sec cycles (3-17 min)
    'low':        (0.005, 0.02),   # 50–200 sec cycles (1-3 min)
    'mid':        (0.02,  0.05),   # 20–50 sec cycles
    'high':       (0.05,  0.2),    # 5–20 sec cycles
    'ultra_high': (0.2,   0.5),    # 2–5 sec cycles (near Nyquist)
}

# Trading dates with both SPY and QQQ 1-sec data
# (Feb 19 excluded — no SPY 1-sec, only yfinance 1-min)
TRADING_DATES = {
    'feb24': '2026-02-24',
    'feb25': '2026-02-25',
    'feb26': '2026-02-26',
    'feb27': '2026-02-27',
}

# Additional SPY-only dates (for PSD without coherence)
SPY_ONLY_DATES = {
    'feb03': '2026-02-03',
    'feb04': '2026-02-04',
    'feb05': '2026-02-05',
    'feb06': '2026-02-06',
    'feb09': '2026-02-09',
    'feb10': '2026-02-10',
    'feb11': '2026-02-11',
    'feb12': '2026-02-12',
    'feb17': '2026-02-17',
}


# ── Data Loading ──────────────────────────────────────────────────────────

def load_1sec_data(symbol: str, date_key: str) -> pd.Series:
    """Load 1-sec close prices, return as pandas Series with datetime index."""
    fname = f"{symbol.lower()}_1sec_{date_key}.csv"
    fpath = DATA_DIR / fname
    if not fpath.exists():
        return None
    
    df = pd.read_csv(fpath, parse_dates=['Datetime'])
    df = df.set_index('Datetime').sort_index()
    return df['Close']


def compute_log_returns(prices: pd.Series) -> np.ndarray:
    """
    Compute log returns: r_t = ln(P_t / P_{t-1})
    Analogous to demeaning an LFP signal — removes the DC offset (price level)
    and gives us the fluctuation signal.
    """
    log_ret = np.diff(np.log(prices.values))
    # Remove any NaN/inf
    log_ret = log_ret[np.isfinite(log_ret)]
    return log_ret


def align_series(s1: pd.Series, s2: pd.Series) -> tuple:
    """Align two time series on their common datetime index."""
    common = s1.index.intersection(s2.index)
    return s1.loc[common], s2.loc[common]


# ── Spectral Analysis Functions ──────────────────────────────────────────

def compute_psd(returns: np.ndarray, fs=FS, nperseg=NPERSEG, noverlap=NOVERLAP):
    """
    Power Spectral Density via Welch's method.
    Identical to how you'd compute PSD for an LFP trace.
    
    Returns: freqs, psd
    """
    freqs, psd = sig.welch(returns, fs=fs, nperseg=nperseg, noverlap=noverlap,
                           window='hann', detrend='linear')
    return freqs, psd


def compute_coherence(x: np.ndarray, y: np.ndarray, fs=FS, 
                      nperseg=NPERSEG, noverlap=NOVERLAP):
    """
    Magnitude-squared coherence between two return series.
    Exactly like cross-channel coherence in multi-electrode LFP analysis.
    
    Cxy(f) = |Pxy(f)|² / (Pxx(f) * Pyy(f))
    
    Values range [0, 1]:
      0 = no linear relationship at frequency f
      1 = perfect linear relationship at frequency f
    """
    freqs, coh = sig.coherence(x, y, fs=fs, nperseg=nperseg, noverlap=noverlap,
                               window='hann')
    return freqs, coh


def compute_cross_psd(x: np.ndarray, y: np.ndarray, fs=FS,
                      nperseg=NPERSEG, noverlap=NOVERLAP):
    """
    Cross-spectral density between two return series.
    Phase of CSD tells us lead/lag relationship at each frequency.
    """
    freqs, csd = sig.csd(x, y, fs=fs, nperseg=nperseg, noverlap=noverlap,
                         window='hann', detrend='linear')
    return freqs, csd


def fit_power_law(freqs: np.ndarray, psd: np.ndarray, fmin=0.005, fmax=0.3):
    """
    Fit 1/f^β power law to PSD (like fitting 1/f noise in LFPs).
    
    In LFPs, β ≈ 1-2 is typical.
    In financial data, β ≈ 0 would be white noise (efficient market),
    β > 0 indicates persistence/memory.
    
    Returns: beta (exponent), r_squared, residuals
    """
    mask = (freqs >= fmin) & (freqs <= fmax) & (psd > 0) & (freqs > 0)
    if mask.sum() < 5:
        return np.nan, np.nan, np.array([])
    
    log_f = np.log10(freqs[mask])
    log_p = np.log10(psd[mask])
    
    slope, intercept, r_value, p_value, std_err = stats.linregress(log_f, log_p)
    
    fitted = slope * log_f + intercept
    residuals = log_p - fitted
    
    return -slope, r_value**2, residuals  # beta = -slope (PSD ~ 1/f^beta)


def band_power(freqs: np.ndarray, psd: np.ndarray, band: tuple) -> float:
    """Compute total power in a frequency band (like theta/alpha/beta band power)."""
    mask = (freqs >= band[0]) & (freqs <= band[1])
    if mask.sum() == 0:
        return 0.0
    # np.trapz was removed in numpy 2.0+, use np.trapezoid
    trapz_fn = getattr(np, 'trapezoid', getattr(np, 'trapz', None))
    return trapz_fn(psd[mask], freqs[mask])


def sliding_window_coherence(x: np.ndarray, y: np.ndarray, 
                             window_size=SLIDE_WINDOW, step=SLIDE_STEP,
                             fs=FS) -> tuple:
    """
    Time-varying coherence using sliding windows.
    Like a spectrogram but for coherence — shows how cross-asset coupling
    changes throughout the trading day.
    
    Returns: times (center of windows), freqs, coherence_matrix
    """
    n = min(len(x), len(y))
    times = []
    coh_matrix = []
    
    # Use smaller segments for windowed analysis
    win_nperseg = min(120, window_size // 3)  # 2-min segments within 10-min window
    win_noverlap = win_nperseg // 2
    
    for start in range(0, n - window_size, step):
        end = start + window_size
        wx = x[start:end]
        wy = y[start:end]
        
        freqs, coh = sig.coherence(wx, wy, fs=fs, nperseg=win_nperseg,
                                   noverlap=win_noverlap, window='hann')
        times.append((start + end) / 2 / 3600)  # Convert to hours from market open
        coh_matrix.append(coh)
    
    return np.array(times), freqs, np.array(coh_matrix)


# ── Visualization ────────────────────────────────────────────────────────

def plot_single_day_psd(date_key: str, date_str: str):
    """Full PSD analysis for SPY on a single day."""
    spy_prices = load_1sec_data('spy', date_key)
    if spy_prices is None:
        print(f"  No SPY data for {date_key}")
        return None
    
    spy_returns = compute_log_returns(spy_prices)
    freqs, psd = compute_psd(spy_returns)
    beta, r2, residuals = fit_power_law(freqs, psd)
    
    fig, axes = plt.subplots(2, 2, figsize=(14, 10))
    fig.suptitle(f'SPY Spectral Analysis — {date_str}', fontsize=14, fontweight='bold')
    
    # 1) Log-return time series
    ax = axes[0, 0]
    t_sec = np.arange(len(spy_returns))
    ax.plot(t_sec / 3600, spy_returns, linewidth=0.3, alpha=0.7, color='steelblue')
    ax.set_xlabel('Hours from Market Open')
    ax.set_ylabel('Log Return')
    ax.set_title('1-Second Log Returns (the "LFP signal")')
    ax.axhline(0, color='gray', linewidth=0.5)
    
    # 2) PSD with 1/f fit
    ax = axes[0, 1]
    pos_mask = (freqs > 0) & (psd > 0)
    ax.loglog(freqs[pos_mask], psd[pos_mask], linewidth=1.0, color='steelblue', 
              label='Welch PSD')
    
    # Overlay 1/f^beta fit
    fit_mask = (freqs >= 0.005) & (freqs <= 0.3) & (freqs > 0)
    if fit_mask.sum() > 0:
        fitted_psd = 10**(np.log10(psd[fit_mask][0]) + 
                          (-beta) * (np.log10(freqs[fit_mask]) - np.log10(freqs[fit_mask][0])))
        ax.loglog(freqs[fit_mask], fitted_psd, '--', color='red', linewidth=1.5,
                  label=f'1/f^{beta:.2f} fit (R²={r2:.3f})')
    
    ax.set_xlabel('Frequency (Hz)')
    ax.set_ylabel('PSD (log-return²/Hz)')
    ax.set_title('Power Spectral Density')
    ax.legend(fontsize=9)
    ax.grid(True, alpha=0.3)
    
    # 3) Band powers
    ax = axes[1, 0]
    band_names = list(FREQ_BANDS.keys())
    band_powers = [band_power(freqs, psd, FREQ_BANDS[b]) for b in band_names]
    total = sum(band_powers)
    band_pcts = [bp / total * 100 if total > 0 else 0 for bp in band_powers]
    
    colors = ['#1f77b4', '#ff7f0e', '#2ca02c', '#d62728', '#9467bd']
    bars = ax.bar(range(len(band_names)), band_pcts, color=colors)
    ax.set_xticks(range(len(band_names)))
    ax.set_xticklabels([f"{b}\n({FREQ_BANDS[b][0]}-{FREQ_BANDS[b][1]} Hz)" 
                        for b in band_names], fontsize=7)
    ax.set_ylabel('% of Total Power')
    ax.set_title('Frequency Band Power Distribution')
    for bar, pct in zip(bars, band_pcts):
        ax.text(bar.get_x() + bar.get_width()/2, bar.get_height() + 0.5,
                f'{pct:.1f}%', ha='center', fontsize=8)
    
    # 4) PSD residuals from 1/f fit (deviations = potential oscillations)
    ax = axes[1, 1]
    if len(residuals) > 0:
        fit_freqs = freqs[(freqs >= 0.005) & (freqs <= 0.3) & (freqs > 0)]
        periods = 1.0 / fit_freqs / 60  # Convert to minutes
        ax.plot(periods, residuals, 'o-', markersize=3, color='steelblue')
        ax.axhline(0, color='red', linewidth=1, linestyle='--', label='1/f baseline')
        ax.set_xlabel('Period (minutes)')
        ax.set_ylabel('Residual (log10 PSD)')
        ax.set_title('Deviations from 1/f — Potential Oscillations')
        ax.invert_xaxis()
        ax.legend(fontsize=9)
        ax.grid(True, alpha=0.3)
        
        # Annotate largest positive residual (strongest oscillation peak)
        max_idx = np.argmax(residuals)
        ax.annotate(f'{periods[max_idx]:.1f} min', 
                   xy=(periods[max_idx], residuals[max_idx]),
                   xytext=(10, 10), textcoords='offset points',
                   fontsize=8, color='red',
                   arrowprops=dict(arrowstyle='->', color='red'))
    
    plt.tight_layout()
    outfile = OUTPUT_DIR / f'psd_spy_{date_key}.png'
    plt.savefig(outfile, dpi=150, bbox_inches='tight')
    plt.close()
    print(f"  Saved: {outfile.name}")
    
    return {'date': date_str, 'beta': beta, 'r2': r2, 
            'band_powers': dict(zip(band_names, band_pcts))}


def plot_coherence_analysis(date_key: str, date_str: str):
    """Cross-spectral / coherence analysis between SPY and QQQ."""
    spy_prices = load_1sec_data('spy', date_key)
    qqq_prices = load_1sec_data('qqq', date_key)
    
    if spy_prices is None or qqq_prices is None:
        print(f"  No paired SPY/QQQ data for {date_key}")
        return None
    
    # Align on common timestamps
    spy_prices, qqq_prices = align_series(spy_prices, qqq_prices)
    if len(spy_prices) < NPERSEG * 2:
        print(f"  Insufficient overlapping data for {date_key}")
        return None
    
    spy_ret = compute_log_returns(spy_prices)
    qqq_ret = compute_log_returns(qqq_prices)
    
    # Ensure same length
    min_len = min(len(spy_ret), len(qqq_ret))
    spy_ret = spy_ret[:min_len]
    qqq_ret = qqq_ret[:min_len]
    
    # Compute spectra
    freqs_spy, psd_spy = compute_psd(spy_ret)
    freqs_qqq, psd_qqq = compute_psd(qqq_ret)
    freqs_coh, coh = compute_coherence(spy_ret, qqq_ret)
    freqs_csd, csd = compute_cross_psd(spy_ret, qqq_ret)
    
    # Time-varying coherence
    times, tv_freqs, tv_coh = sliding_window_coherence(spy_ret, qqq_ret)
    
    fig = plt.figure(figsize=(16, 12))
    gs = gridspec.GridSpec(3, 2, figure=fig, hspace=0.35, wspace=0.3)
    fig.suptitle(f'SPY–QQQ Cross-Spectral Analysis — {date_str}', 
                 fontsize=14, fontweight='bold')
    
    # 1) Overlaid PSDs
    ax = fig.add_subplot(gs[0, 0])
    pos_s = (freqs_spy > 0) & (psd_spy > 0)
    pos_q = (freqs_qqq > 0) & (psd_qqq > 0)
    ax.loglog(freqs_spy[pos_s], psd_spy[pos_s], linewidth=1.0, label='SPY', color='steelblue')
    ax.loglog(freqs_qqq[pos_q], psd_qqq[pos_q], linewidth=1.0, label='QQQ', color='darkorange')
    ax.set_xlabel('Frequency (Hz)')
    ax.set_ylabel('PSD')
    ax.set_title('Individual PSDs')
    ax.legend()
    ax.grid(True, alpha=0.3)
    
    # 2) Coherence
    ax = fig.add_subplot(gs[0, 1])
    ax.plot(freqs_coh, coh, linewidth=1.0, color='darkgreen')
    ax.fill_between(freqs_coh, coh, alpha=0.3, color='green')
    ax.set_xlabel('Frequency (Hz)')
    ax.set_ylabel('Coherence')
    ax.set_title('Magnitude-Squared Coherence (SPY↔QQQ)')
    ax.set_ylim(0, 1)
    ax.axhline(0.5, color='red', linewidth=0.8, linestyle='--', alpha=0.5, label='0.5 threshold')
    ax.grid(True, alpha=0.3)
    ax.legend(fontsize=9)
    
    # Compute mean coherence per band
    band_cohs = {}
    for bname, (flo, fhi) in FREQ_BANDS.items():
        mask = (freqs_coh >= flo) & (freqs_coh <= fhi)
        if mask.sum() > 0:
            band_cohs[bname] = np.mean(coh[mask])
        else:
            band_cohs[bname] = 0.0
    
    # 3) Cross-PSD phase
    ax = fig.add_subplot(gs[1, 0])
    phase = np.angle(csd, deg=True)
    pos_csd = freqs_csd > 0
    ax.plot(freqs_csd[pos_csd], phase[pos_csd], '.', markersize=2, alpha=0.5, color='purple')
    ax.set_xlabel('Frequency (Hz)')
    ax.set_ylabel('Phase (degrees)')
    ax.set_title('Cross-PSD Phase (lead/lag at each freq)')
    ax.axhline(0, color='gray', linewidth=0.5)
    ax.set_ylim(-180, 180)
    ax.grid(True, alpha=0.3)
    
    # 4) Band coherence bar chart
    ax = fig.add_subplot(gs[1, 1])
    colors = ['#1f77b4', '#ff7f0e', '#2ca02c', '#d62728', '#9467bd']
    bars = ax.bar(range(len(band_cohs)), list(band_cohs.values()), color=colors)
    ax.set_xticks(range(len(band_cohs)))
    ax.set_xticklabels([f"{b}\n{FREQ_BANDS[b][0]}-{FREQ_BANDS[b][1]}Hz" 
                        for b in band_cohs.keys()], fontsize=7)
    ax.set_ylabel('Mean Coherence')
    ax.set_title('Coherence by Frequency Band')
    ax.set_ylim(0, 1)
    ax.axhline(0.5, color='red', linewidth=0.8, linestyle='--', alpha=0.5)
    for bar, val in zip(bars, band_cohs.values()):
        ax.text(bar.get_x() + bar.get_width()/2, bar.get_height() + 0.02,
                f'{val:.3f}', ha='center', fontsize=8)
    
    # 5) Time-varying coherence heatmap (the spectrogram-like plot)
    ax = fig.add_subplot(gs[2, :])
    if len(tv_coh) > 0:
        # Only plot frequencies up to 0.1 Hz for readability
        freq_mask = tv_freqs <= 0.1
        im = ax.pcolormesh(times, tv_freqs[freq_mask], tv_coh[:, freq_mask].T,
                          cmap='hot', vmin=0, vmax=1, shading='auto')
        plt.colorbar(im, ax=ax, label='Coherence')
        ax.set_xlabel('Hours from Market Open (ET)')
        ax.set_ylabel('Frequency (Hz)')
        ax.set_title('Time-Varying Coherence (SPY↔QQQ) — Like a Coherogram')
        
        # Add period annotations on right y-axis
        ax2 = ax.twinx()
        period_ticks = [0.005, 0.01, 0.02, 0.05, 0.1]
        ax2.set_ylim(ax.get_ylim())
        ax2.set_yticks(period_ticks)
        ax2.set_yticklabels([f'{1/f/60:.0f}min' for f in period_ticks])
        ax2.set_ylabel('Period')
    
    outfile = OUTPUT_DIR / f'coherence_spy_qqq_{date_key}.png'
    plt.savefig(outfile, dpi=150, bbox_inches='tight')
    plt.close()
    print(f"  Saved: {outfile.name}")
    
    return {'date': date_str, 'band_coherence': band_cohs,
            'mean_coherence': np.mean(coh[(freqs_coh > 0.001) & (freqs_coh < 0.3)])}


def plot_multi_day_comparison():
    """Compare PSD and coherence metrics across all trading days."""
    all_psd = {}
    all_coh = {}
    all_dates = {**SPY_ONLY_DATES, **TRADING_DATES}
    
    for date_key, date_str in sorted(all_dates.items(), key=lambda x: x[1]):
        spy_prices = load_1sec_data('spy', date_key)
        qqq_prices = load_1sec_data('qqq', date_key)
        
        if spy_prices is not None:
            spy_ret = compute_log_returns(spy_prices)
            freqs, psd = compute_psd(spy_ret)
            beta, r2, _ = fit_power_law(freqs, psd)
            all_psd[date_key] = {'freqs': freqs, 'psd': psd, 'beta': beta, 'r2': r2}
        
        if spy_prices is not None and qqq_prices is not None:
            spy_prices_a, qqq_prices_a = align_series(spy_prices, qqq_prices)
            if len(spy_prices_a) > NPERSEG * 2:
                sr = compute_log_returns(spy_prices_a)
                qr = compute_log_returns(qqq_prices_a)
                min_l = min(len(sr), len(qr))
                freqs_c, coh = compute_coherence(sr[:min_l], qr[:min_l])
                all_coh[date_key] = {'freqs': freqs_c, 'coh': coh}
    
    if not all_psd:
        print("  No data for multi-day comparison")
        return
    
    fig, axes = plt.subplots(1, 3, figsize=(18, 6))
    fig.suptitle('Multi-Day Spectral Comparison', fontsize=14, fontweight='bold')
    
    # 1) Overlaid PSDs
    ax = axes[0]
    cmap = plt.cm.viridis(np.linspace(0, 1, len(all_psd)))
    for i, (dk, data) in enumerate(all_psd.items()):
        pos = (data['freqs'] > 0) & (data['psd'] > 0)
        ax.loglog(data['freqs'][pos], data['psd'][pos], linewidth=1.0, 
                  color=cmap[i], label=f"{dk} (β={data['beta']:.2f})")
    ax.set_xlabel('Frequency (Hz)')
    ax.set_ylabel('PSD')
    ax.set_title('SPY PSD Across Days')
    ax.legend(fontsize=8)
    ax.grid(True, alpha=0.3)
    
    # 2) Beta exponents
    ax = axes[1]
    dates = list(all_psd.keys())
    betas = [all_psd[d]['beta'] for d in dates]
    r2s = [all_psd[d]['r2'] for d in dates]
    ax.bar(range(len(dates)), betas, color='steelblue', alpha=0.8)
    ax.set_xticks(range(len(dates)))
    ax.set_xticklabels(dates, rotation=30)
    ax.set_ylabel('β (1/f^β exponent)')
    ax.set_title('Power Law Exponent by Day')
    for i, (b, r) in enumerate(zip(betas, r2s)):
        ax.text(i, b + 0.02, f'β={b:.2f}\nR²={r:.2f}', ha='center', fontsize=7)
    ax.axhline(0, color='gray', linewidth=0.5, linestyle='--')
    
    # 3) Overlaid coherence
    ax = axes[2]
    if all_coh:
        for i, (dk, data) in enumerate(all_coh.items()):
            ax.plot(data['freqs'], data['coh'], linewidth=1.0, 
                    color=cmap[i], label=dk)
        ax.set_xlabel('Frequency (Hz)')
        ax.set_ylabel('Coherence')
        ax.set_title('SPY↔QQQ Coherence Across Days')
        ax.set_ylim(0, 1)
        ax.axhline(0.5, color='red', linewidth=0.8, linestyle='--', alpha=0.5)
        ax.legend(fontsize=8)
        ax.grid(True, alpha=0.3)
    else:
        ax.text(0.5, 0.5, 'No QQQ data available', transform=ax.transAxes,
                ha='center', va='center')
    
    plt.tight_layout()
    outfile = OUTPUT_DIR / 'multi_day_comparison.png'
    plt.savefig(outfile, dpi=150, bbox_inches='tight')
    plt.close()
    print(f"  Saved: {outfile.name}")


# ── Summary Statistics ───────────────────────────────────────────────────

def compute_summary_table():
    """Build a summary table of spectral metrics for each day."""
    rows = []
    all_dates = {**SPY_ONLY_DATES, **TRADING_DATES}
    
    for date_key, date_str in sorted(all_dates.items(), key=lambda x: x[1]):
        spy_prices = load_1sec_data('spy', date_key)
        qqq_prices = load_1sec_data('qqq', date_key)
        
        row = {'date': date_str, 'date_key': date_key}
        
        if spy_prices is not None:
            spy_ret = compute_log_returns(spy_prices)
            freqs, psd = compute_psd(spy_ret)
            beta, r2, _ = fit_power_law(freqs, psd)
            
            row['spy_n_samples'] = len(spy_ret)
            row['spy_return_std'] = np.std(spy_ret) * 1e4  # in basis points
            row['spy_beta'] = beta
            row['spy_r2'] = r2
            
            for bname, band in FREQ_BANDS.items():
                bp = band_power(freqs, psd, band)
                total = band_power(freqs, psd, (freqs[1], freqs[-1]))
                row[f'spy_pwr_{bname}'] = bp / total * 100 if total > 0 else 0
        
        if spy_prices is not None and qqq_prices is not None:
            spy_a, qqq_a = align_series(spy_prices, qqq_prices)
            if len(spy_a) > NPERSEG * 2:
                sr = compute_log_returns(spy_a)
                qr = compute_log_returns(qqq_a)
                min_l = min(len(sr), len(qr))
                freqs_c, coh = compute_coherence(sr[:min_l], qr[:min_l])
                
                row['coh_mean'] = np.mean(coh[(freqs_c > 0.001) & (freqs_c < 0.3)])
                for bname, band in FREQ_BANDS.items():
                    mask = (freqs_c >= band[0]) & (freqs_c <= band[1])
                    row[f'coh_{bname}'] = np.mean(coh[mask]) if mask.sum() > 0 else np.nan
                
                # Time-domain correlation for comparison
                row['pearson_r'] = np.corrcoef(sr[:min_l], qr[:min_l])[0, 1]
        
        rows.append(row)
    
    df = pd.DataFrame(rows)
    return df


# ── Main ─────────────────────────────────────────────────────────────────

def main():
    print("=" * 70)
    print("  SPECTRAL ANALYSIS — Neuroscience-Inspired Market Analysis")
    print("=" * 70)
    print()
    
    # ── Phase 1: Individual day PSD ──────────────────────────────────────
    print("PHASE 1: SPY Power Spectral Density (per day)")
    print("-" * 50)
    psd_results = []
    all_dates = {**SPY_ONLY_DATES, **TRADING_DATES}
    for date_key, date_str in sorted(all_dates.items(), key=lambda x: x[1]):
        print(f"\n  {date_str} ({date_key}):")
        result = plot_single_day_psd(date_key, date_str)
        if result:
            psd_results.append(result)
            print(f"    β = {result['beta']:.3f}, R² = {result['r2']:.3f}")
            for band, pct in result['band_powers'].items():
                print(f"    {band:15s}: {pct:5.1f}%")
    
    # ── Phase 2: SPY–QQQ Coherence ──────────────────────────────────────
    print(f"\n\nPHASE 2: SPY↔QQQ Coherence Analysis")
    print("-" * 50)
    coh_results = []
    for date_key, date_str in TRADING_DATES.items():
        print(f"\n  {date_str} ({date_key}):")
        result = plot_coherence_analysis(date_key, date_str)
        if result:
            coh_results.append(result)
            print(f"    Mean coherence: {result['mean_coherence']:.3f}")
            for band, val in result['band_coherence'].items():
                print(f"    {band:15s}: {val:.3f}")
    
    # ── Phase 3: Multi-day comparison ────────────────────────────────────
    print(f"\n\nPHASE 3: Multi-Day Comparison")
    print("-" * 50)
    plot_multi_day_comparison()
    
    # ── Phase 4: Summary table ───────────────────────────────────────────
    print(f"\n\nPHASE 4: Summary Table")
    print("-" * 50)
    summary = compute_summary_table()
    
    # Print formatted summary
    print("\n  SPY Spectral Metrics:")
    for _, row in summary.iterrows():
        n = row.get('spy_n_samples', 0)
        if n > 0:
            print(f"    {row['date']}:  β={row['spy_beta']:.3f}  R²={row['spy_r2']:.3f}  "
                  f"σ={row['spy_return_std']:.2f}bp  n={int(n)}")
    
    print("\n  SPY↔QQQ Coherence:")
    for _, row in summary.iterrows():
        if 'coh_mean' in row and not pd.isna(row.get('coh_mean')):
            print(f"    {row['date']}:  mean_coh={row['coh_mean']:.3f}  "
                  f"pearson_r={row.get('pearson_r', 0):.3f}  "
                  f"low={row.get('coh_low', 0):.3f}  "
                  f"mid={row.get('coh_mid', 0):.3f}  "
                  f"high={row.get('coh_high', 0):.3f}")
    
    # Save summary CSV
    summary_path = OUTPUT_DIR / 'spectral_summary.csv'
    summary.to_csv(summary_path, index=False)
    print(f"\n  Summary saved: {summary_path}")
    
    # ── Key Interpretations ──────────────────────────────────────────────
    print("\n\n" + "=" * 70)
    print("  KEY INTERPRETATIONS (LFP → Market Analogies)")
    print("=" * 70)
    print("""
  1/f^β EXPONENT:
    β ≈ 0  →  White noise (perfectly efficient, no memory)
    β ≈ 1  →  Pink noise (1/f, long-range dependence)  
    β ≈ 2  →  Brown noise (random walk in prices = returns are white)
    Higher β = more low-freq power = stronger trends / momentum

  COHERENCE:
    High coherence at low freq  →  SPY & QQQ move together on multi-minute timescales
    High coherence at high freq →  Tick-by-tick co-movement (HFT / microstructure)
    Coherence dropping         →  Sector decorrelation (potential regime change)

  BAND POWER SHIFTS:
    Shift to ultra_low power   →  Market in sustained trend
    Shift to high/ultra_high   →  More noise / mean-reversion dominant
    
  FOR YOUR STRATEGY:
    If CHOP outperforms TREND (which it does), you want:
    - Lower β (less trending, more mean-reverting)
    - Higher coherence (market moving as a unit → cleaner signals)
    - More power in mid/high bands (faster oscillations = more entry opportunities)
""")
    
    print(f"\nAll plots saved to: {OUTPUT_DIR}/")
    print("Done!")


if __name__ == "__main__":
    main()
