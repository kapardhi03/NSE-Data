# data_service_v2.py
import json
import threading
from concurrent.futures import ThreadPoolExecutor, as_completed
from typing import Dict, Any, List, Optional, Tuple
from datetime import datetime, timedelta, time as dt_time
from zoneinfo import ZoneInfo
import functools
import pandas as pd
import os
import logging

import polars as pl

from NseUtility import NseUtils
from scripts.poc_service import get_cached_poc, get_alerts_for_symbol, compute_intraday_poc, get_cached_poc


IST = ZoneInfo("Asia/Kolkata")

logger = logging.getLogger(__name__)

# ------------------ Thread-local client ------------------
_tls = threading.local()
def _client() -> NseUtils:
    if not hasattr(_tls, "nse"):
        _tls.nse = NseUtils()
    return _tls.nse

# ------------------ Safe converters ------------------
def safe_float(value, default=None):
    if value is None:
        return default
    try:
        if isinstance(value, str):
            v = value.strip().replace(",", "").replace("%", "")
            if v in ["", "N/A", "None", "nan", "-", "null"]:
                return default
            return float(v)
        return float(value)
    except (ValueError, TypeError):
        return default

def safe_str(value, default=""):
    try:
        return str(value).strip() if value is not None else default
    except Exception:
        return default

def _ensure_decimal_pct(v):
    """
    Accepts numeric or string values and returns a decimal fraction:
      - 0.21 -> 0.21
      - 21   -> 0.21
      - "21%" -> 0.21
      - "0.21" -> 0.21
      - None -> None
    """
    if v is None:
        return None
    if isinstance(v, str):
        s = v.strip()
        if s.endswith("%"):
            s = s[:-1].strip()
        try:
            fv = float(s.replace(",", ""))
        except Exception:
            return None
    else:
        try:
            fv = float(v)
        except Exception:
            return None

    if abs(fv) > 1.0:
        return fv / 100.0
    return fv

# ------------------ Symbol loaders ------------------
def load_symbol_sets():
    large, cand = [], []
    for path, target in [("market_caps_large.json", "large"), ("market_caps_candidates.json", "cand")]:
        try:
            with open(path, "r", encoding="utf-8") as f:
                data = json.load(f)
            syms = list(data.keys()) if isinstance(data, dict) else list(dict.fromkeys(data))
        except Exception:
            syms = []
        if target == "large":
            large = syms
        else:
            cand = syms

    # Fallbacks
    if not large:
        try:
            with open("large_caps.json", "r", encoding="utf-8") as f:
                large = json.load(f)
        except Exception:
            large = []
    if not cand:
        try:
            with open("candidates.json", "r", encoding="utf-8") as f:
                cand = json.load(f)
        except Exception:
            cand = []

    return list(dict.fromkeys(large)), list(dict.fromkeys(cand))

def load_mcap_cache(cache_path: str):
    try:
        with open(cache_path, "r", encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, dict) else None
    except Exception:
        return None

# ------------------ Helpers ------------------
def _pe_slab(pe: Optional[float]):
    if pe is None or pd.isna(pe):
        return None
    try:
        pe = float(pe)
        if pe < 10: return "0-10"
        if pe < 20: return "10-20"
        if pe < 30: return "20-30"
        if pe < 40: return "30-40"
        if pe < 50: return "40-50"
        if pe < 100: return "50-100"
        return "100+"
    except Exception:
        return None

# ------------------ Local summary JSON screener loader ------------------
DEFAULT_SUMMARY_FILES = [
    "large_caps_summary.json",
    "small_caps_summary.json",
]

def _normalize_symbol(s: str) -> str:
    return s.strip().upper() if isinstance(s, str) else s

@functools.lru_cache(maxsize=1)
def _load_all_summary_files(paths: Tuple[str, ...] = tuple(DEFAULT_SUMMARY_FILES)) -> Dict[str, dict]:
    out: Dict[str, dict] = {}
    for p in paths:
        if not p:
            continue
        try:
            with open(p, "r", encoding="utf-8") as fh:
                payload = json.load(fh)
        except FileNotFoundError:
            continue
        except Exception as e:
            print(f"[WARN] Failed to load summary file {p}: {e}")
            continue

        if isinstance(payload, dict):
            if "data" in payload and isinstance(payload["data"], dict):
                for k, v in payload["data"].items():
                    if k:
                        out[_normalize_symbol(k)] = v or {}
            else:
                for k, v in payload.items():
                    if isinstance(v, dict) and k:
                        out[_normalize_symbol(k)] = v
                    else:
                        continue
        elif isinstance(payload, list):
            for item in payload:
                if not isinstance(item, dict):
                    continue
                sym = item.get("symbol") or item.get("Symbol") or item.get("code")
                if sym:
                    out[_normalize_symbol(sym)] = item
                else:
                    continue
        else:
            continue

    return out

