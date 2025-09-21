#!/usr/bin/env python3
"""
daily_update_per_symbol.py

Nightly updater: fetch the latest close (last 3 trading days) for every symbol found in
- market_caps_large.json
- market_caps_candidates.json (optional)

Appends (dedupe by date) to data/by_symbol/<SYMBOL>.parquet.

Logs:
 - bad_symbols.log       (coercions / missing data)
 - daily_update_errors.log
 - ingestion_log.csv     (CSV with run summary per symbol)
"""

from __future__ import annotations

import csv
import json
import logging
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, List, Set

import pandas as pd
import yfinance as yf
from tqdm import tqdm


# ---------- CONFIG ----------
MARKET_CAPS_JSON = "market_caps_large.json"
CANDIDATES_JSON = "market_caps_candidates.json"
OUT_DIR = Path("data/by_symbol")
OUT_DIR.mkdir(parents=True, exist_ok=True)
BATCH_SLEEP = 0.2        # seconds between requests
MAX_RETRIES = 3
RETRY_SLEEP = 1.0
BAD_SYMBOLS_LOG = "logs/bad_symbols.log"
ERROR_LOG = "logs/daily_update_errors.log"
INGESTION_LOG = "logs/ingestion_log.csv"
# ----------------------------

# logging
Path("logs").mkdir(parents=True, exist_ok=True)

# logging
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    handlers=[logging.FileHandler(ERROR_LOG), logging.StreamHandler()]
)
logger = logging.getLogger("daily_updater")



# ---------- helpers ----------
def load_symbols_from_file(path: str) -> List[str]:
    """Load symbols robustly from a JSON file (dict, list-of-strings, list-of-(sym,cap))."""
    p = Path(path)
    if not p.exists():
        return []
    with open(p, "r") as f:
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
        raise ValueError(f"Unsupported JSON format in {path}")
    return [str(s).strip() for s in syms if s is not None and str(s).strip() != ""]


def load_all_symbols() -> List[str]:
    """Load and return union of large caps + candidates (de-duplicated preserving order)."""
    seen: Set[str] = set()
    order: List[str] = []
    for fname in (MARKET_CAPS_JSON, CANDIDATES_JSON):
        p = Path(fname)
        if not p.exists():
            continue
        syms = load_symbols_from_file(fname)
        for s in syms:
            if s not in seen:
                seen.add(s)
                order.append(s)
    return order


def normalize_symbol(sym: Any) -> str:
    """Return plain string symbol; if list/tuple, take first element (coercion)."""
    if isinstance(sym, (list, tuple)):
        s = sym[0]
    else:
        s = sym
    return str(s).strip()


def ticker_for_yahoo(sym: Any) -> str:
    """Return yahoo-style ticker. Add .NS if no dot present (assumes NSE)."""
    s = normalize_symbol(sym)
    return s if "." in s else s + ".NS"


def fetch_with_retry_guarded(ticker_or_raw: Any, period: str = "3d", max_retries: int = MAX_RETRIES):
    """
    Fetch last `period` data from yfinance for ticker_or_raw.
    If ticker_or_raw is list/tuple, coerce and log it to bad_symbols.log.
    Returns DataFrame or None.
    """
    if isinstance(ticker_or_raw, (list, tuple)):
        coerced = str(ticker_or_raw[0])
        logger.warning(f"Coerced ticker from tuple/list: {repr(ticker_or_raw)} -> {coerced}")
        with open(BAD_SYMBOLS_LOG, "a") as fh:
            fh.write(f"{datetime.now().isoformat()} - coerced {repr(ticker_or_raw)} -> {coerced}\n")
        ticker = coerced
    elif isinstance(ticker_or_raw, str):
        ticker = ticker_or_raw
    else:
        with open(BAD_SYMBOLS_LOG, "a") as fh:
            fh.write(f"{datetime.now().isoformat()} - refusing to call: {repr(ticker_or_raw)}\n")
        logger.error(f"Refusing to call yfinance; ticker invalid: {repr(ticker_or_raw)}")
        return None

    attempt = 0
    while True:
        try:
            df = yf.download(ticker, period=period, progress=False, auto_adjust=False)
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
    """When yfinance returns MultiIndex columns, try to select expected ticker or flatten."""
    cols = df.columns
    if not isinstance(cols, pd.MultiIndex):
        return df
    try:
        level_values = cols.get_level_values(1)
        matches = [i for i, v in enumerate(level_values) if str(v) == expected_ticker or str(v).endswith(expected_ticker)]
        if matches:
            selected_pairs = [cols[i] for i in matches]
            df_sel = df.loc[:, selected_pairs]
            df_sel.columns = [c[0] if isinstance(c, tuple) else c for c in df_sel.columns]
            return df_sel
    except Exception:
        pass
    logger.warning("yfinance returned MultiIndex columns but couldn't match ticker; flattening by first level")
    df_flat = df.copy()
    df_flat.columns = [c[0] if isinstance(c, tuple) else c for c in df_flat.columns]
    return df_flat


