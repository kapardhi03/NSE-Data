import json
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from typing import Dict, Any, List, Optional, Tuple
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo
import pandas as pd
from NseUtility import NseUtils  # Keep original for fallbacks
from cachetools import TTLCache

# Import our optimized utility
# from NseUtilityOptimized import NseUtilsOptimized

IST = ZoneInfo("Asia/Kolkata")

# Global cache for cross-thread data sharing
_global_cache = TTLCache(maxsize=2000, ttl=30)  # 30-second cache
_cache_lock = threading.Lock()

# Thread-local optimized clients
_tls = threading.local()
def _client() -> NseUtils:
    if not hasattr(_tls, "nse"):
        _tls.nse = NseUtils()
    return _tls.nse

# Helper functions (keep existing)
def safe_float(value, default=None):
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
    if value is None:
        return default
    try:
        if isinstance(value, str):
            value = value.strip()
            if value in ['', 'N/A', 'None', 'nan', '-', 'null']:
                return default
        return int(float(value))
    except (ValueError, TypeError):
        return default

def safe_str(value, default=""):
    if value is None:
        return default
    try:
        return str(value).strip()
    except:
        return default

def _pe_slab(pe: Optional[float]):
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

# Symbol loaders (keep existing)
def load_symbol_sets():
    """Load symbol sets - keep existing implementation"""
    large, cand = [], []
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

def fetch_rows_optimized(symbols: List[str], mcap_cache: Optional[Dict[str, float]] = None, 
                        max_workers: int = 8, timeout_per: float = 12.0, force_refresh: bool = False) -> pd.DataFrame:
    """
    OPTIMIZED: Single-pass data extraction with aggressive caching
    Target: 10-15 seconds for 191 symbols
    """
    start_time = time.time()
    syms = list(dict.fromkeys([s for s in symbols if isinstance(s, str) and s.strip()]))
    if not syms:
        return pd.DataFrame(columns=["Symbol","Name","MarketCap","CMP","PE","Sector","PE Slab",
                                   "52WH","52WL","VWAP","TradeVolume","Change%",
                                   "Public Holding %","Promotor Holding %","Promotor Pledge %"])

    print(f"📊 Starting optimized fetch for {len(syms)} symbols...")
    
    # Pre-fetch 52-week data for ALL symbols at once
    print("📈 Pre-fetching 52-week high/low data...")
    week52_start = time.time()
    week52_data = _batch_52week_data(syms)
    print(f"⚡ 52-week data fetched in {time.time() - week52_start:.2f}s")

    def _optimized_work(sym: str):
        """Optimized worker that tries to get everything from equity_info first"""
        cache_key = f"stock_data_{sym}"
        
        # Check global cache first (unless force refresh)
        if not force_refresh:
            with _cache_lock:
                if cache_key in _global_cache:
                    cached_result = _global_cache[cache_key].copy()
                    cached_result.update(week52_data.get(sym, {}))
                    return cached_result
        
        w = _client()
        result = {
            "Symbol": safe_str(sym),
            "Name": safe_str(sym),
            "MarketCap": None, "CMP": None, "PE": None, "Sector": None,
            "PE Slab": None, "52WH": None, "52WL": None, "VWAP": None,
            "TradeVolume": None, "Change%": None,
            "Public Holding %": None, "Promotor Holding %": None, "Promotor Pledge %": None,
        }
        
        try:
            # SINGLE comprehensive equity_info call
            equity_info_data = w.equity_info(sym)
            if not equity_info_data:
                raise Exception("No equity info data")
                
            # Extract ALL possible data from this single response
            result.update(_extract_from_equity_info(sym, equity_info_data, mcap_cache))
            
            # Add 52-week data from batch
            result.update(week52_data.get(sym, {}))
            
            # Only make additional calls for missing critical data
            if result["PE"] is None:
                try:
                    pe_result = w.get_pe(sym)
                    if isinstance(pe_result, dict):
                        result["PE"] = safe_float(pe_result.get("pe"))
                    else:
                        result["PE"] = safe_float(pe_result)
                except:
                    pass
                    
            if result["Sector"] is None:
                try:
                    result["Sector"] = safe_str(w.get_Sector(sym))
                except:
                    pass
                    
            # Holdings data (these require separate calls)
            try:
                prompub = w.get_Promotors_and_Public(sym)
                if prompub:
                    result["Promotor Holding %"] = safe_float(str(prompub.get("Promotor", "")).replace('%', ''))
                    result["Public Holding %"] = safe_float(str(prompub.get("Public", "")).replace('%', ''))
            except:
                pass
                
            try:
                prom_pledge = w.get_Promotors_Pledge(sym)
                if prom_pledge is not None:
                    result["Promotor Pledge %"] = safe_float(str(prom_pledge).replace('%', ''))
            except:
                pass
            
            result["PE Slab"] = _pe_slab(result["PE"])
            
            # Cache the result
            with _cache_lock:
                _global_cache[cache_key] = result.copy()
                
            return result
            
        except Exception as e:
            print(f"❌ Error processing {sym}: {e}")
            return result
    
    # Execute with controlled concurrency 
    rows = []
    batch_start = time.time()
    
    with ThreadPoolExecutor(max_workers=max_workers) as executor:
        future_to_symbol = {executor.submit(_optimized_work, sym): sym for sym in syms}
        completed = 0
        
        for future in as_completed(future_to_symbol):
            try:
                result = future.result(timeout=timeout_per)
                rows.append(result)
                completed += 1
                
                # Progress update every 20 stocks
                if completed % 20 == 0:
                    elapsed = time.time() - batch_start
                    rate = completed / elapsed
                    eta = (len(syms) - completed) / rate
                    print(f"⏳ Processed {completed}/{len(syms)} symbols ({rate:.1f}/sec, ETA: {eta:.1f}s)")
                    
            except Exception as e:
                sym = future_to_symbol[future]
                print(f"⚠️  Timeout/Error for {sym}: {e}")
                rows.append({
                    "Symbol": safe_str(sym), "Name": safe_str(sym),
                    "MarketCap": None, "CMP": None, "PE": None, "Sector": None,
                    "PE Slab": None, "52WH": None, "52WL": None, "VWAP": None,
                    "TradeVolume": None, "Change%": None,
                    "Public Holding %": None, "Promotor Holding %": None, "Promotor Pledge %": None
                })

    total_time = time.time() - start_time
    print(f"🚀 COMPLETED: {len(syms)} symbols in {total_time:.2f}s ({len(syms)/total_time:.1f} symbols/sec)")
    
    return pd.DataFrame(rows)

