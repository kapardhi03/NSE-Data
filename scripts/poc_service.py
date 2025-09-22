# scripts/poc_service.py
"""
POC service (single-file).
- Uses functions from project-level poc.py if present:
    get_intraday_data(ticker, period="60d", interval=INTERVAL)
    get_last_n_session_dates(df, n_sessions=...)
    compute_session_poc(df_session, price_bins=...)
  If those functions are missing, the updater will skip those symbols and log.
- Writes per-symbol POC parquet to data/poc_by_symbol/<SYMBOL>.parquet
- Keeps a quick JSON cache at data/poc_cache.json
- Does NOT modify existing data/by_symbol files.
"""

from __future__ import annotations
import json
import logging
from pathlib import Path
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

import pandas as pd

LOG = logging.getLogger("poc_service")
LOG.addHandler(logging.NullHandler())

# output locations (non-destructive)
POC_CACHE_DIR = Path("data/poc_by_symbol")
POC_CACHE_DIR.mkdir(parents=True, exist_ok=True)

SEVERITY_CACHE_PATH = Path("cache/poc_severity_cache.json")

# How many sessions (POC points) to compute by default
DEFAULT_LOOKBACK_SESSIONS = 3

# Try to import user's poc logic (poc.py at project root)
try:
    import poc  # noqa: E402
    HAS_POC_MODULE = True
    LOG.info("Found poc.py — will use its functions to compute POCs.")
    get_intraday_data = getattr(poc, "get_intraday_data", None)
    get_last_n_session_dates = getattr(poc, "get_last_n_session_dates", None)
    compute_session_poc = getattr(poc, "compute_session_poc", None)
except Exception:
    HAS_POC_MODULE = False
    get_intraday_data = None
    get_last_n_session_dates = None
    compute_session_poc = None
    LOG.info("poc.py not importable or missing functions; POC updater will skip computation.")

# ----------------- cache helpers -----------------
def _iso_date(val=None) -> str:
    """
    Return ISO date string for a date-like value.
    If `val` is None, return current UTC datetime ISO string.
    """
    if val is None:
        # use UTC now for computed_at/updated_at when no value passed
        try:
            return datetime.now(timezone.utc).isoformat()
        except Exception:
            return datetime.utcnow().isoformat()
    if pd.isna(val):
        return ""
    if isinstance(val, str):
        try:
            # try parse common string formats
            return pd.to_datetime(val).isoformat()
        except Exception:
            return val
    if isinstance(val, (pd.Timestamp, datetime)):
        return pd.to_datetime(val).isoformat()
    # numeric epoch?
    try:
        return pd.to_datetime(val, unit="s").isoformat()
    except Exception:
        return str(val)