def clear_summary_cache():
    try:
        _load_all_summary_files.cache_clear()
    except Exception:
        pass

def _parse_compounded_profit_growth(entry: dict) -> Optional[dict]:
    if not isinstance(entry, dict):
        return None
    cpg = entry.get("compounded_profit_growth") or entry.get("Compounded Profit Growth") or None
    if not isinstance(cpg, dict):
        return None
    out = {}
    for key in ("10y", "5y", "3y", "ttm", "GrowthRate"):
        raw = cpg.get(key)
        dec = _ensure_decimal_pct(raw)
        out[key] = dec
    if out.get("GrowthRate") is None:
        a = out.get("10y"); b = out.get("5y")
        if a is not None and b is not None:
            out["GrowthRate"] = (a + b) / 2.0
    return out

def fetch_screener_data(symbols: List[str], summary_paths: Optional[List[str]] = None) -> Dict[str, dict]:
    if not symbols:
        return {}

    paths_tuple = tuple(summary_paths) if summary_paths is not None else tuple(DEFAULT_SUMMARY_FILES)
    raw_map = _load_all_summary_files(paths_tuple)

    out: Dict[str, dict] = {}
    for s in dict.fromkeys(symbols):
        key = _normalize_symbol(s)
        entry = raw_map.get(key)
        if not entry:
            continue

        eps_val = None
        eps_ttm_val = None
        growth_obj = None
        growth_ttm_profit = None
        growth_rate = None

        try:
            eps_block = entry.get("eps") or entry.get("EPS") or {}
            if isinstance(eps_block, dict):
                eps_val = eps_block.get("quarterly_latest")
                eps_ttm_val = eps_block.get("annual_prev") or eps_block.get("ttm") or eps_block.get("annual")
                if eps_val is None:
                    eps_val = eps_ttm_val
            else:
                eps_val = eps_block if isinstance(eps_block, (int, float, str)) else None
                eps_ttm_val = eps_val
        except Exception:
            eps_val = None
            eps_ttm_val = None

        try:
            growth_obj = entry.get("growth")
            if isinstance(growth_obj, dict):
                comps = growth_obj.get("components") or {}
                growth_ttm_profit = comps.get("ttm_profit_growth")
                if growth_ttm_profit is None:
                    growth_ttm_profit = growth_obj.get("estimate")
        except Exception:
            growth_obj = None
            growth_ttm_profit = None
        
        try:
            compounded_profit_growth = entry.get("compounded_profit_growth") or {}
            growth_rate = compounded_profit_growth.get("GrowthRate")
            if growth_rate is None:
                growth_rate = 0
        except Exception:
            compounded_profit_growth = None
            growth_rate = None

        growth_rate_clean = safe_float(growth_rate)

        cpg_obj = _parse_compounded_profit_growth(entry)

        eps_clean = safe_float(eps_val)
        eps_ttm_clean = safe_float(eps_ttm_val)
        growth_ttm_clean = _ensure_decimal_pct(growth_ttm_profit)

        out[key] = {
            "EPS": eps_clean,
            "TTM": growth_ttm_clean,
            "EPS_TTM": eps_ttm_clean,
            "Growth_Rate": growth_rate_clean,
            "compounded_profit_growth": cpg_obj,
        }

    return out

