#!/usr/bin/env python3
"""
bulk_download_per_symbol.py

Initial bulk downloader: fetch ~3 years of daily OHLCV for every symbol in market_caps_large.json
and write one parquet file per symbol to data/by_symbol/<SYMBOL>.parquet

Updated to handle yfinance returning MultiIndex columns (tuple column names).
"""

from __future__ import annotations

import json
import logging
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import List, Any

import pandas as pd
import yfinance as yf
from tqdm import tqdm

# -------------- CONFIG --------------
# MARKET_CAPS_JSON = "market_caps_large.json"
MARKET_CAPS_JSON = "market_caps_candidates.json"
OUT_DIR = Path("data/by_symbol")
YEARS_BACK = 3
BATCH_SLEEP = 0.6       # seconds between requests (tweak to respect rate limits)
MAX_RETRIES = 3
RETRY_SLEEP = 2.0       # base backoff seconds
BAD_SYMBOLS_LOG = "bad_symbols.log"
ERROR_LOG = "download_errors.log"
OUT_DIR.mkdir(parents=True, exist_ok=True)
# ------------------------------------

# Setup logging
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    handlers=[
        logging.FileHandler(ERROR_LOG),
        logging.StreamHandler()
    ]
)
logger = logging.getLogger("bulk_downloader")


# ----------------- Helpers -----------------
def load_symbols(path: str) -> List[str]:
    """
    Return a list of normalized symbol strings from market_caps_large.json.

    Accepts JSON that is:
      - a dict: {"HDFCBANK": 1234, ...}
      - a list of strings: ["HDFCBANK", ...]
      - a list of tuples/lists: [["HDFCBANK", 123], ...] or [("HDFCBANK", 123), ...]
    """
    with open(path, "r") as f:
        obj = json.load(f)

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
        raise ValueError("Unsupported market_caps_large.json format")

    # convert to strings, strip whitespace, drop empty entries
    cleaned = [str(s).strip() for s in syms if s is not None and str(s).strip() != ""]
    return cleaned


def normalize_symbol(sym: Any) -> str:
    """
    Return a plain string symbol (handles tuple/list inputs).
    If sym is tuple/list we pick the first element (coercion).
    """
    if isinstance(sym, (list, tuple)):
        s = sym[0]
    else:
        s = sym
    return str(s).strip()


def ticker_for_yahoo(sym: Any) -> str:
    """
    Convert normalized symbol to yahoo ticker for yfinance.
    - If symbol already contains a dot (e.g. '.NS', '.BO') leave as-is.
    - Otherwise append '.NS' (assumes NSE tickers). Adjust if needed.
    """
    s = normalize_symbol(sym)
    if "." in s:
        return s
    return s + ".NS"


def fetch_with_retry_guarded(ticker_or_raw: Any, start: str, end: str, max_retries: int = MAX_RETRIES):
    """
    Guarded fetch that ensures ticker passed to yfinance is a string.
    If the argument is a tuple/list, attempts to coerce using [0].
    Returns a DataFrame or None if fetch failed/was refused.
    """
    # Ensure we have a string ticker to call yfinance with
    if isinstance(ticker_or_raw, (list, tuple)):
        coerced = str(ticker_or_raw[0])
        logging_msg = f"Coerced ticker from tuple/list: {repr(ticker_or_raw)} -> {coerced}"
        logger.warning(logging_msg)
        # write to bad_symbols.log so you can inspect later
        with open(BAD_SYMBOLS_LOG, "a") as fh:
            fh.write(f"{datetime.now().isoformat()} - coerced {repr(ticker_or_raw)} -> {coerced}\n")
        ticker = coerced
    elif isinstance(ticker_or_raw, str):
        ticker = ticker_or_raw
    else:
        # can't coerce
        with open(BAD_SYMBOLS_LOG, "a") as fh:
            fh.write(f"{datetime.now().isoformat()} - refusing to call: {repr(ticker_or_raw)}\n")
        logger.error(f"Refusing to call yfinance; ticker is not string/list/tuple and cannot coerce: {repr(ticker_or_raw)}")
        return None

    attempt = 0
    while True:
        try:
            df = yf.download(ticker, start=start, end=end, progress=False, auto_adjust=False)
            return df
        except Exception as e:
            attempt += 1
            if attempt >= max_retries:
                logger.error(f"Final failure fetching {ticker} after {attempt} attempts: {e}")
                return None
            sleep_for = RETRY_SLEEP * (2 ** (attempt - 1))
            logger.warning(f"Fetch failed for {ticker} (attempt {attempt}/{max_retries}), sleeping {sleep_for}s: {e}")
            time.sleep(sleep_for)