def load_poc_cache() -> Dict[str, Any]:
    """
    Loads POC data from parquet files in CACHE_DIR and returns a dict:
      { "SYMBOL": { "updated_at": "<iso>", "sessions": [ {"date": "<iso>", "poc": <num>, "note": "<str>"}, ... ] }, ... }

    If no parquet files or on error, returns {}.
    """
    if not POC_CACHE_DIR.exists() or not POC_CACHE_DIR.is_dir():
        LOG.debug("POC cache dir %s does not exist; returning empty", POC_CACHE_DIR)
        return {}

    # find parquet files
    files = list(POC_CACHE_DIR.glob("*.parquet"))
    if not files:
        LOG.debug("No parquet files found in %s; returning empty", POC_CACHE_DIR)
        return {}

    try:
        # read all parquet files and concat
        dfs = []
        for f in files:
            try:
                df = pd.read_parquet(f)  # engine auto-detect; requires pyarrow or fastparquet
                if not df.empty:
                    dfs.append(df)
            except Exception:
                LOG.exception("Failed to read parquet file %s; skipping", f)
        if not dfs:
            return {}
        df = pd.concat(dfs, ignore_index=True)
    except Exception:
        LOG.exception("Failed to read/concat parquet files; returning empty")
        return {}

    # normalize column names to lower-case for flexible matching
    df.columns = [c.lower() for c in df.columns]

    # candidate names
    # symbol col must exist
    if "symbol" not in df.columns:
        LOG.error("No 'symbol' column found in POC parquet files; columns: %s", list(df.columns))
        return {}

    # find date, poc, note columns (be tolerant of slight variations)
    date_col = None
    for cand in ("date", "dt", "session_date", "timestamp"):
        if cand in df.columns:
            date_col = cand
            break

    poc_col = None
    for cand in ("poc", "point_of_control", "value", "poc_value"):
        if cand in df.columns:
            poc_col = cand
            break

    note_col = None
    for cand in ("note", "notes", "comment"):
        if cand in df.columns:
            note_col = cand
            break

    # if no poc column, try to infer numeric column (best-effort)
    if poc_col is None:
        numeric_cols = [c for c in df.columns if pd.api.types.is_numeric_dtype(df[c])]
        # remove common non-poc numeric columns if any
        if numeric_cols:
            poc_col = numeric_cols[0]
            LOG.debug("No explicit poc column found; using numeric column '%s' as poc", poc_col)
        else:
            LOG.error("No poc/numeric column found in data; returning empty")
            return {}

    # prepare rows: ensure proper types
    # If date_col missing, produce sessions without date or use file's mtime (last resort)
    if date_col is None:
        LOG.warning("No date-like column found; sessions will have empty 'date' fields")

    # select and sanitize columns
    selected = df[["symbol"] + ([date_col] if date_col else []) + [poc_col] + ([note_col] if note_col else [])].copy()

    # normalize date column to pandas datetime if present
    if date_col:
        selected[date_col] = pd.to_datetime(selected[date_col], errors="coerce")

    # group by symbol and build dict
    result: Dict[str, Any] = {}
    # convert symbol to upper for consistency
    selected["symbol"] = selected["symbol"].astype(str).str.upper()

    for symbol, group in selected.groupby("symbol"):
        sessions: List[Dict[str, Any]] = []
        # sort by date if available else keep insertion order
        if date_col:
            group = group.sort_values(by=date_col, ascending=False)
        else:
            group = group.reset_index(drop=True)

        for _, row in group.iterrows():
            sess_date_raw = row[date_col] if date_col else None
            session = {
                "date": _iso_date(sess_date_raw) if date_col else "",
                "poc": (None if pd.isna(row[poc_col]) else float(row[poc_col])),
                "note": (str(row[note_col]) if note_col and not pd.isna(row[note_col]) else "")
            }
            sessions.append(session)

        # updated_at = ISO of the most recent session's date if available, else empty string
        updated_at = sessions[0]["date"] if sessions and sessions[0].get("date") else ""
        result[symbol] = {
            "updated_at": updated_at,
            "sessions": sessions
        }

    return result


def get_cached_poc(symbol: str) -> Optional[Dict[str, Any]]:
    """
    Return the cache entry (dict) for symbol or None.
    Symbol matching is case-insensitive (converted to upper).
    """
    cache = load_poc_cache()
    return cache.get(symbol.upper())


# ----------------- core compute -----------------
def _ticker_for_yahoo(sym: str) -> str:
    # If symbol already contains a dot (e.g. ^ indexes or exchange suffix), use as-is;
    # else assume NSE and add .NS
    s = str(sym).strip()
    return s if ("." in s or s.startswith("^")) else s + ".NS"


def _compute_pocs_for_symbol(sym: str, lookback_sessions: int = DEFAULT_LOOKBACK_SESSIONS) -> List[Dict[str, Any]]:
    """
    For a symbol string (like 'RELIANCE' or 'RELIANCE.NS'), return list of session dicts:
      [{"date": "YYYY-MM-DD", "poc": float, "note": "from_poc"}, ...]
    Uses object's poc.py functions if available; otherwise returns empty list (do not guess).
    """
    if not HAS_POC_MODULE:
        LOG.warning("Cannot compute POC for %s: poc.py functions not available.", sym)
        return []

    ticker = _ticker_for_yahoo(sym)
    # call user-provided get_intraday_data
    if not callable(get_intraday_data):
        LOG.warning("poc.get_intraday_data not callable; skipping %s", sym)
        return []

    try:
        # fetch intraday (user code controls interval/period)
        df_intraday = get_intraday_data(ticker, period="3d")
    except Exception as e:
        LOG.exception("Failed to fetch intraday for %s (%s): %s", sym, ticker, e)
        return []

    if df_intraday is None or df_intraday.empty:
        LOG.info("No intraday data for %s (%s)", sym, ticker)
        return []

    if not callable(get_last_n_session_dates) or not callable(compute_session_poc):
        LOG.warning("poc.get_last_n_session_dates or poc.compute_session_poc missing; skipping %s", sym)
        return []

    try:
        session_dates = get_last_n_session_dates(df_intraday, n_sessions=lookback_sessions)
    except Exception as e:
        LOG.exception("get_last_n_session_dates failed for %s: %s", sym, e)
        return []

    sessions_out: List[Dict[str, Any]] = []
    for dt in session_dates:
        try:
            # df_intraday.index is expected to be DatetimeIndex
            df_session = df_intraday[df_intraday.index.date == dt]
            if df_session is None or df_session.empty:
                LOG.debug("No rows for session %s of %s", dt, sym)
                continue
            poc_val = compute_session_poc(df_session)
            sessions_out.append({"date": str(dt), "poc": float(poc_val), "note": "from_poc"})
        except Exception as e:
            LOG.exception("Failed compute_session_poc for %s session %s: %s", sym, dt, e)
            continue

    return sessions_out