# ------------------ Main fetch ------------------
def fetch_rows(symbols: List[str], mcap_cache: Optional[Dict[str, float]] = None,
               max_workers: int = 6, timeout_per: float = 15.0, force_refresh: bool = False) -> pd.DataFrame:
    syms = list(dict.fromkeys([s for s in symbols if isinstance(s, str) and s.strip()]))
    if not syms:
        cols = ["Symbol","Name","MarketCap","CMP","PE","Sector","PE Slab",
                "52WH","52WL","VWAP","TradeVolume","Change%",
                "Public Holding %","Promotor Holding %","Promotor Pledge %",
                "eps","TTM","EPS_TTM","Graham's Value"]
        return pd.DataFrame(columns=cols)

    # Load fundamentals cache to avoid unnecessary API calls
    from fundamentals_cache import load_fundamentals_cache
    fundamentals_cache = load_fundamentals_cache() if not force_refresh else {}

    screener_results = fetch_screener_data(syms)

    def _work(sym: str) -> Dict[str, Any]:
        client = _client()

        # Check if we can use cached fundamentals (not force refresh and data exists)
        cached_fund = fundamentals_cache.get(sym, {})
        use_cache = not force_refresh and cached_fund and all(
            k in cached_fund for k in ["CMP", "MarketCap", "PE", "Sector"]
        )

        try:
            cache = {}

            # Only fetch fresh data if needed
            if use_cache:
                # Use cached fundamentals data
                equity_info = {}
                price_info = {}
                cache["equity_info"] = equity_info
                cache["price_info"] = price_info
            else:
                # Throttle requests to avoid NSE rate limiting (critical!)
                import time
                time.sleep(0.15)  # 150ms delay between API calls per worker

                try:
                    equity_info = client.equity_info(sym) or {}
                    cache["equity_info"] = equity_info
                except Exception:
                    equity_info = {}
                    cache["equity_info"] = {}

                try:
                    price_info = client.price_info(sym) or {}
                    cache["price_info"] = price_info
                except Exception:
                    price_info = {}
                    cache["price_info"] = {}

            # Use cached data when available, fall back to API data
            if use_cache:
                mcap = cached_fund.get("MarketCap")
                cmp = safe_float(cached_fund.get("CMP"))
                pe_val = safe_float(cached_fund.get("PE"))
                sector = safe_str(cached_fund.get("Sector"))
                _52wh = safe_float(cached_fund.get("52WH"))
                _52wl = safe_float(cached_fund.get("52WL"))
                VWAP = safe_float(cached_fund.get("VWAP"))
                totalTradedVolume = safe_float(cached_fund.get("TradeVolume"))
                pChange = safe_float(cached_fund.get("Change%"))
                _change_in_val = safe_float(cached_fund.get("CValuation%"))
                prom_per = safe_float(cached_fund.get("Promotor Holding %"))
                public_per = safe_float(cached_fund.get("Public Holding %"))
                prom_pledge = safe_float(cached_fund.get("Promotor Pledge %"))
                name = sym  # Use symbol as name fallback
            else:
                mcap = None
                try:
                   mcap = cache["equity_info"]["MarketCap"]
                except Exception:
                    mcap = None

                cmp = safe_float(
                    price_info.get("data", {}).get("priceInfo", {}).get("lastPrice")
                    or price_info.get("lastPrice")
                    or price_info.get("last_traded_price")
                )

                pe_val = safe_float(cache["equity_info"]["PE"])

                name = safe_str(
                    price_info.get("info", {}).get("companyName")
                    or price_info.get("metadata", {}).get("companyName")
                    or equity_info.get("metadata", {}).get("companyName")
                    or sym
                )

                sector = safe_str(
                    cache["equity_info"]["Sector"]
                )

                _52wh = safe_float(
                    price_info.get("priceInfo", {}).get("weekHighLow", {}).get("max")
                    or price_info.get("52WeekHigh")
                )
                _52wl = safe_float(
                    price_info.get("priceInfo", {}).get("weekHighLow", {}).get("min")
                    or price_info.get("52WeekLow")
                )

                VWAP = safe_float(cache["price_info"]["VWAP"])

                totalTradedVolume = safe_float(
                    equity_info.get("tradeData", {})
                               .get("marketDeptOrderBook", {})
                               .get("tradeInfo", {})
                               .get("totalTradedVolume")
                )
                pChange = safe_float(
                    equity_info.get("priceInfo", {}).get("pChange")
                    or price_info.get("pChange")
                    or price_info.get("changePercent")
                )
                _change_in_val = (cmp - _52wh)/_52wh * 100 if cmp and _52wh and _52wh != 0 else None

                prom_per = public_per = prom_pledge = None

                # Only fetch promoter/public data if not using cache AND not force_refresh
                # These are expensive calls, skip them on regular loads
                if not force_refresh:
                    # Skip these expensive API calls - use cached values only
                    pass
                else:
                    # Only during force_refresh, fetch these slowly
                    try:
                        time.sleep(0.2)  # Extra delay for expensive call
                        prompub = client.get_Promotors_and_Public(sym) or {}
                        prom_per = safe_float(str(prompub.get("Promotor") or prompub.get("Promoter") or "").replace("%", ""))
                        public_per = safe_float(str(prompub.get("Public") or "").replace("%", ""))
                    except Exception:
                        pass
                    try:
                        time.sleep(0.2)  # Extra delay for expensive call
                        promps = client.get_Promotors_Pledge(sym)
                        prom_pledge = safe_float(str(promps).replace("%", "")) if promps else None
                    except Exception:
                        pass

            screener_data = screener_results.get(_normalize_symbol(sym), {}) or {}
            eps = screener_data.get("EPS", None)
            gr = screener_data.get("Growth_Rate")
            if gr is not None:
                gr *= 100
            eps_ttm = screener_data.get("EPS_TTM", None)

            grahams_value = None
            try:
                if eps is not None:
                    grahams_value = get_grahams_value(eps_ttm, gr)
            except Exception:
                pass

            return {
                "Symbol": sym,
                "MarketCap": mcap,
                "CMP": cmp,
                "PE": pe_val,
                "Sector": sector,
                "PE Slab": _pe_slab(pe_val),
                "52WH": _52wh,
                "52WL": _52wl,
                "VWAP": VWAP,
                "TradeVolume": totalTradedVolume,
                "Change%": pChange,
                "CValuation%": _change_in_val,
                "Public Holding %": public_per,
                "Promotor Holding %": prom_per,
                "Promotor Pledge %": prom_pledge,
                "eps": eps,
                "Growth": gr,
                "EPS_TTM": eps_ttm,
                "Graham's Value": grahams_value,
            }
        except Exception as e:
            print(f"[ERROR] {sym}: {e}")
            return {"Symbol": sym, "Name": sym}


    rows: List[Dict[str, Any]] = []

    # Reduce max_workers to avoid overwhelming NSE (critical for avoiding IP blocks!)
    # Use maximum 3 workers to be safe with NSE rate limits
    safe_workers = min(3, max_workers) if not force_refresh else 2

    print(f"[INFO] Processing {len(syms)} symbols with {safe_workers} workers...")
    print(f"[INFO] Using cached data for {sum(1 for s in syms if s in fundamentals_cache)} symbols")

    with ThreadPoolExecutor(max_workers=safe_workers) as ex:
        futs = {ex.submit(_work, s): s for s in syms}
        for fut in as_completed(futs):
            try:
                rows.append(fut.result())
            except Exception as e:
                sym = futs.get(fut, "UNKNOWN")
                print(f"[ERROR] worker for {sym} raised: {e}")
                rows.append({"Symbol": sym, "Name": sym})

    # ----------------- POC enrichment (in-place, no extra fetch) -----------------

    # NOTE: Uses cached POCs computed by scripts/poc_service (data/poc_cache.json).
    # It does NOT call any external data source here. It uses the CMP already computed above.

    # CRITICAL FIX: Load POC cache ONCE for all symbols instead of loading per symbol!
    try:
        from scripts.poc_service import load_poc_cache
        poc_cache_all = load_poc_cache()  # Load once, use for all symbols
    except Exception as e:
        print(f"[WARN] Could not load POC cache: {e}")
        poc_cache_all = {}

    LOOKBACK_SESSIONS = 3  # change if you want more/less POC columns
    DIFF_THRESHOLD = 0.5   # POC closeness threshold (<=)
    CMP_PROX_THRESHOLD = 0.5  # CMP proximity threshold for CMP-near-POC

    # Add POC columns to each row dict
    for row in rows:
        # default values
        for i in range(LOOKBACK_SESSIONS):
            row[f"POC_{i+1}"] = None
        row["POC_Diffs"] = []
        row["POC_Alert_Severity"] = "NONE"
        row["CMP_to_nearest_POC"] = None

        sym = row.get("Symbol") or row.get("symbol") or None
        if not sym:
            continue

        # USE pre-loaded cache instead of calling get_cached_poc() which reloads everything!
        try:
            cache_entry = poc_cache_all.get(sym.upper())
        except Exception:
            cache_entry = None

        # Build pocs list from most-recent sessions first
        pocs = []
        if cache_entry and isinstance(cache_entry.get("sessions"), list):
            sessions = cache_entry["sessions"]

            # sort sessions by a best-effort date key (newest first)
            try:
                def _sess_key(s):
                    d = s.get("date") or s.get("computed_at") or s.get("ts") or s.get("timestamp")
                    if d is None:
                        return pd.NaT
                    # numeric epoch (likely millis)
                    if isinstance(d, (int, float)):
                        try:
                            # if large number, treat as ms
                            if abs(d) > 1e12:
                                return pd.to_datetime(int(d), unit="ms", errors="coerce")
                            # else seconds
                            return pd.to_datetime(int(d), unit="s", errors="coerce")
                        except Exception:
                            return pd.to_datetime(d, errors="coerce")
                    # string-like
                    try:
                        return pd.to_datetime(d, errors="coerce")
                    except Exception:
                        return pd.NaT

                sessions_sorted = sorted(sessions, key=_sess_key, reverse=True)
            except Exception:
                # fallback: assume stored oldest->newest and reverse
                sessions_sorted = list(reversed(sessions))

            # take most recent N sessions and extract pocs
            for s in sessions_sorted[:LOOKBACK_SESSIONS]:
                try:
                    val = s.get("poc")
                    if val is None:
                        continue
                    pocs.append(float(val))
                except Exception:
                    continue

        # populate POC_ columns (most recent first)
        for i in range(LOOKBACK_SESSIONS):
            row[f"POC_{i+1}"] = pocs[i] if i < len(pocs) else None

        # compute consecutive diffs
        if len(pocs) >= 2:
            try:
                last_diff = round(abs(pocs[0] - pocs[1]), 2)  # most recent - previous
                row["POC_Diffs"] = [last_diff]
            except Exception:
                row["POC_Diffs"] = []
        else:
            row["POC_Diffs"] = []


        # evaluate alerts using service helper (uses diff and cmp proximity)
        cmp_val = None
        try:
            cmp_val = row.get("CMP")
            if cmp_val is not None:
                cmp_val = float(cmp_val)
        except Exception:
            cmp_val = None

        try:
            sev = get_alerts_for_symbol(sym)
            row["POC_Alert_Severity"] = sev if sev is not None else "NONE"
            # cmp distance may be None
            # row["CMP_to_nearest_POC"] = 
        except Exception:
            # fail safe: leave defaults
            pass

    # Skip expensive synchronous cache save - let background updater handle it
    # Only save on force_refresh to update cache with fresh data
    if force_refresh:
        try:
            save_fundamentals_cache({row["Symbol"]: row for row in rows if "Symbol" in row})
        except Exception as e:
            print(f"[WARN] Failed to save fundamentals cache: {e}")

    # return enriched DataFrame (same schema plus extra POC columns)
    return pd.DataFrame(rows)



