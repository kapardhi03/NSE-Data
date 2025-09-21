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
POC_DIR = Path("data/poc_by_symbol")
POC_DIR.mkdir(parents=True, exist_ok=True)
CACHE_PATH = Path("data/poc_cache.json")
CACHE_PATH.parent.mkdir(parents=True, exist_ok=True)
SEVERITY_CACHE_PATH = Path("cache/poc_cache.json")

# How many sessions (POC points) to compute by default
DEFAULT_LOOKBACK_SESSIONS = 1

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
def _now_iso() -> str:
    return datetime.now(tz=timezone.utc).isoformat()


def load_poc_cache() -> Dict[str, Any]:
    if not CACHE_PATH.exists():
        return {}
    try:
        with open(CACHE_PATH, "r") as fh:
            return json.load(fh)
    except Exception:
        LOG.exception("Failed to read POC cache; returning empty")
        return {}


def save_poc_cache(cache: Dict[str, Any]) -> None:
    try:
        with open(CACHE_PATH, "w") as fh:
            json.dump(cache, fh, indent=2, default=str)
    except Exception:
        LOG.exception("Failed to write POC cache")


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
        df_intraday = get_intraday_data(ticker)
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
    path = POC_DIR / f"{sym}.parquet"
    rows = []
    for s in sessions:
        rows.append({
            "symbol": sym,
            "date": s.get("date"),
            "poc": s.get("poc"),
            "note": s.get("note"),
            "computed_at": _now_iso()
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
            cache[sym] = {"updated_at": _now_iso(), "sessions": sessions}
            updated.append(sym)
        except Exception as e:
            LOG.exception("Error computing POC for %s: %s", s, e)
            errors.append(sym)

    save_poc_cache(cache)
    LOG.info("POC update finished; updated=%d errors=%d", len(updated), len(errors))
    return {"updated": updated, "errors": errors}


def get_cached_poc(symbol: str) -> Optional[Dict[str, Any]]:
    """
    Return the cache entry (dict) for symbol or None.
    Cache format: { "symbol": { "updated_at": "...", "sessions": [ {date,poc,note}, ... ] } }
    """
    cache = load_poc_cache()
    return cache.get(symbol)


def evaluate_alerts_for_symbol(symbol: str,
                               cmp: Optional[float] = None,
                               diff_threshold: float = 0.5,
                               cmp_proximity_threshold: float = 0.5) -> Dict[str, Any]:
    """
    Evaluate the two alert conditions for a symbol:
      - poc_closeness: any consecutive POC pair diff <= diff_threshold
      - cmp_near_poc: if cmp provided and abs(cmp - any_poc) <= cmp_proximity_threshold

    Returns a dict with fields:
      {
        "symbol": str,
        "pocs": [float,...],
        "poc_diffs": [float,...],
        "poc_closeness": bool,
        "cmp": float|None,
        "cmp_min_dist": float|None,
        "cmp_near_poc": bool,
        "severity": "HIGH"|"MEDIUM"|"LOW"|"NONE"
      }
    """
    entry = get_cached_poc(symbol)
    out: Dict[str, Any] = {
        "symbol": symbol,
        "pocs": [],
        "poc_diffs": [],
        "poc_closeness": False,
        "cmp": None,
        "cmp_min_dist": None,
        "cmp_near_poc": False,
        "severity": "NONE"
    }
    if not entry:
        return out

    sessions = entry.get("sessions", [])[:10]
    pocs = [float(s["poc"]) for s in sessions if "poc" in s]
    out["pocs"] = pocs

    diffs = []
    for i in range(1, len(pocs)):
        diffs.append(abs(pocs[i - 1] - pocs[i]))
    out["poc_diffs"] = diffs
    print("-*-"*25)
    print(f"Diffs: {diffs}")
    print("-*-"*25)
    if diffs[1] <= diff_threshold:
        out["poc_closeness"] = True

    if cmp is not None and pocs:
        min_dist = min(abs(float(cmp) - p) for p in pocs)
        out["cmp_min_dist"] = float(min_dist)
        if min_dist <= cmp_proximity_threshold:
            out["cmp_near_poc"] = True

    # Severity rules
    if out["poc_closeness"]:
        out["severity"] = "HIGH"
    elif out["cmp_near_poc"]:
        out["severity"] = "MEDIUM"
    elif out["pocs"]:
        out["severity"] = "LOW"
    return out


# ----------------- severity snapshot builder -----------------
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
        df_intraday = get_intraday_data(_ticker_for_yahoo(symbol))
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