def prepare_single_latest(sym: Any, df: pd.DataFrame | None) -> pd.DataFrame | None:
    """Normalize df, pick the latest row, return single-row DataFrame matching write schema or None."""
    if df is None or df.empty:
        return None
    expected_ticker = ticker_for_yahoo(sym)
    if isinstance(df.columns, pd.MultiIndex):
        df = _flatten_multiindex_columns_select_ticker(df, expected_ticker)
    # ensure columns are strings
    df.columns = [str(c) for c in df.columns]
    # rename common columns
    rename_map = {}
    for c in df.columns:
        lower = c.lower()
        if "adj" in lower and "close" in lower:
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
    if isinstance(df.index, pd.DatetimeIndex) and "date" not in df.columns:
        df = df.reset_index()
    df.columns = [c.lower().replace(" ", "_") for c in df.columns]
    for col in ("open", "high", "low", "close", "adjusted_close", "volume"):
        if col not in df.columns:
            df[col] = pd.NA
    df["symbol"] = normalize_symbol(sym)
    df["source"] = "yfinance"
    df["updated_at"] = pd.Timestamp.now(tz=timezone.utc)
    if "date" not in df.columns:
        logger.error(f"Missing date column for {sym}; skipping")
        with open(BAD_SYMBOLS_LOG, "a") as fh:
            fh.write(f"{datetime.now().isoformat()} - missing_date {sym}\n")
        return None
    df["date"] = pd.to_datetime(df["date"]).dt.normalize()
    latest = df.sort_values("date").iloc[[-1]].copy()
    latest = latest[["symbol", "date", "open", "high", "low", "close", "adjusted_close", "volume", "source", "updated_at"]]
    return latest


def write_parquet_symbol(sym: str, row: pd.DataFrame):
    """Write or merge the single-row DataFrame into data/by_symbol/<SYM>.parquet with dedupe by date."""
    path = OUT_DIR / f"{sym}.parquet"
    try:
        if path.exists():
            old = pd.read_parquet(path)
            combined = pd.concat([old, row], ignore_index=True)
            combined = combined.drop_duplicates(subset=["date"]).sort_values("date").reset_index(drop=True)
            combined.to_parquet(path, index=False, compression="snappy")
        else:
            row.to_parquet(path, index=False, compression="snappy")
    except Exception as e:
        backup = OUT_DIR / f"{sym}.parquet.failed_write.bak"
        try:
            row.to_parquet(backup, index=False, compression="snappy")
        except Exception:
            logger.exception(f"Failed to write backup for {sym}: {e}")
        logger.exception(f"Failed merging/writing {path}: {e}")
        raise


def append_ingestion_log(row: dict):
    """Append a single-line dict to ingestion_log CSV (creates header if missing)."""
    header = ["run_at", "symbol", "status", "rows_added", "message"]
    exists = Path(INGESTION_LOG).exists()
    with open(INGESTION_LOG, "a", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=header)
        if not exists:
            writer.writeheader()
        writer.writerow(row)


