import numpy as np
import pandas as pd

def compare_option_returns_to_underlying_move_prob(
    options: pd.DataFrame,
    underlying: pd.DataFrame,
    n: int,
    option_price_col: str = "close",
    option_date_col: str = "date",
    strike_col: str = "strike",
    expiration_col: str = "expiration",
    underlying_price_col: str = "close",
    underlying_date_col: str = "date",
    abs_move: bool = True,
) -> pd.DataFrame:
    """
    For each option row, compute:
      - n-day forward option return
      - n-day underlying move for the same window
      - empirical probability that an n-day underlying move is at least this large (over entire sample)

    Args:
        options: Option price history with columns [date, expiration, strike, close]
        underlying: Underlying price history with columns [date, close]
        n: Horizon in trading days
        abs_move: If True, compare absolute underlying moves; if False, signed

    Returns:
        DataFrame with per-window results:
          ['date','date_fwd','expiration','strike',
           'opt_price','opt_price_fwd','opt_ret_n',
           'under_price','under_price_fwd','under_ret_n','under_move_metric',
           'prob_under_move_ge']
    """
    if n <= 0:
        raise ValueError("n must be positive")

    # Normalize types and sort
    options = options.copy()
    underlying = underlying.copy()
    options[option_date_col] = pd.to_datetime(options[option_date_col])
    underlying[underlying_date_col] = pd.to_datetime(underlying[underlying_date_col])
    options = options.sort_values([strike_col, expiration_col, option_date_col])
    underlying = underlying.sort_values(underlying_date_col)

    # Underlying n-day forward returns and move metric
    under = underlying[[underlying_date_col, underlying_price_col]].copy()
    under["under_price_fwd"] = under[underlying_price_col].shift(-n)
    under["under_ret_n"] = under["under_price_fwd"] / under[underlying_price_col] - 1.0
    under["under_move_metric"] = under["under_ret_n"].abs() if abs_move else under["under_ret_n"]

    under_moves = under["under_move_metric"].dropna().values
    if under_moves.size == 0:
        raise ValueError("Not enough underlying data to compute n-day moves.")

    # Pre-sort moves for fast tail probability queries
    under_moves_sorted = np.sort(under_moves)

    def tail_prob_ge(x: np.ndarray) -> np.ndarray:
        # P(M >= x) using binary search over sorted sample
        idx = np.searchsorted(under_moves_sorted, x, side="left")
        return (under_moves_sorted.size - idx) / under_moves_sorted.size

    # Align option rows to underlying rows by date
    merged = options.merge(
        under[[underlying_date_col, underlying_price_col, "under_ret_n", "under_move_metric", "under_price_fwd"]],
        left_on=option_date_col,
        right_on=underlying_date_col,
        how="inner",
    )

    # Compute option n-day forward price/return within each contract
    merged["opt_price_fwd"] = (
        merged.groupby([strike_col, expiration_col])[option_price_col].shift(-n)
    )
    merged["date_fwd"] = (
        merged.groupby([strike_col, expiration_col])[option_date_col].shift(-n)
    )

    # Drop windows that extend past expiration or lack forward data
    if expiration_col in merged.columns:
        merged = merged[(~merged["date_fwd"].isna()) & (merged["date_fwd"] <= merged[expiration_col])]

    merged["opt_ret_n"] = merged["opt_price_fwd"] / merged[option_price_col] - 1.0
    merged = merged.dropna(subset=["opt_ret_n", "under_move_metric"])

    # Probability that an n-day underlying move is at least as large as this window's move
    merged["prob_under_move_ge"] = tail_prob_ge(merged["under_move_metric"].values)

    # Clean columns
    merged = merged.rename(columns={
        option_date_col: "date",
        option_price_col: "opt_price",
        underlying_price_col: "under_price",
    })

    cols = [
        "date", "date_fwd", strike_col, expiration_col,
        "opt_price", "opt_price_fwd", "opt_ret_n",
        "under_price", "under_price_fwd", "under_ret_n", "under_move_metric",
        "prob_under_move_ge",
    ]
    cols = [c for c in cols if c in merged.columns]
    return merged[cols].sort_values(["date", strike_col, expiration_col])

# ...existing code...