def _write_poc_parquet(sym: str, sessions: List[Dict[str, Any]]) -> None:
    """
    Persist sessions to data/poc_by_symbol/<sym>.parquet as rows:
    symbol, date, poc, note, computed_at
    """
    path = POC_CACHE_DIR / f"{sym}.parquet"
    rows = []
    for s in sessions:
        rows.append({
            "symbol": sym,
            "date": s.get("date"),
            "poc": s.get("poc"),
            "note": s.get("note"),
            "computed_at": _iso_date()
        })
    try:
        df = pd.DataFrame(rows)
        if "date" in df.columns:
            df["date"] = pd.to_datetime(df["date"]).dt.normalize()
        df.to_parquet(path, index=False, compression="snappy")
    except Exception:
        LOG.exception("Failed writing POC parquet for %s", sym)

# ----------------- public API -----------------
def update_pocs_for_symbols(symbols: Optional[List[str]] = None,
                            lookback_sessions: int = DEFAULT_LOOKBACK_SESSIONS,
                            force_refresh: bool = False) -> Dict[str, List[str]]:
    """
    Compute POCs for `symbols` and persist them. If symbols is None, auto-detect
    parquets in data/by_symbol/ and compute for those (best-effort).
    Returns {"updated": [...], "errors": [...]}
    """
    updated: List[str] = []
    errors: List[str] = []
    cache = load_poc_cache()

    # Auto-discover if not provided (look at data/by_symbol)
    if symbols is None:
        base = Path("data/by_symbol")
        if base.exists():
            symbols = [p.stem for p in base.glob("*.parquet")]
        else:
            symbols = []

    LOG.info("POC update start: symbols=%d force_refresh=%s", len(symbols), force_refresh)

    for s in symbols:
        sym = str(s).strip()
        try:
            # Skip if already updated today and not forcing
            c = cache.get(sym)
            if c and not force_refresh:
                ua = c.get("updated_at")
                if ua:
                    try:
                        if datetime.fromisoformat(ua).date() == datetime.now(tz=timezone.utc).date():
                            LOG.debug("Skipping %s - already updated today", sym)
                            continue
                    except Exception:
                        pass

            sessions = _compute_pocs_for_symbol(sym, lookback_sessions=lookback_sessions)
            if not sessions:
                LOG.info("No POCs for %s (skipped or empty)", sym)
                errors.append(sym)
                continue

            # persist per-symbol POC parquet
            _write_poc_parquet(sym, sessions)

            # update quick cache
            cache[sym] = {"updated_at": _iso_date(), "sessions": sessions}
            updated.append(sym)
            LOG.info("POC update finished for %s", s)
        except Exception as e:
            LOG.exception("Error computing POC for %s: %s", s, e)
            errors.append(sym)

    # save_poc_cache(cache)
    LOG.info("POC update finished; updated=%d errors=%d", len(updated), len(errors))
    return {"updated": updated, "errors": errors}


