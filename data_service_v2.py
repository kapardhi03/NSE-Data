import json
import threading
from concurrent.futures import ThreadPoolExecutor, as_completed
from typing import Dict, Any, List, Optional, Tuple
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo
import pandas as pd
from NseUtility import NseUtils
from Screener.ScreenerUtility import ScreenerUtils

IST = ZoneInfo("Asia/Kolkata")

# ------------------ Thread-local client ------------------
_tls = threading.local()
def _client() -> NseUtils:
    if not hasattr(_tls, "nse"):
        _tls.nse = NseUtils()
        _tls.src = ScreenerUtils()
    return _tls.nse

def _screener() -> ScreenerUtils:
    if not hasattr(_tls, "src"):
        _tls.src = ScreenerUtils()
    return _tls.src

# ------------------ Helper functions ------------------
def safe_float(value, default=None):
    """Safely convert value to float, return default if conversion fails"""
    if value is None:
        return default
    try:
        if isinstance(value, str):
            value = value.strip()
            if value in ['', 'N/A', 'None', 'nan', '-', 'null']:
                return default
        return float(value)
    except (ValueError, TypeError):
        return default

def safe_int(value, default=None):
    """Safely convert value to int, return default if conversion fails"""
    if value is None:
        return default
    try:
        if isinstance(value, str):
            value = value.strip()
            if value in ['', 'N/A', 'None', 'nan', '-', 'null']:
                return default
        return int(float(value))  # Convert via float first to handle strings like "123.0"
    except (ValueError, TypeError):
        return default

def safe_str(value, default=""):
    """Safely convert value to string"""
    if value is None:
        return default
    try:
        return str(value).strip()
    except:
        return default

# ------------------ Symbol loaders ------------------
def load_symbol_sets():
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

def load_mcap_cache(cache_path: str):
    try:
        with open(cache_path, "r") as f:
            data = json.load(f)
        return data if isinstance(data, dict) else None
    except Exception:
        return None

# ------------------ Fetch helpers ------------------
def _pe_slab(pe: Optional[float]) :
    try:
        if pe is None or pd.isna(pe): 
            return None
        pe = float(pe)
        if pe < 10: return "0-10"
        if pe < 20: return "10-20"
        if pe < 30: return "20-30"
        if pe < 40: return "30-40"
        if pe < 50: return "40-50"
        if pe < 100: return "50-100"
        return "100+"
    except (ValueError, TypeError):
        return None