# ------------------ Graham's Equation ------------------
def get_grahams_value(eps: float, gr, Y: float = 7.03, as_int: bool = False):
    if eps is None:
        return None
    if isinstance(gr, str):
        gr = gr.replace("%", "").strip()
    gr = safe_float(gr, 0.0)
    try:
        num = float(eps) * (8.5 + 2.0 * float(gr)) * 4.4
        value = num / float(Y)
        return int(round(value)) if as_int else round(value, 2)
    except Exception:
        return None

# ------------------ Corp actions ------------------
def _date_str(dt): return dt.strftime("%d-%m-%Y")
def _today_ist_str(): return _date_str(datetime.now(IST))
def _end_date_ist_str(days): return _date_str(datetime.now(IST) + timedelta(days=days))

def fetch_dividends_from_today(days_ahead=90):
    start, end = _today_ist_str(), _end_date_ist_str(days_ahead)
    data = _client().get_dividends(start, end)
    return list(data.to_dict(orient="records")) if hasattr(data, "to_dict") else list(data or [])

def fetch_agms_from_today(days_ahead=90):
    start, end = _today_ist_str(), _end_date_ist_str(days_ahead)
    data = _client().get_agms(start, end)
    return list(data.to_dict(orient="records")) if hasattr(data, "to_dict") else list(data or [])

