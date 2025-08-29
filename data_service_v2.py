
import json
import threading
from concurrent.futures import ThreadPoolExecutor, as_completed
from typing import Dict, Any, List, Optional, Tuple
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo
import pandas as pd
from NseUtility import NseUtils

IST = ZoneInfo("Asia/Kolkata")

# ------------------ Thread-local client ------------------
_tls = threading.local()
def _client() -> NseUtils:
    if not hasattr(_tls, "nse"):
        _tls.nse = NseUtils()
    return _tls.nse

# ------------------ Symbol loaders ------------------
def load_symbol_sets() -> Tuple[List[str], List[str]]:
    """
    Load symbol sets for large caps and candidates.
    If caches exist (market_caps_*.json), derive keys; else fall back to JSON lists or hardcoded lists.
    """
    large, cand = [], []
    # Prefer cache dicts to get actual present universe
    for path, target in [("market_caps_large.json", "large"), ("market_caps_candidates.json", "cand")]:
        try:
            with open(path, "r") as f:
                data = json.load(f)
            if isinstance(data, dict):
                syms = list(data.keys())
            elif isinstance(data, list):
                syms = list(dict.fromkeys(data))
            else:
                syms = []
        except Exception:
            syms = []
        if target == "large":
            large = syms
        else:
            cand = syms

    # Fallbacks if empty
    if not large:
        try:
            with open("large_caps.json", "r") as f:
                large = json.load(f)
        except Exception:
            large = []
    if not cand:
        try:
            with open("candidates.json", "r") as f:
                cand = json.load(f)
        except Exception:
            cand = []

    return list(dict.fromkeys(large)), list(dict.fromkeys(cand))

def load_mcap_cache(cache_path: str) -> Optional[Dict[str, float]]:
    try:
        with open(cache_path, "r") as f:
            data = json.load(f)
        return data if isinstance(data, dict) else None
    except Exception:
        return None

# ------------------ Fetch helpers ------------------
def _pe_slab(pe: Optional[float]) -> Optional[str]:
    try:
        if pe is None: return None
        if pe < 10: return "0-10"
        if pe < 20: return "10-20"
        if pe < 30: return "20-30"
        if pe < 40: return "30-40"
        if pe < 50: return "40-50"
        if pe < 100: return "50-100"
        return "100+"
    except Exception:
        return None

def fetch_rows(symbols: List[str], mcap_cache: Optional[Dict[str, float]] = None, max_workers: int = 12, timeout_per: float = 10.0, force_refresh: bool = False) -> pd.DataFrame:
    """
    Fetch per-symbol data in parallel and return a DataFrame with columns:
    Symbol, Name, MarketCap, CMP, PE, Sector, PE Slab
    """
    syms = list(dict.fromkeys([s for s in symbols if isinstance(s, str) and s.strip()]))
    if not syms:
        return pd.DataFrame(columns=["Symbol","Name","MarketCap","CMP","PE","Sector","PE Slab"])

    def _work(sym: str):
        try:
            # Market Cap
            mcap = None
            if mcap_cache and not force_refresh:
                mcap = mcap_cache.get(sym)

            if mcap is None:
                mcap = _client().get_market_cap(sym)

            # Price & PE
            info = _client().price_info(sym) or {}
            cmp = None
            pe_val = None
            try:
                cmp = info.get("priceInfo", {}).get("lastPrice")
            except Exception:
                pass
            try:
                pe_val = info.get("metadata", {}).get("pdSectorPe")
            except Exception:
                pe_val = None
            if pe_val is None:
                try:
                    pe_val = _client().get_pe(sym)
                    if isinstance(pe_val, dict):
                        pe_val = pe_val.get("pe")
                except Exception:
                    pe_val = None

            # Name & Sector
            name = (
                (info.get("info", {}) or {}).get("companyName")
                or (info.get("metadata", {}) or {}).get("companyName")
                or sym
            )
            sector = None
            try:
                sector = _client().get_Sector(sym)
            except Exception:
                pass

            return {
                "Symbol": sym,
                "Name": name,
                "MarketCap": mcap,
                "CMP": cmp,
                "PE": pe_val,
                "Sector": sector,
                "PE Slab": _pe_slab(float(pe_val)) if isinstance(pe_val, (int, float)) else None,
            }
        except Exception:
            return {
                "Symbol": sym,
                "Name": sym,
                "MarketCap": None,
                "CMP": None,
                "PE": None,
                "Sector": None,
                "PE Slab": None,
            }

    rows = []
    with ThreadPoolExecutor(max_workers=max_workers) as ex:
        futs = {ex.submit(_work, s): s for s in syms}
        for fut in as_completed(futs):
            try:
                rows.append(fut.result(timeout=timeout_per))
            except Exception:
                sym = futs[fut]
                rows.append({
                    "Symbol": sym,
                    "Name": sym,
                    "MarketCap": None,
                    "CMP": None,
                    "PE": None,
                    "Sector": None,
                    "PE Slab": None,
                })

    return pd.DataFrame(rows)

# ------------------ Corp actions from TODAY (IST) ------------------
def _date_str(dt) -> str:
    return dt.strftime("%d-%m-%Y")

def _today_ist_str() -> str:
    return _date_str(datetime.now(IST))

def _end_date_ist_str(days_ahead: int) -> str:
    return _date_str(datetime.now(IST) + timedelta(days=days_ahead))

def fetch_dividends_from_today(days_ahead: int = 90) -> List[Dict]:
    start = _today_ist_str()
    end = _end_date_ist_str(days_ahead)
    data = _client().get_dividends(start, end)
    if hasattr(data, "to_dict"):
        return data.to_dict(orient="records")
    return list(data or [])

def fetch_agms_from_today(days_ahead: int = 90) -> List[Dict]:
    start = _today_ist_str()
    end = _end_date_ist_str(days_ahead)
    data = _client().get_agms(start, end)
    if hasattr(data, "to_dict"):
        return data.to_dict(orient="records")
    return list(data or [])