def get_alerts_for_symbol(symbol: str):
    """
    Evaluate alerts for a given symbol based on severity cache.

    Args:
        symbol (str): Stock symbol to check.
        cmp (Optional[float]): Current market price. If given, thresholds are checked.
        diff_threshold (float): Percentage threshold for deviation check.
        cmp_proximity_threshold (float): Percentage threshold for closeness check.

    Returns:
        Dict[str, Any]: Alert information if symbol found, else empty dict.
    """
    try:
        with open(SEVERITY_CACHE_PATH, 'r') as sp:
            cache = json.load(sp)
    except Exception as e:
        return {"error": f"Could not load cache: {e}"}
    if cache.get("HIGH").get(symbol):
        return {"severity": "HIGH"}
    elif cache.get("MEDIUM").get(symbol):
        return {"severity": "MEDIUM"}
    elif cache.get("LOW").get(symbol):
        return {"severity": "LOW"}
    else:
        return {}

from pathlib import Path
import pandas as pd

POC_CACHE_DIR = Path("data/poc_by_symbol")

def evaluate_alerts_for_symbol(sym: str):
    try:
        file_path = POC_CACHE_DIR / f"{sym}.parquet"
        df = pd.read_parquet(file_path)

        # Sort by date to ensure order
        df = df.sort_values("date")

        if len(df) < 2:
            return {"symbol": sym, "priority": "INSUFFICIENT DATA"}

        # Take last two POCs
        last_two = df.tail(2)["poc"].values
        diff = abs(last_two[1] - last_two[0])

        # Assign priority
        if diff <= 0.5:
            priority = "HIGH"
        elif 0.6 <= diff < 1:
            priority = "MEDIUM"
        else:
            priority = "LOW"

        return {"symbol": sym, "last_pocs": last_two.tolist(), "diff": diff, "severity": priority}

    except Exception as e:
        return {"error": f"Could not process {sym}: {e}"}

    

def build_poc_severity_snapshot(symbols: Optional[List[str]] = None) -> Dict[str, Dict[str, float]]:
    """
    Build a compact severity snapshot:
    {
      "HIGH": {"SYM1": poc_val, ...},
      "MEDIUM": {...},
      "LOW": {...}
    }
    This file is read by the Streamlit app to highlight symbols.
    """
    cache = load_poc_cache()
    if symbols is None:
        symbols = list(cache.keys())

    snapshot: Dict[str, Dict[str, float]] = {"HIGH": {}, "MEDIUM": {}, "LOW": {}}

    for sym in symbols:
        entry = cache.get(sym)
        if not entry:
            continue
        sessions = entry.get("sessions", [])
        poc_val = sessions[0].get("poc") if sessions else None

        sev_info = evaluate_alerts_for_symbol(sym)
        print(sev_info)
        severity = sev_info.get("severity", "NONE")
        if severity in snapshot and poc_val is not None:
            snapshot[severity][sym] = poc_val

    # Overwrite data/poc_cache.json with the severity snapshot
    try:
        with open(SEVERITY_CACHE_PATH, "w") as fh:
            json.dump(snapshot, fh, indent=2)
    except Exception:
        LOG.exception("Failed to write severity snapshot")

    return snapshot


# ----------------- Intraday POC -----------------
def compute_intraday_poc(symbol: str) -> Optional[float]:
    """
    Compute current session's (so-far) POC for symbol.
    Does NOT save to cache.
    """
    if not HAS_POC_MODULE or not callable(get_intraday_data) or not callable(compute_session_poc):
        return None

    try:
        df_intraday = get_intraday_data(_ticker_for_yahoo(symbol), period="1d")
        if df_intraday is None or df_intraday.empty:
            return None

        # today's date
        today = datetime.now().date()
        df_today = df_intraday[df_intraday.index.date == today]
        if df_today.empty:
            return None

        return float(compute_session_poc(df_today))
    except Exception as e:
        LOG.warning("Intraday POC failed for %s: %s", symbol, e)
        return None


# optional small test runner
# def main():
#     import argparse
#     p = argparse.ArgumentParser()
#     p.add_argument("--symbols", "-s", nargs="*", help="Symbols to compute (e.g. RELIANCE.NS)")
#     p.add_argument("--force", action="store_true")
#     p.add_argument("--sessions", type=int, default=DEFAULT_LOOKBACK_SESSIONS)
#     args = p.parse_args()

#     syms = args.symbols or None
#     res = update_pocs_for_symbols(syms, lookback_sessions=args.sessions, force_refresh=args.force)
#     print("Done:", res)


# if __name__ == "__main__":
#     main()