# -------------------- Backend FastAPI -------------------------------
from fastapi import FastAPI, Query
from fastapi.responses import JSONResponse
from fastapi.middleware.cors import CORSMiddleware
from functools import lru_cache

app = FastAPI(title="NSE Data Service")

# CORS - restrict in prod
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
)

DATA_DIR = os.path.join(os.path.dirname(__file__), "data", "by_symbol")

# -------------------------
# Simple in-memory cache for ohlc responses (safe & explicit)
# -------------------------
_OHLC_SIMPLE_CACHE = {}  # key -> response dict

def _make_cache_key(symbol: str, start: str, end: str, interval: str):
    return f"{symbol}__{start}__{end}__{interval}"

def _get_cached_response(key: str):
    """Return cached response or None"""
    return _OHLC_SIMPLE_CACHE.get(key)

def _set_cached_response(key: str, resp: dict):
    # small cache eviction: keep up to 512 entries
    if len(_OHLC_SIMPLE_CACHE) > 512:
        # simple FIFO pop of oldest key
        try:
            first_key = next(iter(_OHLC_SIMPLE_CACHE))
            _OHLC_SIMPLE_CACHE.pop(first_key, None)
        except StopIteration:
            pass
    _OHLC_SIMPLE_CACHE[key] = resp


@app.get("/api/ohlc/{symbol}")
def ohlc(symbol: str,
         start: str = Query(..., description="YYYY-MM-DD"),
         end: str = Query(..., description="YYYY-MM-DD"),
         interval: str = Query("1d", description="1d, 1w, 1mo")):
    """
    Returns:
      { timestamps: [...], open: [...], high: [...], low: [...], close: [...], volume: [...] }
    """
    symbol = symbol.strip()
    path = os.path.join(DATA_DIR, f"{symbol}.parquet")
    if not os.path.exists(path):
        return JSONResponse(status_code=404, content={"error": "Symbol not found"})

    # Validate input dates
        # Validate input dates (make start at 00:00:00 and end at 23:59:59.999999 to be inclusive)
    try:
        # accept YYYY-MM-DD (date only)
        start_date = datetime.strptime(start, "%Y-%m-%d").date()
        end_date = datetime.strptime(end, "%Y-%m-%d").date()
        # construct datetime inclusive range
        start_dt = datetime.combine(start_date, datetime.min.time())
        end_dt = datetime.combine(end_date, datetime.max.time())
    except Exception:
        return JSONResponse(status_code=400, content={"error": "start/end must be YYYY-MM-DD"})

    key = _make_cache_key(symbol, start, end, interval)
    # Try cache (if previously stored)
    try:
        cached = _get_cached_response(key)
        if cached is not None:
            return JSONResponse(content=cached)
    except Exception:
        pass


    # Read parquet - prefer scan then collect; fallback to eager read
    try:
        lf = pl.scan_parquet(path)
        df = lf.collect()
    except Exception:
        try:
            df = pl.read_parquet(path)
        except Exception as e:
            logger.error("Failed to read parquet for %s: %s", symbol, e)
            return JSONResponse(status_code=500, content={"error": "Failed to read parquet file"})

    # Identify timestamp-like column
    ts_col = None
    lower_cols = [c.lower() for c in df.columns]
    for candidate in ("timestamp", "ts", "time", "date", "datetime"):
        if candidate in lower_cols:
            ts_col = df.columns[lower_cols.index(candidate)]
            break
    if ts_col is None:
        for c in df.columns:
            dtype_str = str(df[c].dtype).lower()
            if "date" in dtype_str or "time" in dtype_str or "datetime" in dtype_str:
                ts_col = c
                break
    if ts_col is None:
        return JSONResponse(status_code=500, content={"error": "No timestamp/date column found in parquet"})

    # Normalize timestamps into a datetime column named 'ts'
    try:
        dtype_str = str(df[ts_col].dtype).lower()
        parsed_ok = False

        if any(k in dtype_str for k in ("int", "float", "uint")):
            try:
                sample_val = None
                if df.height > 0:
                    sample_val = int(df[ts_col][0])
                if sample_val is None:
                    df = df.with_columns(pl.col(ts_col).cast(pl.Int64).cast(pl.Datetime).alias("ts"))
                else:
                    if abs(sample_val) > 1e12:
                        df = df.with_columns((pl.col(ts_col).cast(pl.Int64) / 1000).cast(pl.Datetime).alias("ts"))
                    elif abs(sample_val) > 1e9:
                        df = df.with_columns(pl.col(ts_col).cast(pl.Int64).cast(pl.Datetime).alias("ts"))
                    else:
                        raise Exception("numeric timestamp appears small; fallback to pandas")
                parsed_ok = True
            except Exception:
                parsed_ok = False

        if not parsed_ok:
            try:
                df = df.with_columns(pl.col(ts_col).cast(pl.Utf8))
                df = df.with_columns(pl.col(ts_col).str.strptime(pl.Datetime, fmt="%Y-%m-%dT%H:%M:%S", strict=False).alias("ts"))
                if df["ts"].null_count() > 0:
                    df = df.with_columns(
                        pl.when(pl.col("ts").is_null())
                          .then(pl.col(ts_col).str.strptime(pl.Datetime, fmt="%Y-%m-%d", strict=False))
                          .otherwise(pl.col("ts"))
                          .alias("ts")
                    )
                if df["ts"].null_count() < df.height:
                    parsed_ok = True
            except Exception:
                parsed_ok = False

        if not parsed_ok:
            try:
                pdf = df.to_pandas()
                pdf["ts"] = pd.to_datetime(pdf[ts_col], errors="coerce")
                if pdf["ts"].isna().all():
                    logger.error("Pandas failed to parse timestamp column for %s", symbol)
                    return JSONResponse(status_code=500, content={"error": "Failed to parse timestamp column"})
                df = pl.from_pandas(pdf)
            except Exception as e:
                logger.error("Timestamp parse failed (pandas fallback) for %s: %s", symbol, e)
                return JSONResponse(status_code=500, content={"error": "Failed to parse timestamp column"})
    except Exception as e:
        logger.error("Timestamp parse failed: %s", e)
        return JSONResponse(status_code=500, content={"error": "Timestamp parse failed"})

    # Filter by requested range (use pl.lit for Python datetime)
    try:
        df = df.filter((pl.col("ts") >= pl.lit(start_dt)) & (pl.col("ts") <= pl.lit(end_dt)))
    except Exception as e:
        logger.error("Filtering by date range failed: %s", e)
        return JSONResponse(status_code=500, content={"error": "Filtering by date range failed"})

    # ensure OHLCV exist
    required_cols = ["open", "high", "low", "close", "volume"]
    for c in required_cols:
        if c not in df.columns:
            return JSONResponse(status_code=500, content={"error": f"Missing required column '{c}' in parquet"})

    # Aggregation
    try:
        if interval == "1d":
            out_df = df.sort("ts")
        elif interval == "1w":
            out_df = df.groupby_dynamic("ts", every="1w", closed="left", include_boundaries=False).agg([
                pl.first("open").alias("open"),
                pl.max("high").alias("high"),
                pl.min("low").alias("low"),
                pl.last("close").alias("close"),
                pl.sum("volume").alias("volume"),
            ]).sort("ts")
        elif interval == "1mo":
            out_df = (df.with_columns([
                pl.col("ts").dt.year().alias("y"),
                pl.col("ts").dt.month().alias("m")
            ])
            .groupby(["y", "m"])
            .agg([
                pl.first("open").alias("open"),
                pl.max("high").alias("high"),
                pl.min("low").alias("low"),
                pl.last("close").alias("close"),
                pl.sum("volume").alias("volume"),
            ])
            .sort(["y","m"]))
            out_df = out_df.with_columns(
                pl.concat_str([pl.col("y").cast(pl.Utf8), pl.lit("-"), pl.col("m").cast(pl.Utf8), pl.lit("-01")]).alias("ts_str")
            )
            out_df = out_df.with_columns(pl.col("ts_str").str.strptime(pl.Datetime, fmt="%Y-%m-%d").alias("ts"))
            out_df = out_df.select(["ts","open","high","low","close","volume"])
        else:
            return JSONResponse(status_code=400, content={"error":"interval must be one of 1d,1w,1mo"})
    except Exception as e:
        logger.error("Aggregation failed: %s", e)
        return JSONResponse(status_code=500, content={"error":"Aggregation failed"})

    # Build response arrays, convert datetimes to ISO strings
    try:
        timestamps = [dt.strftime("%Y-%m-%dT%H:%M:%SZ") for dt in out_df["ts"].to_list()]
    except Exception:
        timestamps = [str(x) for x in out_df["ts"].to_list()]

    resp = {
        "timestamps": timestamps,
        "open": out_df["open"].to_list(),
        "high": out_df["high"].to_list(),
        "low": out_df["low"].to_list(),
        "close": out_df["close"].to_list(),
        "volume": out_df["volume"].to_list(),
    }

    # Store to simple in-process cache by replacing lru wrapper result (best-effort)
    # store response into our explicit cache
    try:
        _set_cached_response(key, resp)
    except Exception:
        pass

    return JSONResponse(content=resp)