def _flatten_multiindex_columns_select_ticker(df: pd.DataFrame, expected_ticker: str) -> pd.DataFrame:
    """
    When yfinance returns MultiIndex columns, try to select columns that correspond
    to the expected_ticker (level=1). If found, return that subset with flattened columns.
    Otherwise, fall back to taking the first level name for each column (flatten).
    """
    cols = df.columns
    if not isinstance(cols, pd.MultiIndex):
        return df

    # try to find columns where second level == expected_ticker (or endswith expected_ticker)
    try:
        level_values = cols.get_level_values(1)
        # check if expected_ticker appears in level 1
        matches = [i for i, v in enumerate(level_values) if str(v) == expected_ticker or str(v).endswith(expected_ticker)]
        if matches:
            # select those columns
            # build a list of pairs to select
            selected_pairs = [cols[i] for i in matches]
            df_sel = df.loc[:, selected_pairs]
            # after selection, columns still MultiIndex but second level should be same ticker;
            # flatten to first level (Open, High, ...)
            df_sel.columns = [c[0] if isinstance(c, tuple) else c for c in df_sel.columns]
            return df_sel
    except Exception:
        # move to fallback
        pass

    # fallback: flatten by taking first element of tuple
    logger.warning("yfinance returned MultiIndex columns but couldn't find expected ticker; flattening by first level")
    df_flat = df.copy()
    df_flat.columns = [c[0] if isinstance(c, tuple) else c for c in df_flat.columns]
    return df_flat


def prepare_df_for_save(sym: Any, df: pd.DataFrame | None) -> pd.DataFrame | None:
    """Normalize yfinance DataFrame into consistent schema for parquet storage.
    Handles MultiIndex columns returned by yfinance.
    """
    if df is None or df.empty:
        return None

    expected_ticker = ticker_for_yahoo(sym)
    # If MultiIndex columns, try to select the expected ticker columns or flatten
    if isinstance(df.columns, pd.MultiIndex):
        df = _flatten_multiindex_columns_select_ticker(df, expected_ticker)

    # If there is still any non-string column (very defensive), coerce names to string
    df.columns = [str(c) for c in df.columns]

    # rename standard columns if present
    # yfinance may return 'Adj Close' or 'Adj_Close' etc; map accordingly
    rename_map = {}
    for c in df.columns:
        lower = c.lower()
        if lower in ("date", "index"):
            rename_map[c] = "date"
        elif "adj" in lower and "close" in lower:
            rename_map[c] = "adjusted_close"
        elif lower == "close":
            rename_map[c] = "close"
        elif lower == "open":
            rename_map[c] = "open"
        elif lower == "high":
            rename_map[c] = "high"
        elif lower == "low":
            rename_map[c] = "low"
        elif "volume" in lower:
            rename_map[c] = "volume"
    if rename_map:
        df = df.rename(columns=rename_map)

    # If Date is index, reset it
    if isinstance(df.index, pd.DatetimeIndex) and "date" not in df.columns:
        df = df.reset_index()

    # now standardize the column names to snake case
    df.columns = [c.lower().replace(" ", "_") for c in df.columns]

    # ensure presence of expected fields
    for col in ("open", "high", "low", "close", "adjusted_close", "volume"):
        if col not in df.columns:
            df[col] = pd.NA

    df["symbol"] = normalize_symbol(sym)
    df["source"] = "yfinance"
    df["updated_at"] = pd.Timestamp.now(tz=timezone.utc)

    # ensure date column is named 'date' and is datetime
    if "date" in df.columns:
        df["date"] = pd.to_datetime(df["date"]).dt.normalize()
    else:
        # if no date column even after attempts, abort this row
        logger.error(f"Failed to find a date column for {sym}; skipping")
        with open(BAD_SYMBOLS_LOG, "a") as fh:
            fh.write(f"{datetime.now().isoformat()} - missing_date {sym}\n")
        return None

    df = df[["symbol", "date", "open", "high", "low", "close", "adjusted_close", "volume", "source", "updated_at"]]
    return df


