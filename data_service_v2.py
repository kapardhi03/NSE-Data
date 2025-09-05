# data_service_v2.py
import json
import threading
from concurrent.futures import ThreadPoolExecutor, as_completed
from typing import Dict, Any, List, Optional, Tuple
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo
import functools
import pandas as pd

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
    # if string like "21%" or "0.21" or "21"
    if isinstance(v, str):
        s = v.strip()
        # remove percent sign if present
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

    # If number looks like whole percent (e.g. 21), convert to decimal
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
    """
    Extract/normalize compounded_profit_growth object from a summary entry.
    Expected shape in source (examples):
      {
        "10y": 0.21, "5y": 0.21, "3y": 0.23, "ttm": 0.04, "GrowthRate": 0.21
      }
    This function is defensive: normalizes values to decimal fractions.
    """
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
    # If GrowthRate missing or None, derive as average of 10y & 5y if possible
    if out.get("GrowthRate") is None:
        a = out.get("10y"); b = out.get("5y")
        if a is not None and b is not None:
            out["GrowthRate"] = (a + b) / 2.0
    return out

def fetch_screener_data(symbols: List[str], summary_paths: Optional[List[str]] = None) -> Dict[str, dict]:
    """
    Return screener info for the requested symbols by reading local summary JSON files.

    Output per symbol:
      {
        "EPS": <float | None>,           # quarterly_latest EPS (preferred)
        "TTM": <float | None>,           # growth decimal (e.g. 0.04) used for Graham
        "EPS_TTM": <float | None>,       # trailing/annual EPS (annual_prev) if available
        "growth": <dict | None>,         # raw growth object from JSON
        "compounded_profit_growth": {10y,5y,3y,ttm,GrowthRate} or None,
        "_raw": <original entry>
      }
    """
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

        # EPS block extraction (quarterly_latest preferred)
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

        # growth extraction: prefer components.ttm_profit_growth, else growth.estimate
        try:
            growth_obj = entry.get("growth")
            if isinstance(growth_obj, dict):
                comps = growth_obj.get("components") or {}
                # ttm_profit_growth might be decimal (0.04) or percent-like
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

        # compounded profit growth (new top-level object)
        cpg_obj = _parse_compounded_profit_growth(entry)

        # numeric cleaning
        eps_clean = safe_float(eps_val)
        eps_ttm_clean = safe_float(eps_ttm_val)
        growth_ttm_clean = _ensure_decimal_pct(growth_ttm_profit)

        out[key] = {
            "EPS": eps_clean,
            # TTM here intentionally holds the growth decimal (e.g. 0.04) per your request
            "TTM": growth_ttm_clean,
            # Keep trailing EPS (annual_prev) separately as EPS_TTM
            "EPS_TTM": eps_ttm_clean,
            "Growth_Rate": growth_rate_clean,
            "compounded_profit_growth": cpg_obj,
            # "_raw": entry,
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

    screener_results = fetch_screener_data(syms)

    def _work(sym: str) -> Dict[str, Any]:
        client = _client()
        try:
            # Cache dict per symbol
            cache = {}

            # Equity Info (main source)
            try:
                equity_info = client.equity_info(sym) or {}
                cache["equity_info"] = equity_info
            except Exception:
                equity_info = {}
                cache["equity_info"] = {}

            # Price Info (secondary source)
            try:
                price_info = client.price_info(sym) or {}
                cache["price_info"] = price_info
            except Exception:
                price_info = {}
                cache["price_info"] = {}

            # ---- Market Cap ----
            mcap = None
            try:
               mcap = cache["equity_info"]["MarketCap"]
            except Exception:
                mcap = None

            # ---- CMP ----
            cmp = safe_float(
                price_info.get("data", {}).get("priceInfo", {}).get("lastPrice")
                or price_info.get("lastPrice")
                or price_info.get("last_traded_price")
            )

            # ---- PE ----
            pe_val = safe_float(cache["equity_info"]["PE"])

            # ---- Name ----
            name = safe_str(
                price_info.get("info", {}).get("companyName")
                or price_info.get("metadata", {}).get("companyName")
                or equity_info.get("metadata", {}).get("companyName")
                or sym
            )

            # ---- Sector (avoid extra call, pull directly) ----
            sector = safe_str(
                cache["equity_info"]["Sector"]
            )

            # ---- 52 Week High/Low (avoid extra call, pull directly) ----
            _52wh = safe_float(
                price_info.get("priceInfo", {}).get("weekHighLow", {}).get("max")
                or price_info.get("52WeekHigh")
            )
            _52wl = safe_float(
                price_info.get("priceInfo", {}).get("weekHighLow", {}).get("min")
                or price_info.get("52WeekLow")
            )

            # ---- VWAP ----
            VWAP = safe_float(cache["price_info"]["VWAP"])

            # ---- Volume & Change ----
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

            # ---- Promoter / Public Holdings ----
            prom_per = public_per = prom_pledge = None
            try:
                prompub = client.get_Promotors_and_Public(sym) or {}
                prom_per = safe_float(str(prompub.get("Promotor") or prompub.get("Promoter") or "").replace("%", ""))
                public_per = safe_float(str(prompub.get("Public") or "").replace("%", ""))
            except Exception:
                pass
            try:
                promps = client.get_Promotors_Pledge(sym)
                prom_pledge = safe_float(str(promps).replace("%", "")) if promps else None
            except Exception:
                pass

            # ---- Screener data ----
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
                "Growth": gr,
                "EPS_TTM": eps_ttm,
                "Graham's Value": grahams_value,
            }
        except Exception as e:
            print(f"[ERROR] {sym}: {e}")
            return {"Symbol": sym, "Name": sym}


    rows: List[Dict[str, Any]] = []
    with ThreadPoolExecutor(max_workers=max_workers) as ex:
        futs = {ex.submit(_work, s): s for s in syms}
        for fut in as_completed(futs):
            try:
                rows.append(fut.result())
            except Exception as e:
                sym = futs.get(fut, "UNKNOWN")
                print(f"[ERROR] worker for {sym} raised: {e}")
                rows.append({"Symbol": sym, "Name": sym})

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