# ------------------------ OpenAI -----------------------------------------
# --- News endpoints (robust wrapper with logging + unwrapping) ---
import logging
from news_service_v1 import _validate_country_code, get_sector_news, get_symbol_news
from fastapi import Query, Path
from fastapi.responses import JSONResponse




# logger (ensure defined)
logger = logging.getLogger("data_service_v2")
if not logger.handlers:
    # basic fallback if logging not configured in main file
    logging.basicConfig(level=logging.INFO)

UNWRAP_SYMBOL_PAYLOAD = False

@app.get("/api/news/sector")
def api_sector_news(
    sector: str = Query(...),
    model: str = Query("gpt-4o-mini"),
    max_results: int = Query(10),
    country: Optional[str] = Query(None),
    time_published: str = Query("anytime"),
    lang: str = Query("en"),
    sources: Optional[str] = Query(None),
):
    if not sector:
        return JSONResponse(status_code=400, content={"error": "sector is required"})
    try:
        srcs = sources.split(",") if sources else None
        country_valid = _validate_country_code(country)
        result = get_sector_news(
            sector=sector,
            model=model,
            max_results=max_results,
            use_cache=False,
            country=country_valid,
            time_published=time_published,
            lang=lang,
            sources=srcs,
        )
        # Log what the helper returned (keys / small preview)
        try:
            if isinstance(result, dict):
                logger.info("api_sector_news: result keys=%s", list(result.keys()))
            else:
                logger.info("api_sector_news: result type=%s", type(result))
        except Exception:
            logger.exception("Failed to log api_sector_news result")

        # Return explicit JSON response
        return JSONResponse(status_code=200, content=result)
    except Exception as e:
        logger.exception("api_sector_news failed")
        return JSONResponse(status_code=500, content={"error": str(e)})