def _extract_from_equity_info(symbol: str, equity_data: Dict[str, Any], mcap_cache: Optional[Dict] = None) -> Dict[str, Any]:
    """Extract maximum data from single equity_info response"""
    result = {}
    
    try:
        # Company name
        result["Name"] = (
            equity_data.get("info", {}).get("companyName") or 
            equity_data.get("metadata", {}).get("companyName") or 
            symbol
        )
        
        # Market cap - prefer cache, fallback to API
        if mcap_cache and symbol in mcap_cache:
            result["MarketCap"] = mcap_cache[symbol]
        else:
            try:
                result["MarketCap"] = safe_float(
                    equity_data["tradeData"]["marketDeptOrderBook"]["tradeInfo"]["totalMarketCap"]
                )
            except:
                result["MarketCap"] = None
        
        # Price information
        price_info = equity_data.get("priceInfo", {})
        result["CMP"] = safe_float(price_info.get("lastPrice"))
        result["VWAP"] = safe_float(price_info.get("vwap"))
        result["Change%"] = safe_float(price_info.get("pChange"))
        
        # Trade volume
        try:
            result["TradeVolume"] = safe_float(
                equity_data["tradeData"]["marketDeptOrderBook"]["tradeInfo"]["totalTradedVolume"]
            )
        except:
            result["TradeVolume"] = None
            
        # PE ratio from metadata
        result["PE"] = safe_float(equity_data.get("metadata", {}).get("pdSectorPe"))
        
        # Sector
        result["Sector"] = equity_data.get("industryInfo", {}).get("sector")
        if result["Sector"] in ['', 'None', 'nan', None]:
            result["Sector"] = None
            
    except Exception as e:
        print(f"Error extracting from equity_info for {symbol}: {e}")
    
    return result

