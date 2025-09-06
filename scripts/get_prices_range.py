#!/usr/bin/env python3
"""
get_prices_range.py

Test utility: fetch daily OHLCV for given symbols and date range.
- Prefer local files in data/by_symbol/<SYMBOL>.parquet if present.
- Otherwise fetch from yfinance for the requested date window.
- Outputs a tidy DataFrame and optionally writes to CSV/Parquet.

Usage examples:
# 1) Get INFY and HDFCBANK for last 30 days and print
python get_prices_range.py --symbols INFY,HDFCBANK --start 2025-08-01 --end 2025-09-04

# 2) Get all symbols in market_caps_large.json for a range and save to CSV
python get_prices_range.py --all --start 2025-01-01 --end 2025-09-04 --out results.csv

# 3) Get single symbol and save parquet
python get_prices_range.py --symbols TCS --start 2024-01-01 --end 2024-12-31 --out tcs_2024.parquet
"""

from __future__ import annotations
import argparse
import json
from datetime import datetime
from pathlib import Path
from typing import List

import pandas as pd
import yfinance as yf

DATA_DIR = Path("data/by_symbol")
MARKET_CAPS_JSON = "market_caps_large.json"
CANDIDATES_JSON = "market_caps_candidates.json"


def load_symbols_from_file(path: str) -> List[str]:
    p = Path(path)
    if not p.exists():
        return []
    obj = json.load(open(p, "r"))
    if isinstance(obj, dict):
        syms = list(obj.keys())
    elif isinstance(obj, list):
        syms = []
        for v in obj:
            if isinstance(v, (list, tuple)) and len(v) >= 1:
                syms.append(v[0])
            else:
                syms.append(v)
    else:
        raise ValueError(f"Unsupported JSON format in {path}")
    return [str(s).strip() for s in syms if s is not None and str(s).strip() != ""]


def gather_all_symbols() -> List[str]:
    seen = []
    for fname in (MARKET_CAPS_JSON, CANDIDATES_JSON):
        syms = load_symbols_from_file(fname)
        for s in syms:
            if s not in seen:
                seen.append(s)
    return seen


def normalize_symbol(sym: str) -> str:
    return str(sym).strip()


def ticker_for_yahoo(sym: str) -> str:
    s = normalize_symbol(sym)
    # assume NSE unless suffix present
    return s if "." in s else s + ".NS"


def _flatten_multiindex_columns_select_ticker(df: pd.DataFrame, expected_ticker: str) -> pd.DataFrame:
    if not isinstance(df.columns, pd.MultiIndex):
        return df
    try:
        level_values = df.columns.get_level_values(1)
        matches = [i for i, v in enumerate(level_values) if str(v) == expected_ticker or str(v).endswith(expected_ticker)]
        if matches:
            selected_pairs = [df.columns[i] for i in matches]
            df_sel = df.loc[:, selected_pairs]
            df_sel.columns = [c[0] if isinstance(c, tuple) else c for c in df_sel.columns]
            return df_sel
    except Exception:
        pass
    # fallback: flatten first level
    df_flat = df.copy()
    df_flat.columns = [c[0] if isinstance(c, tuple) else c for c in df_flat.columns]
    return df_flat


def read_local_parquet(sym: str, start: str, end: str) -> pd.DataFrame | None:
    path = DATA_DIR / f"{sym}.parquet"
    if not path.exists():
        return None
    try:
        df = pd.read_parquet(path)
    except Exception:
        # If parquet is corrupted, return None so we fetch remotely
        return None
    # ensure date column
    if "date" in df.columns:
        df["date"] = pd.to_datetime(df["date"]).dt.normalize()
    else:
        # maybe index is datetime
        if isinstance(df.index, pd.DatetimeIndex):
            df = df.reset_index()
            df["date"] = pd.to_datetime(df["date"]).dt.normalize()
        else:
            return None
    # filter range (inclusive)
    mask = (df["date"] >= pd.to_datetime(start)) & (df["date"] <= pd.to_datetime(end))
    out = df.loc[mask, ["symbol", "date", "open", "high", "low", "close", "adjusted_close", "volume"]].copy()
    return out