@app.get("/api/news/symbol/{symbol}")
def api_symbol_news(
    symbol: str = Path(...),
    model: str = Query("gpt-4o-mini"),
    max_results: int = Query(10),
    sector: Optional[str] = Query(None),
    country: Optional[str] = Query(None),
    time_published: str = Query("anytime"),
    lang: str = Query("en"),
    sources: Optional[str] = Query(None),
):
    try:
        srcs = sources.split(",") if sources else None
        country_valid = _validate_country_code(country)
        result = get_symbol_news(
            symbol=symbol,
            model=model,
            use_cache=False,
            max_results=max_results,
            sector=sector,
            country=country_valid,
            time_published=time_published,
            lang=lang,
            sources=srcs,
        )

        # DEBUG: log the shape of the result so you can see exactly what the server will send
        try:
            if isinstance(result, dict):
                logger.info("api_symbol_news: top-level keys = %s", list(result.keys()))
                # if result has symbol key, log keys inside
                if symbol in result and isinstance(result[symbol], dict):
                    inner = result[symbol]
                    logger.info("api_symbol_news: inner payload has keys = %s", list(inner.keys()))
            else:
                logger.info("api_symbol_news: returned type = %s", type(result))
        except Exception:
            logger.exception("Failed to log api_symbol_news result")

        # Optionally unwrap payload so frontend gets the inner content directly
        if UNWRAP_SYMBOL_PAYLOAD and isinstance(result, dict) and symbol in result:
            content = result[symbol]
        else:
            content = result

        # Always return explicit JSONResponse
        return JSONResponse(status_code=200, content=content)
    except Exception as e:
        logger.exception("api_symbol_news failed")
        return JSONResponse(status_code=500, content={"error": str(e)})