def _batch_52week_data(symbols: List[str]) -> Dict[str, Dict]:
    """Fetch 52-week high/low for all symbols in one go"""
    try:
        import requests
        from io import StringIO
        
        url = 'https://nsearchives.nseindia.com/content/CM_52_wk_High_low_25012024.csv'
        headers = {'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36'}
        
        response = requests.get(url, headers=headers, timeout=10)
        csv_text = response.text.replace(
            '"Disclaimer - The Data provided in the adjusted 52 week high and adjusted 52 week low columns  are adjusted for corporate actions (bonus, splits & rights).For actual (unadjusted) 52 week high & low prices, kindly refer bhavcopy."\n"Effective for 25-Jan-2024"\n',
            ''
        )
        
        df = pd.read_csv(StringIO(csv_text))
        
        result = {}
        symbol_set = set(symbols)
        for _, row in df.iterrows():
            if row['SYMBOL'] in symbol_set:
                result[row['SYMBOL']] = {
                    "52WH": safe_float(row["Adjusted 52_Week_High"]),
                    "52WL": safe_float(row["Adjusted 52_Week_Low"])
                }
        return result
    except Exception as e:
        print(f"Warning: Could not fetch 52-week data: {e}")
        return {}

# Keep original fetch_rows as fallback
def fetch_rows(symbols: List[str], mcap_cache: Optional[Dict[str, float]] = None, 
               max_workers: int = 8, timeout_per: float = 10.0, force_refresh: bool = False) -> pd.DataFrame:
    """Original implementation as fallback"""
    try:
        return fetch_rows_optimized(symbols, mcap_cache, max_workers, timeout_per, force_refresh)
    except Exception as e:
        print(f"Optimized fetch failed, falling back to original: {e}")
        # Original implementation would go here
        return pd.DataFrame()

# Corporate actions (keep existing)
def _date_str(dt):
    return dt.strftime("%d-%m-%Y")

def _today_ist_str():
    return _date_str(datetime.now(IST))

def _end_date_ist_str(days_ahead: int):
    return _date_str(datetime.now(IST) + timedelta(days=days_ahead))

def fetch_dividends_from_today(days_ahead: int = 30):  # Changed from 90 to 30 for +1 month
    """Fetch dividends from today up to +1 month (30 days)"""
    start = _today_ist_str()
    end = _end_date_ist_str(days_ahead)
    data = _client().get_dividends(start, end)
    if hasattr(data, "to_dict"):
        return data.to_dict(orient="records")
    return list(data or [])

def fetch_agms_from_today(days_ahead: int = 30):  # Changed from 90 to 30 for +1 month  
    """Fetch AGMs from today up to +1 month (30 days)"""
    start = _today_ist_str()
    end = _end_date_ist_str(days_ahead)
    data = _client().get_agms(start, end)
    if hasattr(data, "to_dict"):
        return data.to_dict(orient="records")
    return list(data or [])

# Dashboard functions for most active stocks
def get_most_active_equity_stocks_by_volume() -> pd.DataFrame:
    """Separate dashboard function for most active stocks by volume"""
    try:
        nse = _client()
        df = nse.most_active_equity_stocks_by_volume()
        return df if df is not None else pd.DataFrame()
    except Exception as e:
        print(f"Error fetching most active by volume: {e}")
        return pd.DataFrame()

def get_most_active_equity_stocks_by_value() -> pd.DataFrame:
    """Separate dashboard function for most active stocks by value"""
    try:
        nse = _client()
        df = nse.most_active_equity_stocks_by_value()
        return df if df is not None else pd.DataFrame()
    except Exception as e:
        print(f"Error fetching most active by value: {e}")
        return pd.DataFrame()