def fetch_remote(sym: str, start: str, end: str) -> pd.DataFrame | None:
    ticker = ticker_for_yahoo(sym)
    # yfinance end is exclusive; add one day to include end date
    # but yfinance accepts end as inclusive when using .download; still safer to add one day sometimes.
    try:
        df = yf.download(ticker, start=start, end=end, progress=False, auto_adjust=False)
    except Exception:
        return None
    if df is None or df.empty:
        return None
    if isinstance(df.columns, pd.MultiIndex):
        df = _flatten_multiindex_columns_select_ticker(df, ticker)
    # reset index if needed
    if isinstance(df.index, pd.DatetimeIndex):
        df = df.reset_index().rename(columns={"Date": "date"})
    # standardize columns, ensure names
    cols = {c: c for c in df.columns}
    for c in df.columns:
        lc = str(c).lower()
        if "adj" in lc and "close" in lc:
            cols[c] = "adjusted_close"
        elif lc == "close":
            cols[c] = "close"
        elif lc == "open":
            cols[c] = "open"
        elif lc == "high":
            cols[c] = "high"
        elif lc == "low":
            cols[c] = "low"
        elif "volume" in lc:
            cols[c] = "volume"
    df = df.rename(columns=cols)
    # ensure date column
    if "date" not in df.columns and isinstance(df.index, pd.DatetimeIndex):
        df = df.reset_index()
    if "date" in df.columns:
        df["date"] = pd.to_datetime(df["date"]).dt.normalize()
    else:
        return None
    df["symbol"] = normalize_symbol(sym)
    # pick only expected columns, fill missing with NA
    for col in ("open", "high", "low", "close", "adjusted_close", "volume"):
        if col not in df.columns:
            df[col] = pd.NA
    out = df[["symbol", "date", "open", "high", "low", "close", "adjusted_close", "volume"]].copy()
    # filter range
    mask = (out["date"] >= pd.to_datetime(start)) & (out["date"] <= pd.to_datetime(end))
    out = out.loc[mask]
    return out


def get_prices(symbols: List[str], start: str, end: str, fetch_remote_if_missing: bool = True) -> pd.DataFrame:
    rows = []
    for sym in symbols:
        sym = normalize_symbol(sym)
        df_local = read_local_parquet(sym, start, end)
        if df_local is not None and not df_local.empty:
            rows.append(df_local)
            continue
        if fetch_remote_if_missing:
            df_remote = fetch_remote(sym, start, end)
            if df_remote is not None and not df_remote.empty:
                rows.append(df_remote)
                continue
        # if neither local nor remote present, record empty result (skip)
    if not rows:
        return pd.DataFrame(columns=["symbol", "date", "open", "high", "low", "close", "adjusted_close", "volume"])
    result = pd.concat(rows, ignore_index=True)
    result = result.sort_values(["symbol", "date"]).reset_index(drop=True)
    return result


def parse_args():
    p = argparse.ArgumentParser(description="Get historical daily prices for given symbols and date range.")
    group = p.add_mutually_exclusive_group(required=True)
    group.add_argument("--symbols", type=str, help="Comma-separated symbols (e.g. INFY,HDFCBANK)")
    group.add_argument("--all", action="store_true", help="Use all symbols from market_caps_large.json (+ candidates if present)")
    p.add_argument("--start", required=True, help="Start date (YYYY-MM-DD)")
    p.add_argument("--end", required=True, help="End date (YYYY-MM-DD)")
    p.add_argument("--out", help="Optional output filename (csv or parquet). If omitted, prints head to console.")
    return p.parse_args()


def main():
    args = parse_args()
    if args.all:
        symbols = gather_all_symbols()
    else:
        symbols = [s.strip() for s in args.symbols.split(",") if s.strip()]
    print(f"Fetching {len(symbols)} symbols from {args.start} to {args.end} ...")
    df = get_prices(symbols, args.start, args.end)
    if args.out:
        out = Path(args.out)
        if out.suffix.lower() in (".parquet", ".pq"):
            df.to_parquet(out, index=False, compression="snappy")
            print(f"Wrote {len(df)} rows to {out}")
        else:
            df.to_csv(out, index=False)
            print(f"Wrote {len(df)} rows to {out}")
    else:
        # print overview
        print(df.head(40).to_string(index=False))
        print()
        print("Total rows:", len(df))
        if not df.empty:
            print("Date range in result:", df["date"].min(), "->", df["date"].max())


if __name__ == "__main__":
    main()
