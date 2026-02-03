import os
import time
import argparse
from pathlib import Path
from datetime import datetime, timedelta
import numpy as np
import pandas as pd
import yfinance as yf
from .black_scholes import calculate_greeks

def fetch_yf_options(symbol: str, max_expirations: int | None = 6, 
                     include_greeks: bool = True, risk_free_rate: float = 0.045) -> pd.DataFrame:
    """
    Fetch both CALLS and PUTS with bid/ask prices and optional Greeks.
    
    Args:
        symbol: Ticker symbol
        max_expirations: Maximum number of expirations to fetch
        include_greeks: If True, calculate Greeks using Black-Scholes
        risk_free_rate: Risk-free rate for Greeks calculation (default 4.5%)
    
    Returns DataFrame with columns: 
        symbol, date, expiration, strike, type, bid, ask, close, 
        implied_volatility, [delta, gamma, vega, theta, rho if include_greeks=True]
    """
    t = yf.Ticker(symbol)
    exps = list(t.options or [])
    if max_expirations is not None:
        exps = exps[:max_expirations]

    # Use NY market date for the snapshot and make it tz-naive for CSV
    ny_now = pd.Timestamp.now(tz="America/New_York")
    snap_date = pd.Timestamp(ny_now.date())

    # Get current underlying price for Greeks calculation
    underlying_price = None
    if include_greeks:
        try:
            hist = t.history(period="1d", interval="1m")
            if not hist.empty:
                underlying_price = float(hist["Close"].iloc[-1])
        except Exception:
            pass

    rows = []
    for exp in exps:
        try:
            chain = t.option_chain(exp)
            
            # Calculate time to expiration in years
            expiration_date = pd.to_datetime(exp)
            time_to_exp = (expiration_date - snap_date).total_seconds() / (365 * 24 * 3600)
            
            # Process CALLS
            calls = chain.calls.copy()
            if not calls.empty:
                calls["mid"] = np.where(
                    calls["bid"].notna() & calls["ask"].notna(),
                    (calls["bid"] + calls["ask"]) / 2.0,
                    np.nan,
                )
                price = calls["mid"].fillna(calls["lastPrice"])
                
                calls_out = pd.DataFrame({
                    "symbol": symbol,
                    "date": snap_date,
                    "expiration": expiration_date,
                    "strike": calls["strike"].astype(float),
                    "type": "C",  # Call option
                    "bid": calls["bid"].astype(float),
                    "ask": calls["ask"].astype(float),
                    "close": price.astype(float),
                    "implied_volatility": calls["impliedVolatility"].astype(float),
                })
                
                # Calculate Greeks if requested and we have underlying price
                if include_greeks and underlying_price is not None:
                    greeks_list = []
                    for idx, row in calls_out.iterrows():
                        try:
                            if row["implied_volatility"] > 0 and time_to_exp > 0:
                                greeks = calculate_greeks(
                                    S=underlying_price,
                                    K=row["strike"],
                                    T=time_to_exp,
                                    r=risk_free_rate,
                                    sigma=row["implied_volatility"],
                                    option_type='C'
                                )
                                greeks_list.append(greeks)
                            else:
                                greeks_list.append({
                                    'delta': np.nan, 'gamma': np.nan, 'vega': np.nan,
                                    'theta': np.nan, 'rho': np.nan
                                })
                        except Exception:
                            greeks_list.append({
                                'delta': np.nan, 'gamma': np.nan, 'vega': np.nan,
                                'theta': np.nan, 'rho': np.nan
                            })
                    
                    greeks_df = pd.DataFrame(greeks_list)
                    calls_out = pd.concat([calls_out, greeks_df], axis=1)
                
                rows.append(calls_out)
            
            # Process PUTS
            puts = chain.puts.copy()
            if not puts.empty:
                puts["mid"] = np.where(
                    puts["bid"].notna() & puts["ask"].notna(),
                    (puts["bid"] + puts["ask"]) / 2.0,
                    np.nan,
                )
                price = puts["mid"].fillna(puts["lastPrice"])
                
                puts_out = pd.DataFrame({
                    "symbol": symbol,
                    "date": snap_date,
                    "expiration": expiration_date,
                    "strike": puts["strike"].astype(float),
                    "type": "P",  # Put option
                    "bid": puts["bid"].astype(float),
                    "ask": puts["ask"].astype(float),
                    "close": price.astype(float),
                    "implied_volatility": puts["impliedVolatility"].astype(float),
                })
                
                # Calculate Greeks if requested and we have underlying price
                if include_greeks and underlying_price is not None:
                    greeks_list = []
                    for idx, row in puts_out.iterrows():
                        try:
                            if row["implied_volatility"] > 0 and time_to_exp > 0:
                                greeks = calculate_greeks(
                                    S=underlying_price,
                                    K=row["strike"],
                                    T=time_to_exp,
                                    r=risk_free_rate,
                                    sigma=row["implied_volatility"],
                                    option_type='P'
                                )
                                greeks_list.append(greeks)
                            else:
                                greeks_list.append({
                                    'delta': np.nan, 'gamma': np.nan, 'vega': np.nan,
                                    'theta': np.nan, 'rho': np.nan
                                })
                        except Exception:
                            greeks_list.append({
                                'delta': np.nan, 'gamma': np.nan, 'vega': np.nan,
                                'theta': np.nan, 'rho': np.nan
                            })
                    
                    greeks_df = pd.DataFrame(greeks_list)
                    puts_out = pd.concat([puts_out, greeks_df], axis=1)
                
                rows.append(puts_out)
                
        except Exception as e:
            print(f"[{symbol}] failed fetching expiration {exp}: {e}")
            continue

    if rows:
        result = pd.concat(rows, ignore_index=True)
        # Record underlying price used for Greeks
        if include_greeks and underlying_price is not None:
            result["underlying_price"] = underlying_price
        return result
    
    # Return empty DataFrame with appropriate columns
    base_cols = ["symbol", "date", "expiration", "strike", "type", "bid", "ask", "close", "implied_volatility"]
    if include_greeks:
        base_cols.extend(["delta", "gamma", "vega", "theta", "rho", "underlying_price"])
    return pd.DataFrame(columns=base_cols)