def fetch_rows(symbols: List[str], mcap_cache: Optional[Dict[str, float]] = None, max_workers: int = 12, timeout_per: float = 10.0, force_refresh: bool = False) :
    """
    Fetch per-symbol data in parallel and return a DataFrame with columns:
    Symbol, Name, MarketCap, CMP, PE, Sector, PE Slab
    """
    syms = list(dict.fromkeys([s for s in symbols if isinstance(s, str) and s.strip()]))
    if not syms:
        return pd.DataFrame(columns=["Symbol","Name","MarketCap","CMP","PE","Sector","PE Slab"])

    def _work(sym: str):
        w = NseUtils()
        try:
            equity_infodata = w.equity_info(sym)
            
            # Market Cap - with safe conversion
            mcap = None
            if mcap_cache and not force_refresh:
                mcap = mcap_cache.get(sym)

            if mcap is None:
                try:
                    mcap = safe_float(equity_infodata["tradeData"]["marketDeptOrderBook"]["tradeInfo"]["totalMarketCap"])
                except Exception:
                    pass

            # Price & PE with safe conversion
            info = _client().price_info(sym) or {}
            cmp = None
            pe_val = None
            
            try:
                cmp = safe_float(info['data']['priceInfo']['lastPrice'])
            except Exception:
                pass
                
            try:
                pe_val = safe_float(equity_infodata['metadata']['pdSectorPe'])
            except Exception:
                pe_val = None
                
            if pe_val is None:
                try:
                    pe_result = _client().get_pe(sym)
                    if isinstance(pe_result, dict):
                        pe_val = safe_float(pe_result.get("pe"))
                    else:
                        pe_val = safe_float(pe_result)
                except Exception:
                    pe_val = None

            # Name & Sector with safe conversion
            name = safe_str(
                (info.get("info", {}) or {}).get("companyName") or
                (info.get("metadata", {}) or {}).get("companyName") or
                sym
            )
            
            sector = None
            try:
                sector = safe_str(_client().get_Sector(sym))
                if sector in ['', 'None', 'nan']:
                    sector = None
            except Exception:
                pass
            
            # 52 week high/low with safe conversion
            _52wh = None
            _52wl = None
            try:
                res = w.get_52week_high_low(sym)
                _52wh = safe_float(res['52 Week High'])
                _52wl = safe_float(res['52 Week Low'])
            except Exception:
                pass
            
            # VWAP with safe conversion
            VWAP = None
            try:
                VWAP = safe_float(equity_infodata['priceInfo']['vwap'])
            except Exception:
                print(f"failed at fetching VWAP")
                pass
            
            # Total traded volume with safe conversion
            totalTradedVolume = None
            try:
                totalTradedVolume = safe_float(equity_infodata['tradeData']['marketDeptOrderBook']['tradeInfo']['totalTradedVolume'])
            except Exception:
                print(f"failed at fetching totalTradedVolume")
                pass
                
            # Percentage change with safe conversion
            pChange = None
            try:
                pChange = safe_float(equity_infodata["priceInfo"]["pChange"])
            except Exception:
                print(f"failed at fetching pChange")
                pass
            
            # Promoter and public holdings with safe conversion
            prom_per, public_per = None, None
            try:
                prompub = w.get_Promotors_and_Public(sym)
                if prompub:
                    prom_per = safe_float(prompub.get("Promotor", "").replace('%', ''))
                    public_per = safe_float(prompub.get("Public", "").replace('%', ''))
            except Exception:
                print(f"failed at fetching prom_per")
                pass
            
            # Promoter pledge with safe conversion
            prom_pledge = None
            try:
                promps = w.get_Promotors_Pledge(sym)
                if promps is not None:
                    prom_pledge = safe_float(str(promps).replace('%', ''))
            except Exception:
                print(f"failed at fetching prom pledge")
                pass

            eps, growth_ttm = None, None
            try:
                eps = _screener().get_latest_eps(sym)
                growth_ttm = _screener().get_ttm_profit_growth(sym)
                # growth_ttm = safe_float(growth_ttm)
            except Exception:
                print(f"failed at fetching eps, grwth")
                pass

            grahams_value = None
            try:
                grahams_value = get_grahams_value(eps=eps, gr=growth_ttm)
            except Exception:
                print(f"failed at fetching grahams")
                pass
            
            return {
                "Symbol": safe_str(sym),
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
                "TTM": growth_ttm,
                "Graham's Value": grahams_value,
            }
        except Exception as e:
            print(f"Error processing {sym}: {e}")
            return {
                "Symbol": safe_str(sym),
                "Name": safe_str(sym),
                "MarketCap": None,
                "CMP": None,
                "PE": None,
                "Sector": None,
                "PE Slab": None,
                "52WH": None,
                "52WL": None,
                "VWAP": None,
                "TradeVolume": None,
                "Change%": None,
                "Public Holding %": None,
                "Promotor Holding %": None,
                "Promotor Pledge %": None,
                "eps": None,
                "TTM": None,
                "Graham's Value": None,
            }

    rows = []
    with ThreadPoolExecutor(max_workers=max_workers) as ex:
        futs = {ex.submit(_work, s): s for s in syms}
        for fut in as_completed(futs):
            try:
                rows.append(fut.result(timeout=timeout_per))
            except Exception as e:
                sym = futs[fut]
                print(f"Timeout/Error for {sym}: {e}")
                rows.append({
                    "Symbol": safe_str(sym),
                    "Name": safe_str(sym),
                    "MarketCap": None,
                    "CMP": None,
                    "PE": None,
                    "Sector": None,
                    "PE Slab": None,
                    "52WH": None,
                    "52WL": None,
                    "VWAP": None,
                    "TradeVolume": None,
                    "Change%": None,
                    "Public Holding %": None,
                    "Promotor Holding %": None,
                    "Promotor Pledge %": None,
                    "eps": None,
                    "TTM": None,
                    "Graham's Value": None,
                })

    return pd.DataFrame(rows)

# ------------------ Corp actions from TODAY (IST) ------------------
def _date_str(dt):
    return dt.strftime("%d-%m-%Y")

def _today_ist_str():
    return _date_str(datetime.now(IST))

def _end_date_ist_str(days_ahead: int):
    return _date_str(datetime.now(IST) + timedelta(days=days_ahead))

def fetch_dividends_from_today(days_ahead: int = 90):
    start = _today_ist_str()
    end = _end_date_ist_str(days_ahead)
    data = _client().get_dividends(start, end)
    if hasattr(data, "to_dict"):
        return data.to_dict(orient="records")
    return list(data or [])

def fetch_agms_from_today(days_ahead: int = 90):
    start = _today_ist_str()
    end = _end_date_ist_str(days_ahead)
    data = _client().get_agms(start, end)
    if hasattr(data, "to_dict"):
        return data.to_dict(orient="records")
    return list(data or [])

# ------------------ Graham's Equation ------------------
def get_grahams_value(eps: float, gr, Y: float = 6.75, as_int: bool = False):
    """
    Calculate Graham's intrinsic value.
    If Screener blocks or invalid inputs are passed, returns None instead of crashing.
    """
    try:
        if eps is None:
            return None
        if Y <= 0:
            return None

        # Handle growth rate
        if isinstance(gr, str):
            gr = gr.replace("%", "").strip()
        gr = safe_float(gr, 0.0)

        num = float(eps) * (8.5 + 2.0 * float(gr)) * 4.4
        value = num / float(Y)

        return int(round(value)) if as_int else round(value, 2)

    except Exception as e:
        print(f"[ERROR:get_grahams_value] eps={eps}, gr={gr}, Y={Y} → {e}")
        return None


from pprint import pprint
# eps = 65.65
# gr = 2
# pprint(get_grahams_value(eps, gr))

# pprint(fetch_rows(['INFY']))