#------------------------ Caching the fundamentals ------------------------
import json
import os
from fundamentals_cache import save_fundamentals_cache, load_fundamentals_cache

FUNDAMENTALS_CACHE_FILE = "cache/fundamentals_cache.json"

CACHED_FIELDS = [
    "MarketCap", "CMP", "eps", "EPS_TTM", "Growth", "Graham's Value",
    "PE", "PE Slab", "52WH", "52WL", "VWAP", "TradeVolume", "Change%", "CValuation%",
    "Public Holding %", "Promotor Holding %", "Promotor Pledge %",
    "Sector"
]




# --------------------- Most Active ------------------------------------------
def get_top_derivatives_not_in_equities(top_n: int = 10) -> List[str]:
    """
    Get the top N most active derivatives which are not in the top 10 most active equities by volume.
    
    Args:
        top_n (int): Number of derivatives to return (default: 10)
        
    Returns:
        List[str]: List of derivative symbols not in top 10 equities
    """
    try:
        client = _client()
        
        # Get top 10 most active equity stocks by volume
        top_equities = client.most_active_equity_stocks_by_volume()
        if not isinstance(top_equities, list):
            logger.warning("Failed to get equity stocks, got: %s", type(top_equities))
            top_equities = []
        
        # Get most active underlying derivatives (all of them, sorted by total turnover)
        all_derivatives = client.most_active_underlying(sort_by="totalTurnover", descending=True)
        if not isinstance(all_derivatives, list):
            logger.warning("Failed to get derivatives, got: %s", type(all_derivatives))
            all_derivatives = []
        
        # Convert to sets for efficient lookup, normalize to uppercase
        equity_set = {symbol.upper().strip() for symbol in top_equities[:10] if symbol}
        
        # Filter derivatives to exclude those in top 10 equities
        filtered_derivatives = []
        for symbol in all_derivatives:
            if symbol and symbol.upper().strip() not in equity_set:
                filtered_derivatives.append(symbol)
                
        # Return top N derivatives not in equities
        result = filtered_derivatives[:top_n]
        
        logger.info(f"Top 10 equities: {top_equities[:10]}")
        logger.info(f"Found {len(filtered_derivatives)} derivatives not in top equities")
        logger.info(f"Returning top {top_n}: {result}")
        
        return result
        
    except Exception as e:
        logger.error(f"Error getting top derivatives not in equities: {e}")
        return []

# Add this FastAPI endpoint as well
@app.get("/api/derivatives/not-in-equities")
def get_top_derivatives_not_in_equities(top_n: int = Query(10, description="Number of derivatives to return")):
    """
    Get the top N most active derivatives which are not in the top 10 most active equities by volume.
    
    Returns:
        {
            "derivatives": ["NIFTY", "BANKNIFTY", ...],
            "excluded_equities": ["IDEA", "SIGACHI", ...],
            "count": 10
        }
    """
    try:
        client = _client()
        
        # Get the data
        derivatives = get_top_derivatives_not_in_equities(top_n)
        top_equities = client.most_active_equity_stocks_by_volume()[:10]
        
        return JSONResponse(content={
            "derivatives": derivatives,
            "excluded_equities": top_equities,
            "count": len(derivatives),
            "requested_count": top_n
        })
        
    except Exception as e:
        logger.exception("api_get_top_derivatives_not_in_equities failed")
        return JSONResponse(status_code=500, content={"error": str(e)})



# --------------------- POC -----------------------

# -------------------- Testing ---------------------
# import pprint
# # clear_summary_cache()
# # raw = _load_all_summary_files()
# # print("Loaded entries:", len(raw))

# res = fetch_screener_data(["BRITANNIA"])
# pp = pprint.PrettyPrinter(indent=2)
# pp.pprint(res)

# # If compounded_profit_growth is present, show it:
# obj = res.get("BRITANNIA")
# if obj:
#     # print("compounded_profit_growth:", obj.get("compounded_profit_growth"))
#     eps = obj.get("EPS_TTM")
#     gr = (obj.get("Growth_Rate") or {})
#     gr *= 100
#     print("EPS:", eps, "growth (decimal):", gr)
#     print("Graham's value (using decimal growth):", get_grahams_value(eps, gr))
