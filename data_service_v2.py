import json
import threading
from concurrent.futures import ThreadPoolExecutor, as_completed
from typing import Dict, Any, List, Optional
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo
import pandas as pd
import requests
from NseUtility import NseUtils

IST = ZoneInfo("Asia/Kolkata")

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
            v = value.strip().replace(",", "")
            if v in ["", "N/A", "None", "nan", "-", "null"]:
                return default
            return float(v)
        return float(value)
    except (ValueError, TypeError):
        return default

def safe_str(value, default=""):
    try:
        return str(value).strip() if value is not None else default
    except:
        return default

# ------------------ Symbol loaders ------------------
def load_symbol_sets():
    large, cand = [], []
    for path, target in [("market_caps_large.json", "large"), ("market_caps_candidates.json", "cand")]:
        try:
            with open(path, "r") as f:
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

def load_mcap_cache(cache_path: str):
    try:
        with open(cache_path, "r") as f:
            data = json.load(f)
        return data if isinstance(data, dict) else None
    except Exception:
        return None

# ------------------ Screener Batch API ------------------
SCREENER_URL = "http://localhost:8000/screener/batch"

def fetch_screener_data(symbols: List[str], timeout=60):
    """
    Call screener batch endpoint once for all symbols.
    Returns dict {symbol: {EPS, TTM}}
    """
    try:
        resp = requests.post(SCREENER_URL, json={"symbols": symbols}, timeout=timeout)
        resp.raise_for_status()
        data = resp.json().get("data", {})
        return data if isinstance(data, dict) else {}
    except Exception as e:
        print(f"[ERROR] Screener batch fetch failed: {e}")
        return {}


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
    except:
        return None

# ------------------ Main fetch ------------------
def fetch_rows(symbols: List[str], mcap_cache: Optional[Dict[str, float]] = None,
               max_workers: int = 6, timeout_per: float = 15.0, force_refresh: bool = False):
    """
    Fetch per-symbol NSE data in parallel and merge with Screener batch results.
    """
    syms = list(dict.fromkeys([s for s in symbols if isinstance(s, str) and s.strip()]))
    if not syms:
        return pd.DataFrame(columns=["Symbol","Name","MarketCap","CMP","PE","Sector","PE Slab"])

    # 🔹 Fetch screener data once
    screener_results = fetch_screener_data(syms)

    def _work(sym: str):
        w = NseUtils()
        try:
            equity_info = {}
            try:
                equity_info = w.equity_info(sym) or {}
            except Exception:
                equity_info = {}

            # Market Cap
            mcap = mcap_cache.get(sym) if (mcap_cache and not force_refresh) else None
            if mcap is None:
                mcap = safe_float(
                    equity_info.get("tradeData", {})
                            .get("marketDeptOrderBook", {})
                            .get("tradeInfo", {})
                            .get("totalMarketCap")
                )

            # Price & PE
            cmp, pe_val, price_info = None, None, {}
            try:
                price_info = _client().price_info(sym) or {}
                cmp = safe_float(
                    price_info.get("data", {}).get("priceInfo", {}).get("lastPrice")
                )
            except Exception:
                price_info = {}

            pe_val = safe_float(
                equity_info.get("metadata", {}).get("pdSectorPe")
            )

            # Name & Sector
            name = safe_str(
                price_info.get("info", {}).get("companyName")
                or price_info.get("metadata", {}).get("companyName")
                or sym
            )
            sector = safe_str(
                _client().get_Sector(sym) if hasattr(_client(), "get_Sector") else None
            )

            # 52-week high/low
            _52wh = _52wl = None
            try:
                res = w.get_52week_high_low(sym) or {}
                _52wh = safe_float(res.get("52 Week High"))
                _52wl = safe_float(res.get("52 Week Low"))
            except Exception:
                pass

            # VWAP, Volume, %Change
            VWAP = safe_float(
                equity_info.get("priceInfo", {}).get("vwap")
            )
            totalTradedVolume = safe_float(
                equity_info.get("tradeData", {})
                        .get("marketDeptOrderBook", {})
                        .get("tradeInfo", {})
                        .get("totalTradedVolume")
            )
            pChange = safe_float(
                equity_info.get("priceInfo", {}).get("pChange")
            )

            # Holdings
            prom_per = public_per = prom_pledge = None
            try:
                prompub = w.get_Promotors_and_Public(sym) or {}
                prom_per = safe_float(str(prompub.get("Promotor", "")).replace("%", ""))
                public_per = safe_float(str(prompub.get("Public", "")).replace("%", ""))
            except Exception:
                pass
            try:
                promps = w.get_Promotors_Pledge(sym)
                prom_pledge = safe_float(str(promps).replace("%", "")) if promps else None
            except Exception:
                pass

            # 🔹 Screener results
            screener_data = screener_results.get(sym, {}) or {}
            eps = screener_data.get("EPS")
            ttm = screener_data.get("TTM")

            # Graham’s Value
            grahams_value = None
            try:
                if eps is not None:
                    grahams_value = get_grahams_value(eps, ttm)
            except Exception:
                pass

            return {
                "Symbol": sym,
                "Name": name,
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
                "Public Holding %": public_per,
                "Promotor Holding %": prom_per,
                "Promotor Pledge %": prom_pledge,
                "eps": eps,
                "TTM": ttm,
                "Graham's Value": grahams_value,
            }
        except Exception as e:
            print(f"[ERROR] {sym}: {e}")
            return {"Symbol": sym, "Name": sym}

    rows = []
    with ThreadPoolExecutor(max_workers=max_workers) as ex:
        futs = {ex.submit(_work, s): s for s in syms}
        for fut in as_completed(futs):
            rows.append(fut.result())

    return pd.DataFrame(rows)

# ------------------ Graham's Equation ------------------
def get_grahams_value(eps: float, gr, Y: float = 6.75, as_int: bool = False):
    if eps is None: return None
    if isinstance(gr, str):
        gr = gr.replace("%", "").strip()
    gr = safe_float(gr, 0.0)
    try:
        num = float(eps) * (8.5 + 2.0 * float(gr)) * 4.4
        value = num / float(Y)
        return int(round(value)) if as_int else round(value, 2)
    except:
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
