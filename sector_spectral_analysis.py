#!/usr/bin/env python3
"""
Multi-Sector Spectral Analysis
================================
Extend the SPY↔QQQ coherence analysis to sector ETFs:
  - SPY↔XLF (Financials)
  - SPY↔XLK (Technology) — only Feb 24 partial
  - XLF↔XLK cross-sector coherence
  - Coherence matrix across all available pairs
  - Time-varying sector coherence (coherogram)
  - Sector-specific spectral features at trade entry times

Key question: Do sector coherence patterns predict trade outcomes
better than the SPY↔QQQ coherence we already use?

Data inventory:
  SPY 1-sec: Feb 24-27 full
  QQQ 1-sec: Feb 24-26 full, Feb 27 partial (9:30-12 ET)
  XLF 1-sec: Feb 24-27 full
  XLK 1-sec: Feb 24 only (9:30-1:30 ET, partial)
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
from itertools import combinations
import warnings
warnings.filterwarnings('ignore')

# ── Config ────────────────────────────────────────────────────────────────
DATA_DIR = Path(__file__).parent / "1_month_data"
LOGS_DIR = Path(__file__).parent / "paper_trading_logs"
OUTPUT_DIR = Path(__file__).parent / "spectral_results" / "sector"
OUTPUT_DIR.mkdir(parents=True, exist_ok=True)

FS = 1.0  # 1 Hz

# Welch parameters
NPERSEG = 300    # 5-min windows
NOVERLAP = 150   # 50% overlap

# Sliding window for time-varying analysis
SLIDE_WINDOW = 600   # 10-min window
SLIDE_STEP = 60      # 1-min step

# Frequency bands (same as main spectral_analysis.py)
FREQ_BANDS = {
    'ultra_low':  (0.001, 0.005),  # 3-17 min cycles
    'low':        (0.005, 0.02),   # 1-3 min cycles
    'mid':        (0.02,  0.05),   # 20-50 sec cycles
    'high':       (0.05,  0.2),    # 5-20 sec cycles
    'ultra_high': (0.2,   0.5),    # 2-5 sec cycles
}

# All symbols we have data for
SYMBOLS = ['SPY', 'QQQ', 'XLF', 'XLK']

# Which dates have which symbols (True = full day, 'partial' = partial)
DATA_AVAIL = {
    'feb24': {'SPY': True, 'QQQ': True, 'XLF': True, 'XLK': 'partial'},
    'feb25': {'SPY': True, 'QQQ': True, 'XLF': True, 'XLK': False},
    'feb26': {'SPY': True, 'QQQ': True, 'XLF': True, 'XLK': False},
    'feb27': {'SPY': True, 'QQQ': 'partial', 'XLF': True, 'XLK': False},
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
    """Log returns: r_t = ln(P_t / P_{t-1})."""
    log_ret = np.diff(np.log(prices.values))
    log_ret = log_ret[np.isfinite(log_ret)]
    return log_ret


def align_series(*series_list) -> list:
    """Align multiple time series on their common datetime index."""
    common = series_list[0].index
    for s in series_list[1:]:
        common = common.intersection(s.index)
    return [s.loc[common] for s in series_list]


# ── Spectral Functions ────────────────────────────────────────────────────

def compute_psd(returns, fs=FS, nperseg=NPERSEG, noverlap=NOVERLAP):
    freqs, psd = sig.welch(returns, fs=fs, nperseg=nperseg, noverlap=noverlap,
                           window='hann', detrend='linear')
    return freqs, psd


def compute_coherence(x, y, fs=FS, nperseg=NPERSEG, noverlap=NOVERLAP):
    freqs, coh = sig.coherence(x, y, fs=fs, nperseg=nperseg, noverlap=noverlap,
                               window='hann')
    return freqs, coh


def compute_cross_psd(x, y, fs=FS, nperseg=NPERSEG, noverlap=NOVERLAP):
    freqs, csd = sig.csd(x, y, fs=fs, nperseg=nperseg, noverlap=noverlap,
                         window='hann', detrend='linear')
    return freqs, csd


def fit_power_law(freqs, psd, fmin=0.005, fmax=0.3):
    mask = (freqs >= fmin) & (freqs <= fmax) & (psd > 0) & (freqs > 0)
    if mask.sum() < 5:
        return np.nan, np.nan
    log_f = np.log10(freqs[mask])
    log_p = np.log10(psd[mask])
    slope, intercept, r_value, _, _ = stats.linregress(log_f, log_p)
    return -slope, r_value**2


def band_power(freqs, psd, band):
    mask = (freqs >= band[0]) & (freqs <= band[1])
    if mask.sum() == 0:
        return 0.0
    trapz_fn = getattr(np, 'trapezoid', getattr(np, 'trapz', None))
    return trapz_fn(psd[mask], freqs[mask])


def mean_band_coherence(freqs, coh, band):
    mask = (freqs >= band[0]) & (freqs <= band[1])
    return np.mean(coh[mask]) if mask.sum() > 0 else np.nan


def sliding_window_coherence(x, y, window_size=SLIDE_WINDOW, step=SLIDE_STEP, fs=FS):
    """Time-varying coherence via sliding windows."""
    n = min(len(x), len(y))
    times, coh_matrix = [], []
    win_nperseg = min(120, window_size // 3)
    win_noverlap = win_nperseg // 2

    for start in range(0, n - window_size, step):
        end = start + window_size
        freqs, coh = sig.coherence(x[start:end], y[start:end], fs=fs,
                                   nperseg=win_nperseg, noverlap=win_noverlap,
                                   window='hann')
        times.append((start + end) / 2 / 3600)
        coh_matrix.append(coh)

    return np.array(times), freqs, np.array(coh_matrix)


# ── Analysis 1: Pairwise Coherence for Each Day ──────────────────────────

def analyze_pairwise_coherence(date_key: str, date_str: str):
    """Compute coherence between all available symbol pairs for a given day."""
    # Load all available data
    prices = {}
    for sym in SYMBOLS:
        avail = DATA_AVAIL.get(date_key, {}).get(sym, False)
        if avail:
            p = load_1sec_data(sym, date_key)
            if p is not None and len(p) > 0:
                prices[sym] = p

    if len(prices) < 2:
        print(f"  {date_key}: Only {len(prices)} symbol(s) available, skipping")
        return None

    available = list(prices.keys())
    pairs = list(combinations(available, 2))
    print(f"  {date_key}: {len(available)} symbols ({', '.join(available)}), "
          f"{len(pairs)} pairs")

    results = {}

    for sym_a, sym_b in pairs:
        pa, pb = align_series(prices[sym_a], prices[sym_b])
        if len(pa) < NPERSEG * 2:
            print(f"    {sym_a}↔{sym_b}: insufficient overlap ({len(pa)} pts)")
            continue

        ret_a = compute_log_returns(pa)
        ret_b = compute_log_returns(pb)
        min_len = min(len(ret_a), len(ret_b))
        ret_a, ret_b = ret_a[:min_len], ret_b[:min_len]

        freqs, coh = compute_coherence(ret_a, ret_b)
        freqs_csd, csd = compute_cross_psd(ret_a, ret_b)

        # Mean coherence (excluding DC)
        valid = (freqs > 0.001) & (freqs < 0.3)
        mean_coh = np.mean(coh[valid])

        # Band coherences
        band_coh = {}
        for bname, band in FREQ_BANDS.items():
            band_coh[bname] = mean_band_coherence(freqs, coh, band)

        # Phase relationship at peak coherence frequency
        peak_idx = np.argmax(coh[freqs > 0.001]) + np.argmax(freqs > 0.001)
        peak_freq = freqs[peak_idx]
        peak_coh = coh[peak_idx]
        phase_at_peak = np.angle(csd[peak_idx], deg=True)

        # Pearson correlation for comparison
        pearson_r = np.corrcoef(ret_a, ret_b)[0, 1]

        # Volatility ratio (how different are their volatilities?)
        vol_a = np.std(ret_a) * 1e4  # basis points
        vol_b = np.std(ret_b) * 1e4
        vol_ratio = max(vol_a, vol_b) / min(vol_a, vol_b) if min(vol_a, vol_b) > 0 else np.inf

        pair_key = f"{sym_a}↔{sym_b}"
        results[pair_key] = {
            'sym_a': sym_a, 'sym_b': sym_b,
            'n_samples': min_len,
            'mean_coherence': mean_coh,
            'band_coherence': band_coh,
            'peak_freq': peak_freq,
            'peak_coherence': peak_coh,
            'phase_at_peak': phase_at_peak,
            'pearson_r': pearson_r,
            'vol_a_bp': vol_a,
            'vol_b_bp': vol_b,
            'vol_ratio': vol_ratio,
            'freqs': freqs,
            'coh': coh,
            'ret_a': ret_a,
            'ret_b': ret_b,
        }

        print(f"    {pair_key}: coh={mean_coh:.3f}  pearson={pearson_r:.3f}  "
              f"σ_a={vol_a:.2f}bp σ_b={vol_b:.2f}bp  "
              f"peak@{1/peak_freq:.0f}s ({peak_coh:.3f})")

    return results


# ── Analysis 2: Coherence Matrix Heatmap ─────────────────────────────────

def plot_coherence_matrix(all_day_results: dict):
    """Plot coherence matrix comparing all pairs across days and bands."""
    if not all_day_results:
        print("  No results to plot")
        return

    # Collect all unique pairs across all days
    all_pairs = set()
    for day_results in all_day_results.values():
        if day_results:
            all_pairs.update(day_results.keys())
    all_pairs = sorted(all_pairs)

    days = sorted(all_day_results.keys())
    bands = list(FREQ_BANDS.keys())

    # ── Figure 1: Mean coherence by pair and day ──
    fig, axes = plt.subplots(1, 2, figsize=(16, 6))
    fig.suptitle('Multi-Sector Coherence Comparison', fontsize=14, fontweight='bold')

    # Panel 1: Bar chart of mean coherence per pair per day
    ax = axes[0]
    n_pairs = len(all_pairs)
    n_days = len(days)
    width = 0.8 / n_days
    cmap = plt.cm.Set2(np.linspace(0, 1, n_days))

    for i, day in enumerate(days):
        vals = []
        for pair in all_pairs:
            r = all_day_results.get(day, {})
            if r and pair in r:
                vals.append(r[pair]['mean_coherence'])
            else:
                vals.append(0)
        x = np.arange(n_pairs) + i * width
        ax.bar(x, vals, width, label=day, color=cmap[i], edgecolor='white')
        for xi, v in zip(x, vals):
            if v > 0:
                ax.text(xi, v + 0.01, f'{v:.3f}', ha='center', fontsize=6, rotation=45)

    ax.set_xticks(np.arange(n_pairs) + width * (n_days - 1) / 2)
    ax.set_xticklabels(all_pairs, fontsize=8)
    ax.set_ylabel('Mean Coherence')
    ax.set_title('Mean Coherence by Pair & Day')
    ax.legend(fontsize=8)
    ax.set_ylim(0, 1)
    ax.axhline(0.5, color='red', linewidth=0.5, linestyle='--', alpha=0.5)
    ax.grid(axis='y', alpha=0.3)

    # Panel 2: Pearson vs Coherence scatter
    ax = axes[1]
    for day in days:
        day_r = all_day_results.get(day, {})
        if not day_r:
            continue
        for pair, data in day_r.items():
            ax.scatter(data['pearson_r'], data['mean_coherence'],
                       s=80, label=f"{pair} ({day})", alpha=0.8,
                       edgecolors='black', linewidth=0.5)
            ax.annotate(f"{pair}\n{day}", (data['pearson_r'], data['mean_coherence']),
                        fontsize=6, ha='center', va='bottom')

    ax.set_xlabel('Pearson r (time-domain)')
    ax.set_ylabel('Mean Coherence (freq-domain)')
    ax.set_title('Pearson Correlation vs Spectral Coherence')
    ax.set_xlim(-0.1, 1.0)
    ax.set_ylim(0, 1)
    ax.plot([0, 1], [0, 1], 'k--', alpha=0.3, linewidth=0.5)
    ax.grid(True, alpha=0.3)

    plt.tight_layout()
    outfile = OUTPUT_DIR / 'coherence_matrix_overview.png'
    plt.savefig(outfile, dpi=150, bbox_inches='tight')
    plt.close()
    print(f"  Saved: {outfile.name}")


# ── Analysis 3: Band-Level Coherence Comparison ─────────────────────────

def plot_band_coherence_comparison(all_day_results: dict):
    """Compare coherence across frequency bands for each pair."""
    bands = list(FREQ_BANDS.keys())
    days = sorted(all_day_results.keys())

    # Collect pairs that appear in at least 2 days
    pair_counts = {}
    for day, day_r in all_day_results.items():
        if day_r:
            for pair in day_r:
                pair_counts[pair] = pair_counts.get(pair, 0) + 1
    
    # Include all pairs for completeness, even single-day
    focus_pairs = sorted(pair_counts.keys())
    
    if not focus_pairs:
        print("  No pairs to plot band coherence for")
        return

    n_pairs = len(focus_pairs)
    fig, axes = plt.subplots(1, n_pairs, figsize=(6 * n_pairs, 5), squeeze=False)
    fig.suptitle('Coherence by Frequency Band — All Pairs', fontsize=14, fontweight='bold')

    day_colors = plt.cm.tab10(np.linspace(0, 1, len(days)))

    for pi, pair in enumerate(focus_pairs):
        ax = axes[0, pi]
        n_bands = len(bands)
        width = 0.8 / len(days)

        for di, day in enumerate(days):
            day_r = all_day_results.get(day, {})
            if not day_r or pair not in day_r:
                continue
            band_vals = [day_r[pair]['band_coherence'].get(b, 0) for b in bands]
            x = np.arange(n_bands) + di * width
            ax.bar(x, band_vals, width, label=day, color=day_colors[di])

        ax.set_xticks(np.arange(n_bands) + width * (len(days) - 1) / 2)
        ax.set_xticklabels([f"{b}\n{FREQ_BANDS[b][0]}-{FREQ_BANDS[b][1]}" 
                            for b in bands], fontsize=6)
        ax.set_ylabel('Coherence')
        ax.set_title(pair)
        ax.set_ylim(0, 1)
        ax.axhline(0.5, color='red', linewidth=0.5, linestyle='--', alpha=0.5)
        ax.legend(fontsize=7)
        ax.grid(axis='y', alpha=0.3)

    plt.tight_layout()
    outfile = OUTPUT_DIR / 'band_coherence_by_pair.png'
    plt.savefig(outfile, dpi=150, bbox_inches='tight')
    plt.close()
    print(f"  Saved: {outfile.name}")


# ── Analysis 4: Overlaid Coherence Spectra ────────────────────────────────

def plot_overlaid_coherence_spectra(all_day_results: dict):
    """Overlay coherence curves for all pairs on same plot, per day."""
    days = sorted(all_day_results.keys())
    n_days = len([d for d in days if all_day_results.get(d)])

    if n_days == 0:
        return

    fig, axes = plt.subplots(1, n_days, figsize=(6 * n_days, 5), squeeze=False)
    fig.suptitle('Coherence Spectra — All Pairs by Day', fontsize=14, fontweight='bold')

    pair_colors = {
        'QQQ↔SPY': 'steelblue', 'SPY↔QQQ': 'steelblue',
        'SPY↔XLF': 'darkorange', 'SPY↔XLK': 'green',
        'QQQ↔XLF': 'red', 'QQQ↔XLK': 'purple',
        'XLF↔XLK': 'brown',
    }

    plot_idx = 0
    for day in days:
        day_r = all_day_results.get(day, {})
        if not day_r:
            continue
        ax = axes[0, plot_idx]
        plot_idx += 1

        for pair, data in day_r.items():
            color = pair_colors.get(pair, 'gray')
            ax.plot(data['freqs'], data['coh'], linewidth=1.2, 
                    label=f"{pair} (μ={data['mean_coherence']:.3f})",
                    color=color, alpha=0.85)

        ax.set_xlabel('Frequency (Hz)')
        ax.set_ylabel('Coherence')
        ax.set_title(f'{day}')
        ax.set_ylim(0, 1)
        ax.axhline(0.5, color='gray', linewidth=0.5, linestyle='--', alpha=0.5)
        ax.legend(fontsize=7, loc='upper right')
        ax.grid(True, alpha=0.3)

        # Add period axis on top
        ax2 = ax.twiny()
        freq_ticks = [0.005, 0.01, 0.02, 0.05, 0.1, 0.2, 0.5]
        ax2.set_xlim(ax.get_xlim())
        ax2.set_xticks(freq_ticks)
        ax2.set_xticklabels([f'{1/f:.0f}s' for f in freq_ticks], fontsize=6)
        ax2.set_xlabel('Period', fontsize=8)

    plt.tight_layout()
    outfile = OUTPUT_DIR / 'coherence_spectra_overlaid.png'
    plt.savefig(outfile, dpi=150, bbox_inches='tight')
    plt.close()
    print(f"  Saved: {outfile.name}")


# ── Analysis 5: Time-Varying Multi-Sector Coherence ─────────────────────

def plot_time_varying_sector_coherence(date_key: str):
    """Plot time-varying coherence for all pairs on a single day, stacked."""
    prices = {}
    for sym in SYMBOLS:
        avail = DATA_AVAIL.get(date_key, {}).get(sym, False)
        if avail:
            p = load_1sec_data(sym, date_key)
            if p is not None:
                prices[sym] = p

    if len(prices) < 2:
        return

    available = list(prices.keys())
    pairs = list(combinations(available, 2))

    pair_colors = {
        ('SPY', 'QQQ'): 'steelblue', ('QQQ', 'SPY'): 'steelblue',
        ('SPY', 'XLF'): 'darkorange', ('SPY', 'XLK'): 'green',
        ('QQQ', 'XLF'): 'red', ('QQQ', 'XLK'): 'purple',
        ('XLF', 'XLK'): 'brown',
    }

    fig, axes = plt.subplots(2, 1, figsize=(14, 8))
    fig.suptitle(f'Time-Varying Sector Coherence — {date_key}', 
                 fontsize=14, fontweight='bold')

    # Panel 1: Mean coherence over time (all freq combined)
    ax = axes[0]
    for sym_a, sym_b in pairs:
        pa, pb = align_series(prices[sym_a], prices[sym_b])
        if len(pa) < SLIDE_WINDOW + NPERSEG:
            continue
        ret_a = compute_log_returns(pa)
        ret_b = compute_log_returns(pb)
        min_len = min(len(ret_a), len(ret_b))
        ret_a, ret_b = ret_a[:min_len], ret_b[:min_len]

        times, tv_freqs, tv_coh = sliding_window_coherence(ret_a, ret_b)
        
        # Mean coherence per window (across all frequencies)
        valid_freq = (tv_freqs > 0.001) & (tv_freqs < 0.3)
        mean_per_window = np.mean(tv_coh[:, valid_freq], axis=1)
        
        pair_key = f"{sym_a}↔{sym_b}"
        color = pair_colors.get((sym_a, sym_b), 'gray')
        ax.plot(times, mean_per_window, linewidth=1.5, label=pair_key, 
                color=color, alpha=0.85)

    ax.set_xlabel('Hours from Market Open (ET)')
    ax.set_ylabel('Mean Coherence')
    ax.set_title('Mean Coherence Over Trading Day')
    ax.set_ylim(0, 1)
    ax.axhline(0.5, color='gray', linewidth=0.5, linestyle='--', alpha=0.3)
    ax.legend(fontsize=8, loc='upper right')
    ax.grid(True, alpha=0.3)

    # Panel 2: Mid-band coherence over time (20-50 sec cycles — our trading frequency)
    ax = axes[1]
    mid_band = FREQ_BANDS['mid']
    for sym_a, sym_b in pairs:
        pa, pb = align_series(prices[sym_a], prices[sym_b])
        if len(pa) < SLIDE_WINDOW + NPERSEG:
            continue
        ret_a = compute_log_returns(pa)
        ret_b = compute_log_returns(pb)
        min_len = min(len(ret_a), len(ret_b))
        ret_a, ret_b = ret_a[:min_len], ret_b[:min_len]

        times, tv_freqs, tv_coh = sliding_window_coherence(ret_a, ret_b)
        mid_mask = (tv_freqs >= mid_band[0]) & (tv_freqs <= mid_band[1])
        mid_per_window = np.mean(tv_coh[:, mid_mask], axis=1)

        pair_key = f"{sym_a}↔{sym_b}"
        color = pair_colors.get((sym_a, sym_b), 'gray')
        ax.plot(times, mid_per_window, linewidth=1.5, label=pair_key,
                color=color, alpha=0.85)

    ax.set_xlabel('Hours from Market Open (ET)')
    ax.set_ylabel('Mid-Band Coherence (20-50s)')
    ax.set_title('Mid-Band Coherence (Your Trading Frequency)')
    ax.set_ylim(0, 1)
    ax.axhline(0.5, color='gray', linewidth=0.5, linestyle='--', alpha=0.3)
    ax.legend(fontsize=8, loc='upper right')
    ax.grid(True, alpha=0.3)

    plt.tight_layout()
    outfile = OUTPUT_DIR / f'time_varying_sector_coh_{date_key}.png'
    plt.savefig(outfile, dpi=150, bbox_inches='tight')
    plt.close()
    print(f"  Saved: {outfile.name}")


# ── Analysis 6: Sector Lead/Lag via Cross-PSD Phase ─────────────────────

def analyze_lead_lag(all_day_results: dict):
    """
    Analyze phase from cross-PSD to determine lead/lag relationships.
    Positive phase at a given freq means sym_a leads sym_b.
    
    This is like checking which brain region's LFP leads/lags another.
    """
    rows = []
    for day, day_r in sorted(all_day_results.items()):
        if not day_r:
            continue
        for pair, data in day_r.items():
            ret_a, ret_b = data['ret_a'], data['ret_b']
            freqs_csd, csd = compute_cross_psd(ret_a, ret_b)
            phase = np.angle(csd, deg=True)

            for bname, (flo, fhi) in FREQ_BANDS.items():
                mask = (freqs_csd >= flo) & (freqs_csd <= fhi)
                if mask.sum() == 0:
                    continue
                # Circular mean phase in band
                phases_rad = np.angle(csd[mask])
                mean_phase_rad = np.angle(np.mean(np.exp(1j * phases_rad)))
                mean_phase_deg = np.degrees(mean_phase_rad)
                
                # Phase consistency (like phase-locking value in neuro)
                plv = np.abs(np.mean(np.exp(1j * phases_rad)))

                rows.append({
                    'day': day,
                    'pair': pair,
                    'sym_a': data['sym_a'],
                    'sym_b': data['sym_b'],
                    'band': bname,
                    'mean_phase_deg': mean_phase_deg,
                    'phase_locking_value': plv,
                    'coherence': data['band_coherence'].get(bname, np.nan),
                })

    if not rows:
        return pd.DataFrame()
    
    df = pd.DataFrame(rows)
    return df


# ── Analysis 7: Trade-Level Sector Coherence ────────────────────────────

def load_trades(date_key: str) -> pd.DataFrame:
    """Load trade CSV for a given day."""
    trade_file = f"trades_2026-{date_key[:3]}-{date_key[3:]}.csv"
    # Map feb24 -> 02-24
    month_map = {'feb': '02', 'mar': '03'}
    month = month_map.get(date_key[:3], '02')
    day = date_key[3:]
    trade_file = f"trades_2026-{month}-{day}.csv"
    fpath = LOGS_DIR / trade_file
    if not fpath.exists():
        return None
    return pd.read_csv(fpath)


def pt_to_et_seconds(pt_time_str: str) -> int:
    """Convert Pacific Time HH:MM:SS to seconds from 9:30 ET market open."""
    parts = pt_time_str.strip().split(':')
    pt_hour, pt_min, pt_sec = int(parts[0]), int(parts[1]), int(parts[2])
    et_hour = pt_hour + 3  # PT → ET
    return (et_hour - 9) * 3600 + (pt_min - 30) * 60 + pt_sec


def compute_sector_features_at_trade(date_key, lookback=300):
    """
    For each trade entry on a given day, compute sector coherence features
    from the lookback window preceding the entry.
    """
    trades = load_trades(date_key)
    if trades is None or len(trades) == 0:
        return None

    # Load all available 1-sec data
    prices = {}
    for sym in SYMBOLS:
        avail = DATA_AVAIL.get(date_key, {}).get(sym, False)
        if avail:
            p = load_1sec_data(sym, date_key)
            if p is not None:
                prices[sym] = p

    if 'SPY' not in prices:
        return None

    spy_close = prices['SPY']
    spy_returns = compute_log_returns(spy_close)
    
    # Get returns for other symbols, aligned to SPY
    other_returns = {}
    for sym in prices:
        if sym == 'SPY':
            continue
        pa, pb = align_series(spy_close, prices[sym])
        ra = compute_log_returns(pa)
        rb = compute_log_returns(pb)
        min_l = min(len(ra), len(rb))
        other_returns[sym] = rb[:min_l]
        # Also trim spy returns to match alignment
        # (store aligned SPY returns per pair since alignment differs)

    rows = []
    nperseg_local = min(60, lookback // 3)
    noverlap_local = nperseg_local // 2

    for _, trade in trades.iterrows():
        entry_time = trade.get('entry_time', '')
        if not entry_time or pd.isna(entry_time):
            continue

        try:
            entry_sec = pt_to_et_seconds(str(entry_time))
        except (ValueError, IndexError):
            continue

        if entry_sec < lookback:
            continue

        pnl_val = trade.get('net_pnl', trade.get('pnl', 0))
        if pd.isna(pnl_val):
            pnl_val = 0
        row = {
            'entry_time': entry_time,
            'entry_sec_from_open': entry_sec,
            'pnl': float(pnl_val),
            'direction': trade.get('direction', ''),
            'win': 1 if float(pnl_val) > 0 else 0,
        }

        # SPY volatility in lookback window
        start = entry_sec - lookback
        end = entry_sec
        if end > len(spy_returns):
            continue
        spy_window = spy_returns[start:end]
        row['spy_volatility_bp'] = np.std(spy_window) * 1e4

        # Coherence with each available symbol
        for sym, sym_ret in other_returns.items():
            pa_aligned, pb_aligned = align_series(spy_close, prices[sym])
            ra = compute_log_returns(pa_aligned)
            rb = compute_log_returns(pb_aligned)
            min_l = min(len(ra), len(rb))

            if end > min_l or start < 0:
                continue

            win_a = ra[start:end]
            win_b = rb[start:end]

            if len(win_a) < nperseg_local * 2:
                continue

            try:
                freqs, coh = sig.coherence(win_a, win_b, fs=FS,
                                           nperseg=nperseg_local,
                                           noverlap=noverlap_local,
                                           window='hann')
                valid = (freqs > 0.001) & (freqs < 0.3)
                row[f'coh_{sym}_mean'] = np.mean(coh[valid])

                for bname, band in FREQ_BANDS.items():
                    mask = (freqs >= band[0]) & (freqs <= band[1])
                    if mask.sum() > 0:
                        row[f'coh_{sym}_{bname}'] = np.mean(coh[mask])
            except Exception:
                pass

        rows.append(row)

    return pd.DataFrame(rows) if rows else None


# ── Analysis 8: XLF Coherence vs Trade P&L ──────────────────────────────

def plot_sector_coherence_vs_pnl(all_trades_df: pd.DataFrame):
    """Scatter plot and quartile analysis of sector coherence vs trade P&L."""
    if all_trades_df is None or len(all_trades_df) == 0:
        return

    # Find all coherence columns
    coh_cols = [c for c in all_trades_df.columns if c.startswith('coh_')]
    
    if not coh_cols:
        print("  No coherence columns found in trade data")
        return

    n_cols = len(coh_cols)
    n_plot_cols = min(n_cols, 6)  # Max 6 panels
    fig, axes = plt.subplots(2, max(n_plot_cols, 1), figsize=(5 * max(n_plot_cols, 1), 10),
                             squeeze=False)
    fig.suptitle('Sector Coherence vs Trade P&L', fontsize=14, fontweight='bold')

    for i, col in enumerate(coh_cols[:n_plot_cols]):
        valid = all_trades_df[col].notna()
        df_v = all_trades_df[valid].copy()
        if len(df_v) < 10:
            continue

        # Top row: scatter
        ax = axes[0, i]
        wins = df_v[df_v['pnl'] > 0]
        losses = df_v[df_v['pnl'] <= 0]
        ax.scatter(wins[col], wins['pnl'], color='green', alpha=0.5, s=20, label='Win')
        ax.scatter(losses[col], losses['pnl'], color='red', alpha=0.5, s=20, label='Loss')
        ax.axhline(0, color='gray', linewidth=0.5)
        ax.set_xlabel(col)
        ax.set_ylabel('P&L ($)')
        ax.set_title(col.replace('coh_', ''))
        ax.legend(fontsize=7)
        ax.grid(True, alpha=0.3)

        # Correlation
        r, p = stats.pearsonr(df_v[col], df_v['pnl'])
        ax.text(0.05, 0.95, f'r={r:.3f}\np={p:.3f}', transform=ax.transAxes,
                fontsize=8, va='top', 
                bbox=dict(boxstyle='round', facecolor='wheat', alpha=0.5))

        # Bottom row: quartile analysis
        ax = axes[1, i]
        df_v['quartile'] = pd.qcut(df_v[col], 4, labels=['Q1\nLow', 'Q2', 'Q3', 'Q4\nHigh'],
                                   duplicates='drop')
        q_stats = df_v.groupby('quartile').agg(
            mean_pnl=('pnl', 'mean'),
            total_pnl=('pnl', 'sum'),
            win_rate=('win', 'mean'),
            n_trades=('pnl', 'count'),
        ).reindex(['Q1\nLow', 'Q2', 'Q3', 'Q4\nHigh'])

        colors = ['#d62728' if v < 0 else '#2ca02c' for v in q_stats['total_pnl']]
        bars = ax.bar(range(len(q_stats)), q_stats['total_pnl'], color=colors, edgecolor='white')
        ax.set_xticks(range(len(q_stats)))
        ax.set_xticklabels(q_stats.index, fontsize=8)
        ax.set_ylabel('Total P&L ($)')
        ax.set_title(f'{col} Quartiles')
        ax.axhline(0, color='gray', linewidth=0.5)
        for bi, (bar, (_, qrow)) in enumerate(zip(bars, q_stats.iterrows())):
            ax.text(bar.get_x() + bar.get_width()/2, 
                    bar.get_height() + (50 if bar.get_height() >= 0 else -150),
                    f'WR={qrow["win_rate"]:.0%}\nn={int(qrow["n_trades"])}',
                    ha='center', fontsize=6)

    # Hide unused axes
    for i in range(n_plot_cols, axes.shape[1]):
        axes[0, i].set_visible(False)
        axes[1, i].set_visible(False)

    plt.tight_layout()
    outfile = OUTPUT_DIR / 'sector_coherence_vs_pnl.png'
    plt.savefig(outfile, dpi=150, bbox_inches='tight')
    plt.close()
    print(f"  Saved: {outfile.name}")


# ── Main ─────────────────────────────────────────────────────────────────

def main():
    print("=" * 70)
    print("  MULTI-SECTOR SPECTRAL ANALYSIS")
    print("  SPY, QQQ, XLF, XLK — Cross-Sector Coherence")
    print("=" * 70)
    print()

    # ── Phase 1: Pairwise coherence per day ──────────────────────────────
    print("PHASE 1: Pairwise Coherence by Day")
    print("-" * 50)

    all_day_results = {}
    for date_key in sorted(DATA_AVAIL.keys()):
        date_str = f"2026-02-{date_key[3:]}"
        print(f"\n  === {date_str} ({date_key}) ===")
        results = analyze_pairwise_coherence(date_key, date_str)
        all_day_results[date_key] = results

    # ── Phase 2: Coherence comparison plots ──────────────────────────────
    print(f"\n\nPHASE 2: Coherence Comparison Plots")
    print("-" * 50)
    plot_coherence_matrix(all_day_results)
    plot_band_coherence_comparison(all_day_results)
    plot_overlaid_coherence_spectra(all_day_results)

    # ── Phase 3: Time-varying coherence per day ──────────────────────────
    print(f"\n\nPHASE 3: Time-Varying Sector Coherence")
    print("-" * 50)
    for date_key in sorted(DATA_AVAIL.keys()):
        print(f"\n  {date_key}:")
        plot_time_varying_sector_coherence(date_key)

    # ── Phase 4: Lead/Lag analysis ───────────────────────────────────────
    print(f"\n\nPHASE 4: Cross-PSD Phase (Lead/Lag)")
    print("-" * 50)
    lead_lag_df = analyze_lead_lag(all_day_results)
    if len(lead_lag_df) > 0:
        # Print the most interesting: where PLV is high (consistent phase)
        strong = lead_lag_df[lead_lag_df['phase_locking_value'] > 0.3].sort_values(
            'phase_locking_value', ascending=False)
        if len(strong) > 0:
            print("\n  Strong phase relationships (PLV > 0.3):")
            for _, row in strong.head(20).iterrows():
                leader = row['sym_a'] if row['mean_phase_deg'] > 0 else row['sym_b']
                print(f"    {row['day']} {row['pair']:12s} {row['band']:12s}: "
                      f"phase={row['mean_phase_deg']:+6.1f}°  PLV={row['phase_locking_value']:.3f}  "
                      f"coh={row['coherence']:.3f}  → {leader} leads")
        
        lead_lag_path = OUTPUT_DIR / 'lead_lag_phase.csv'
        lead_lag_df.to_csv(lead_lag_path, index=False)
        print(f"\n  Saved: {lead_lag_path.name}")

    # ── Phase 5: Trade-level sector coherence ────────────────────────────
    print(f"\n\nPHASE 5: Trade-Level Sector Coherence")
    print("-" * 50)
    all_trades = []
    for date_key in sorted(DATA_AVAIL.keys()):
        print(f"\n  {date_key}:")
        trade_df = compute_sector_features_at_trade(date_key, lookback=300)
        if trade_df is not None and len(trade_df) > 0:
            trade_df['day'] = date_key
            all_trades.append(trade_df)
            print(f"    {len(trade_df)} trades with sector features")
        else:
            print(f"    No trades or data")

    if all_trades:
        combined = pd.concat(all_trades, ignore_index=True)
        print(f"\n  Total: {len(combined)} trades across {len(all_trades)} days")

        # Correlation analysis
        coh_cols = [c for c in combined.columns if c.startswith('coh_')]
        print(f"\n  Sector Coherence → P&L Correlations:")
        for col in coh_cols:
            valid = combined[col].notna()
            if valid.sum() < 10:
                continue
            r, p = stats.pearsonr(combined.loc[valid, col], combined.loc[valid, 'pnl'])
            sig_str = " ***" if p < 0.01 else " **" if p < 0.05 else " *" if p < 0.1 else ""
            print(f"    {col:25s}: r={r:+.3f}  p={p:.3f}{sig_str}")

        # Quartile summaries for key features
        print(f"\n  Quartile P&L Summaries:")
        for col in coh_cols:
            if '_mean' not in col:
                continue
            valid = combined[col].notna()
            if valid.sum() < 16:
                continue
            df_v = combined[valid].copy()
            df_v['q'] = pd.qcut(df_v[col], 4, labels=['Q1', 'Q2', 'Q3', 'Q4'],
                                duplicates='drop')
            q_stats = df_v.groupby('q').agg(
                n=('pnl', 'count'),
                wr=('win', 'mean'),
                total=('pnl', 'sum'),
                mean=('pnl', 'mean'),
            )
            print(f"\n    {col}:")
            for q, row in q_stats.iterrows():
                print(f"      {q}: n={int(row['n']):3d}  WR={row['wr']:.1%}  "
                      f"total=${row['total']:+,.0f}  mean=${row['mean']:+,.0f}")

        # Plot
        plot_sector_coherence_vs_pnl(combined)

        # Save
        trades_path = OUTPUT_DIR / 'trades_with_sector_coherence.csv'
        combined.to_csv(trades_path, index=False)
        print(f"\n  Saved: {trades_path.name}")

    # ── Summary ──────────────────────────────────────────────────────────
    print("\n\n" + "=" * 70)
    print("  SUMMARY & KEY FINDINGS")
    print("=" * 70)

    # Print coherence ranking across all pairs and days
    print("\n  Coherence Rankings (all pairs, all days):")
    ranking = []
    for day, day_r in sorted(all_day_results.items()):
        if not day_r:
            continue
        for pair, data in day_r.items():
            ranking.append({
                'day': day, 'pair': pair,
                'mean_coh': data['mean_coherence'],
                'pearson': data['pearson_r'],
                'vol_a': data['vol_a_bp'],
                'vol_b': data['vol_b_bp'],
            })
    
    if ranking:
        rank_df = pd.DataFrame(ranking).sort_values('mean_coh', ascending=False)
        for _, row in rank_df.iterrows():
            print(f"    {row['day']} {row['pair']:12s}: coh={row['mean_coh']:.3f}  "
                  f"pearson={row['pearson']:.3f}  "
                  f"σ=({row['vol_a']:.2f}, {row['vol_b']:.2f})bp")

        # Average coherence by pair across days
        print("\n  Average Coherence by Pair (across days):")
        avg = rank_df.groupby('pair')['mean_coh'].agg(['mean', 'std', 'count'])
        avg = avg.sort_values('mean', ascending=False)
        for pair, row in avg.iterrows():
            print(f"    {pair:12s}: μ={row['mean']:.3f} ± {row['std']:.3f}  (n={int(row['count'])} days)")

    print(f"\n  All outputs saved to: {OUTPUT_DIR}/")
    print("  Done!")


if __name__ == "__main__":
    main()