# ---------- main ----------
def main():
    # syms = load_all_symbols()
    # if not syms:
    #     logger.error("No symbols found in either JSON file. Exiting.")
    #     return

    # preview = [ticker_for_yahoo(s) for s in syms[:10]]
    # logger.info(f"Found {len(syms)} symbols (large + candidates). Example tickers: {preview}")

    # run_at = datetime.now(tz=timezone.utc).isoformat()

    # for raw_sym in tqdm(syms, desc="symbols"):
    #     sym = normalize_symbol(raw_sym)
    #     ticker = ticker_for_yahoo(sym)
    #     if not isinstance(ticker, str):
    #         msg = f"Skipping {sym} because ticker is not a string: {repr(ticker)}"
    #         logger.error(msg)
    #         with open(BAD_SYMBOLS_LOG, "a") as fh:
    #             fh.write(f"{datetime.now().isoformat()} - skip not-a-string: {repr(ticker)}\n")
    #         append_ingestion_log({"run_at": run_at, "symbol": sym, "status": "skipped", "rows_added": 0, "message": "ticker not string"})
    #         continue

    #     try:
    #         df_raw = fetch_with_retry_guarded(ticker, period="3d")
    #         latest_row = prepare_single_latest(sym, df_raw)
    #         if latest_row is None or latest_row.empty:
    #             logger.info(f"No new data for {sym} ({ticker})")
    #             with open(BAD_SYMBOLS_LOG, "a") as fh:
    #                 fh.write(f"{datetime.now().isoformat()} - no_data {sym} ({ticker})\n")
    #             append_ingestion_log({"run_at": run_at, "symbol": sym, "status": "no_data", "rows_added": 0, "message": ""})
    #         else:
    #             # determine if this date already exists to report rows_added
    #             path = OUT_DIR / f"{sym}.parquet"
    #             prev_count = 0
    #             if path.exists():
    #                 try:
    #                     old = pd.read_parquet(path, columns=["date"])
    #                     prev_count = len(old)
    #                 except Exception:
    #                     prev_count = -1
    #             write_parquet_symbol(sym, latest_row)
    #             # count rows after
    #             try:
    #                 new_count = len(pd.read_parquet(path))
    #                 rows_added = max(0, new_count - prev_count) if prev_count >= 0 else 1
    #             except Exception:
    #                 rows_added = 1
    #             logger.info(f"Updated {sym} {latest_row['date'].iloc[0].date()} rows_added={rows_added}")
    #             append_ingestion_log({"run_at": run_at, "symbol": sym, "status": "ok", "rows_added": rows_added, "message": ""})
    #     except Exception as e:
    #         logger.exception(f"Error updating {sym}: {e}")
    #         append_ingestion_log({"run_at": run_at, "symbol": sym, "status": "error", "rows_added": 0, "message": repr(e)})
    #         with open(ERROR_LOG, "a") as fh:
    #             fh.write(f"{datetime.now().isoformat()} - error {sym} {repr(e)}\n")
    #     time.sleep(BATCH_SLEEP)
    
    # # --------------------------------- Screener exports (instance) -------------------------
    # from Screener.ScreenerUtility import ScreenerUtils
    # try:
    #     screener = ScreenerUtils()           # instantiate once
    #     l, c = screener.load_symbol_sets()   # instance method
    #     if l:
    #         screener.export_lstocks_to_json(l, batch_size=10, pause_sec=15)
    #     if c:
    #         screener.export_cstocks_to_json(c, batch_size=10, pause_sec=15)
    # except Exception as e:
    #     logger.exception(f"Screener exports failed: {e}")
    
# ---------------------------------------------------------------------------------------
        # --- compute POCs for all symbols (non-destructive; writes to data/poc_by_symbol + cache)
    try:
        from poc_service import update_pocs_for_symbols, build_poc_severity_snapshot
        from Screener.ScreenerUtility import ScreenerUtils
        screener = ScreenerUtils()
        l, _ = screener.load_symbol_sets()
        if l:
            update_pocs_for_symbols(symbols=l, lookback_sessions=3, force_refresh=False)
        else:
            # update_pocs_for_symbols(symbols=syms, lookback_sessions=3, force_refresh=False)
            raise
    except Exception:
        logger.exception("POC update failed")

    #- ---------------- POC severity -------------------
    symbols = [p.stem for p in Path("data/by_symbol").glob("*.parquet")]
    build_poc_severity_snapshot(symbols)
    print("POC severity snapshot written to data/poc_cache.json")

# ---------------------------------------------------------------------------------------

if __name__ == "__main__":
    main()