def fetch_underlying_close(symbol: str) -> pd.DataFrame:
    t = yf.Ticker(symbol)
    hist = t.history(period="5d", interval="1d", auto_adjust=False)
    if hist.empty:
        return pd.DataFrame(columns=["symbol", "date", "close"])
    last = hist.tail(1).copy()
    return pd.DataFrame({
        "symbol": [symbol],
        "date": [pd.to_datetime(last.index[-1]).normalize()],
        "close": [float(last["Close"].iloc[-1])],
    })

def snapshot_once(symbols: list[str], out_dir: Path, max_expirations: int | None, sleep_s: float = 1.0) -> None:
    out_dir.mkdir(parents=True, exist_ok=True)
    snap_day = pd.Timestamp.now(tz="America/New_York").date()
    day_dir = out_dir / f"{snap_day}"
    day_dir.mkdir(parents=True, exist_ok=True)

    for sym in symbols:
        print(f"Snapshot {sym}...", flush=True)
        opt_df = fetch_yf_options(sym, max_expirations=max_expirations)
        und_df = fetch_underlying_close(sym)

        if not opt_df.empty:
            opt_path = day_dir / f"options_{sym}_{snap_day}.csv"   # was .parquet
            opt_df.to_csv(opt_path, index=False)
            print(f"wrote {opt_path} ({len(opt_df)} rows)", flush=True)
        else:
            print("no options data", flush=True)

        if not und_df.empty:
            und_path = day_dir / f"underlying_{sym}_{snap_day}.csv"  # was .parquet
            und_df.to_csv(und_path, index=False)
            print(f"wrote {und_path}", flush=True)
        else:
            print("no underlying data", flush=True)

        time.sleep(sleep_s)

def main():
    ap = argparse.ArgumentParser(description="Daily options snapshot job (yfinance).")
    ap.add_argument("-s", "--symbols", required=True, help="Comma-separated symbols, e.g., AAPL,SPY,MSFT")
    ap.add_argument("--out", default="data/options_snapshots", help="Output directory")
    ap.add_argument("--max-expirations", type=int, default=6, help="Max expirations per symbol")
    ap.add_argument("--schedule", action="store_true", help="Run daily at --time")
    ap.add_argument("--time", default="16:15", help="Local time HH:MM (24h) to run when --schedule is used")
    args = ap.parse_args()

    symbols = [s.strip().upper() for s in args.symbols.split(",") if s.strip()]
    out_dir = Path(args.out).expanduser().resolve()

    if not args.schedule:
        print(f"Running once for symbols: {', '.join(symbols)} -> {out_dir}", flush=True)
        snapshot_once(symbols, out_dir, args.max_expirations)
        return

     # Lightweight scheduler loop (process must stay running)
    print(f"Scheduling daily snapshots at {args.time} local time for: {', '.join(symbols)} -> {out_dir}", flush=True)
    hh, mm = map(int, args.time.split(":"))
    # compute first run
    next_run = datetime.now().replace(hour=hh, minute=mm, second=0, microsecond=0)
    if datetime.now() >= next_run:
        next_run = next_run + timedelta(days=1)
    try:
        while True:
            now = datetime.now()
            wait_s = (next_run - now).total_seconds()
            if wait_s > 0:
                print(f"Next run at {next_run.strftime('%Y-%m-%d %H:%M')}. Sleeping {int(wait_s)}s...", flush=True)
                time.sleep(wait_s)
            try:
                snapshot_once(symbols, out_dir, args.max_expirations)
            except Exception as e:
                print(f"Snapshot error: {e}", flush=True)
            # schedule next day
            next_run = next_run + timedelta(days=1)
    except KeyboardInterrupt:
        print("Scheduler stopped by user.", flush=True)

if __name__ == "__main__":
    main()