def write_parquet_symbol(sym: str, df: pd.DataFrame):
    """Write or merge DataFrame into data/by_symbol/<SYM>.parquet with dedupe by date."""
    path = OUT_DIR / f"{sym}.parquet"
    try:
        if path.exists():
            old = pd.read_parquet(path)
            combined = pd.concat([old, df], ignore_index=True)
            combined = combined.drop_duplicates(subset=["date"]).sort_values("date").reset_index(drop=True)
            combined.to_parquet(path, index=False, compression="snappy")
        else:
            df.to_parquet(path, index=False, compression="snappy")
    except Exception as e:
        # backup the new chunk to help debugging
        backup = OUT_DIR / f"{sym}.parquet.failed_write.bak"
        try:
            df.to_parquet(backup, index=False, compression="snappy")
        except Exception:
            logger.exception(f"Failed to write backup for {sym}: {e}")
        logger.exception(f"Failed merging/writing {path}: {e}")
        raise


# ----------------- Main -----------------
def main():
    syms = load_symbols(MARKET_CAPS_JSON)
    if not syms:
        logger.error("No symbols found. Exiting.")
        return

    preview = [ticker_for_yahoo(s) for s in syms[:8]]
    logger.info(f"Found {len(syms)} symbols. Example tickers: {preview}")

    end = datetime.now(tz=timezone.utc).date()
    start = end - timedelta(days=YEARS_BACK * 365 + 30)  # cushion
    start_iso = start.isoformat()
    end_iso = end.isoformat()

    for raw_sym in tqdm(syms, desc="symbols"):
        sym = normalize_symbol(raw_sym)
        ticker = ticker_for_yahoo(sym)

        # defensive check: ensure ticker is string before calling fetch
        if not isinstance(ticker, str):
            msg = f"Skipping {sym} because ticker is not a string: {repr(ticker)}"
            logger.error(msg)
            with open(BAD_SYMBOLS_LOG, "a") as fh:
                fh.write(f"{datetime.now().isoformat()} - skip not-a-string: {repr(ticker)}\n")
            continue

        try:
            # call guarded fetch (coerces lists/tuples and logs)
            df_raw = fetch_with_retry_guarded(ticker, start_iso, end_iso)
            df = prepare_df_for_save(sym, df_raw)
            if df is None or df.empty:
                logger.info(f"No data for {sym} ({ticker})")
                with open(BAD_SYMBOLS_LOG, "a") as fh:
                    fh.write(f"{datetime.now().isoformat()} - no_data {sym} ({ticker})\n")
            else:
                write_parquet_symbol(sym, df)
                logger.info(f"Wrote {sym} rows={len(df)}")
        except Exception as e:
            logger.exception(f"Error processing {sym}: {e}")
            with open(ERROR_LOG, "a") as fh:
                fh.write(f"{datetime.now().isoformat()} - error {sym} {repr(e)}\n")
        time.sleep(BATCH_SLEEP)


if __name__ == "__main__":
    main()
