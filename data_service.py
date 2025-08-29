import concurrent.futures
from typing import Dict, Any, List, Optional
import traceback
import pandas as pd
import numpy as np
from NseUtility import NseUtils
from pprint import pprint

# Tweak these for latency and stability
MAX_WORKERS = 12
REQUEST_TIMEOUT = 8  # seconds per symbol

def _fetch_one(symbol: str):
    """
    Worker that instantiates its own NseUtils (safer threads),
    fetches details and returns a normalized dict for one symbol.
    """
    try:
        nse = NseUtils()
        # Fast check: ensure Large Cap by market cap
        category = nse.get_category(symbol)
        if category != "Large Cap":
            return None

        # Equity info (single API gives most fields)
        info = nse.equity_info(symbol)
        if not info:
            return None

        name = info.get("info", {}).get("companyName") or symbol
        # CMP (lastPrice)
        last_price = None
        try:
            last_price = info.get("priceInfo", {}).get("lastPrice")
            if last_price is None and "tradeData" in info:
                # fallback (sometimes nested in tradeInfo for special cases)
                last_price = (
                    info["tradeData"]
                        .get("marketDeptOrderBook", {})
                        .get("tradeInfo", {})
                        .get("lastPrice")
                )
        except Exception:
            pass

        # Market Cap (use dedicated helper for consistency)
        try:
            mcap = nse.get_market_cap(symbol)
        except Exception:
            mcap = None

        # Sector (prefer raw; avoid formatted string method)
        try:
            sector = info.get("industryInfo", {}).get("sector")
        except Exception:
            sector = None

        # Stock PE (NOT sector PE); rely on priceInfo.pE if present
        stock_pe = None
        try:
            stock_pe = info.get("priceInfo", {}).get("pE")
        except Exception:
            stock_pe = None

        # Assemble row
        row = {
            "Symbol": symbol,
            "Name": name,
            "CMP": last_price,
            "MarketCap": mcap,
            "Sector": sector,
            "PE": stock_pe,
            "PEG": None,  # Placeholder - requires EPS growth%
        }
        return row
    except Exception:
        traceback.print_exc()
        return None

from concurrent.futures import ThreadPoolExecutor, as_completed
from typing import List, Tuple, Dict, Optional
from NseUtility import NseUtils

LARGE_CAP_MIN_CR = 50000  # same threshold your get_category uses

def fetch_large_caps_fast(max_workers: int = 16,
                          timeout_per_future: Optional[float] = 10.0,
                          return_cache: bool = True
                         ) :
    """
    Parallel Large Cap discovery.
    Returns: (count, symbols, market_cap_cache_dict or None)
    """
    nse = NseUtils()
    symbols = nse.get_equity_full_list(list_only=True)

    def _check(symbol: str):
        # Each worker gets its own NseUtils (avoids shared Session issues)
        w = NseUtils()
        try:
            mc = w.get_market_cap(symbol)  # returns numeric market cap (₹ in Crores in your util)
            if mc is None:
                return None
            return (symbol, mc) if mc >= LARGE_CAP_MIN_CR else None
        except Exception:
            return None

    large_caps = []
    mc_cache = {}

    # 2) fan out
    with ThreadPoolExecutor(max_workers=max_workers) as ex:
        futures = {ex.submit(_check, s): s for s in symbols}
        for fut in as_completed(futures):
            try:
                res = fut.result(timeout=timeout_per_future)
            except Exception:
                continue
            if res:
                sym, mc = res
                large_caps.append(sym)
                if return_cache:
                    mc_cache[sym] = mc

    large_caps.sort()
    return (len(large_caps), large_caps, mc_cache if return_cache else None)
# fetch_large_caps_fast()