def evaluate_option_target_return_prob(
    options: pd.DataFrame,
    underlying: pd.DataFrame,
    n: int,
    target_ret: float = 1.0,
    option_price_col: str = "close",
    option_date_col: str = "date",
    strike_col: str = "strike",
    expiration_col: str = "expiration",
    underlying_price_col: str = "close",
    underlying_date_col: str = "date",
    abs_move: bool = True,
) -> pd.DataFrame:
    """
    For each option start date (per contract), find whether the option hits a target
    return (e.g., 100%) within n trading days (and before expiration).
    If hit, record the underlying move at the hit and the empirical probability that
    an n-day underlying move is at least that large.

    Returns a per-start-row DataFrame with:
      ['date','date_hit','days_to_hit','expiration','strike',
       'opt_price','target_price','hit','under_price','under_price_hit',
       'under_ret_hit','under_move_metric_hit','prob_under_move_ge']

    Notes:
      - Uses observed option prices (no model) to find first passage to target.
      - Empirical probability is based on the distribution of |n-day underlying returns|
        over the entire dataset (or signed if abs_move=False).
    """
    if n <= 0:
        raise ValueError("n must be positive")

    options = options.copy()
    underlying = underlying.copy()

    # Normalize and sort
    options[option_date_col] = pd.to_datetime(options[option_date_col])
    options[expiration_col] = pd.to_datetime(options[expiration_col])
    underlying[underlying_date_col] = pd.to_datetime(underlying[underlying_date_col])

    options = options.sort_values([strike_col, expiration_col, option_date_col]).reset_index(drop=True)
    underlying = underlying.sort_values(underlying_date_col).reset_index(drop=True)

    # Map underlying price by date for quick lookup
    under_map = dict(zip(underlying[underlying_date_col].values, underlying[underlying_price_col].values))

    # Build empirical distribution of n-day underlying moves
    under = underlying[[underlying_date_col, underlying_price_col]].copy()
    under["under_price_fwd"] = under[underlying_price_col].shift(-n)
    under["under_ret_n"] = under["under_price_fwd"] / under[underlying_price_col] - 1.0
    under["under_move_metric"] = under["under_ret_n"].abs() if abs_move else under["under_ret_n"]
    under_moves = under["under_move_metric"].dropna().values
    if under_moves.size == 0:
        raise ValueError("Not enough underlying data to compute n-day moves.")
    under_moves_sorted = np.sort(under_moves)

    def tail_prob_ge(x: np.ndarray) -> np.ndarray:
        # P(M >= x), binary search over sorted empirical sample
        idx = np.searchsorted(under_moves_sorted, x, side="left")
        return (under_moves_sorted.size - idx) / under_moves_sorted.size

    out_rows = []

    # Iterate per-contract to respect expiration and continuity
    for (strike, exp), grp in options.groupby([strike_col, expiration_col], sort=False):
        g = grp.sort_values(option_date_col).reset_index(drop=True)
        dates = g[option_date_col].values
        prices = g[option_price_col].values

        # Precompute last usable index per row (bounded by n and expiration)
        # Find the last index in this group whose date <= expiration for each start
        # (group shares same expiration, but rows can end earlier due to missing dates)
        last_idx_in_group = len(g) - 1
        # For quick date -> index lookup within group
        idx_by_date = {d: i for i, d in enumerate(dates)}

        for i in range(len(g)):
            start_date = dates[i]
            start_price = prices[i]
            if pd.isna(start_price):
                continue

            target_price = (1.0 + target_ret) * start_price
            # Max end by n steps
            max_j = min(i + n, last_idx_in_group)

            # Cut off by expiration date
            # Find greatest j <= max_j with date <= expiration
            # (dates are sorted ascending)
            j_end = i
            for j in range(i + 1, max_j + 1):
                if g.at[j, expiration_col] < dates[j]:
                    # Shouldn't happen if expiration is constant; keep safety
                    break
                if dates[j] <= g.at[j, expiration_col] and dates[j] <= exp:
                    j_end = j
                else:
                    break

            # Scan for first passage to target
            hit = False
            hit_idx = None
            for j in range(i + 1, j_end + 1):
                p = prices[j]
                if not pd.isna(p) and p >= target_price:
                    hit = True
                    hit_idx = j
                    break

            under_start = under_map.get(start_date, np.nan)
            if hit:
                date_hit = dates[hit_idx]
                days_to_hit = int(hit_idx - i)
                under_hit = under_map.get(date_hit, np.nan)
                if not (pd.isna(under_start) or pd.isna(under_hit)):
                    under_ret_hit = under_hit / under_start - 1.0
                    move_metric = abs(under_ret_hit) if abs_move else under_ret_hit
                    prob_ge = float(tail_prob_ge(np.array([move_metric]))[0])
                else:
                    under_ret_hit = np.nan
                    move_metric = np.nan
                    prob_ge = np.nan
            else:
                date_hit = pd.NaT
                days_to_hit = np.nan
                under_hit = np.nan
                under_ret_hit = np.nan
                move_metric = np.nan
                prob_ge = np.nan

            out_rows.append({
                "date": start_date,
                "date_hit": date_hit,
                "days_to_hit": days_to_hit,
                expiration_col: exp,
                strike_col: strike,
                "opt_price": start_price,
                "target_price": target_price,
                "hit": bool(hit),
                "under_price": under_start,
                "under_price_hit": under_hit,
                "under_ret_hit": under_ret_hit,
                "under_move_metric_hit": move_metric,
                "prob_under_move_ge": prob_ge,
            })

    result = pd.DataFrame(out_rows).sort_values(["date", strike_col, expiration_col]).reset_index(drop=True)
    return result