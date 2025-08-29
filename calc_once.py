"""
One-off calculator for given Large Cap list.
- Reads the fixed list of symbols (below)
- Fetches CMP, Market Cap, Sector, PE (stock), computes PE Slab
- Saves CSV/Excel
Run:
    pip install pandas xlsxwriter
    # ensure NseUtility.py and NSE_Download.py are in the same folder
    python calc_once.py
"""
import io
import pandas as pd
import numpy as np
from pathlib import Path
from datetime import datetime
from typing import Dict, Any, List, Optional
from data_service import large_cap_symbols
from pprint import pprint
import NseUtility

from concurrent.futures import ThreadPoolExecutor, as_completed
import threading
from NseUtility import NseUtils

from concurrent.futures import ThreadPoolExecutor, as_completed
import threading
from NseUtility import NseUtils

_tls = threading.local()
def _client():
    if not hasattr(_tls, "nse"):
        _tls.nse = NseUtils()
    return _tls.nse

def get_market_caps(symbols, max_workers=12, timeout_per=8.0):
    out = {}
    symbols = list(dict.fromkeys(symbols))  # de-dupe
    def _work(sym):
        try:
            return sym, _client().get_market_cap(sym)
        except Exception:
            return sym, None

    with ThreadPoolExecutor(max_workers=max_workers) as ex:
        futs = {ex.submit(_work, s): s for s in symbols}
        for fut in as_completed(futs):
            sym = futs[fut]
            try:
                k, v = fut.result(timeout=timeout_per)
            except Exception:
                k, v = sym, None
            out[k] = v
    return out


# --------------------------------------
# 1. large cap universe (existing list)
LARGE_CAPS = [
    "RELIANCE", "TCS", "BHARTIARTL", "ICICIBANK", "SBIN", "HDFCBANK", "INFY",
    "HINDUNILVR", "LICI", "BAJFINANCE", "LT", "ITC", "MARUTI", "M&M", "HCLTECH",
    "KOTAKBANK", "SUNPHARMA", "ULTRACEMCO", "AXISBANK", "NTPC", "TITAN", "BAJAJFINSV",
    "ETERNAL", "DMART", "ONGC", "HAL", "ADANIPORTS", "BEL", "WIPRO", "ADANIENT",
    "POWERGRID", "JSWSTEEL", "TATAMOTORS", "BAJAJ-AUTO", "ASIANPAINT", "INDIGO",
    "COALINDIA", "ADANIPOWER", "NESTLEIND", "JIOFIN", "HYUNDAI", "IOC", "TATASTEEL",
    "TRENT", "GRASIM", "DLF", "SBILIFE", "HINDZINC", "VBL", "VEDL", "EICHERMOT",
    "HDFCLIFE", "DIVISLAB", "IRFC", "HINDALCO", "PIDILITIND", "LTIM", "TVSMOTOR",
    "ADANIGREEN", "TECHM", "BAJAJHLDNG", "AMBUJACEM", "BRITANNIA", "BPCL", "GODREJCP",
    "PFC", "SOLARINDS", "CIPLA", "HDFCAMC", "LODHA", "CHOLAFIN", "TORNTPHARM",
    "BANKBARODA", "TATAPOWER", "ENRIN", "PNB", "MAXHEALTH", "BOSCHLTD", "GAIL",
    "SHRIRAMFIN", "APOLLOHOSP", "INDHOTEL", "SIEMENS", "SHREECEM", "MAZDOCK",
    "MUTHOOTFIN", "TATACONSUM", "CGPOWER", "ABB", "CUMMINSIND", "POLYCAB", "DRREDDY",
    "MANKIND", "SWIGGY", "HEROMOTOCO", "DIXON", "JINDALSTEL", "ZYDUSLIFE", "IDBI",
    "MOTHERSON", "UNIONBANK", "RECLTD", "CANBK", "HAVELLS", "UNITDSPR", "ADANIENSOL",
    "BAJAJHFL", "ICICIGI", "MARICO", "DABUR", "GMRAIRPORT", "BHARTIHEXA", "WAAREEENER",
    "NAUKRI", "INDUSTOWER", "JSWENERGY", "BSE", "ICICIPRULI", "INDIANB", "LUPIN",
    "NTPCGREEN", "POWERINDIA", "SRF", "PERSISTENT", "POLICYBZR", "HINDPETRO", "PAYTM",
    "NHPC", "SUZLON", "SBICARD", "ASHOKLEY", "OFSS", "UNOMINDA", "BHEL", "ABCAPITAL",
    "IOB", "IDEA", "ATGL", "PRESTIGE", "LLOYDSME", "GVT&D", "COROMANDEL", "FORTIS",
    "VMM", "ABBOTINDIA", "JSL", "GICRE", "NYKAA", "HDBFS", "PATANJALI", "RVNL", "OIL",
    "ALKEM", "TORNTPOWER", "FACT", "COLPAL", "JSWINFRA", "SCHAEFFLER", "BERGEPAINT",
    "NMDC", "MRF", "AUROPHARMA", "GODREJPROP", "OBEROIRLTY", "YESBANK", "INDUSINDBK",
    "TIINDIA", "SUPREMEIND", "COFORGE", "PIIND", "UPL", "IRCTC", "MFSL", "PHOENIXLTD",
    "SUNDARMFIN", "AUBANK", "LINDEINDIA", "GLENMARK", "GODFRYPHLP", "MPHASIS", "LTF",
    "MOTILALOFS", "BDL", "BHARATFORG", "JKCEMENT", "NAM-INDIA", "AIIL", "KALYANKJIL",
    "BANKINDIA", "PAGEIND", "IDFCFIRSTB"
]

# 2. Mid Cap Near to Become LC
CANDIDATES = [
    "ITCHOTEL", "SAIL", "UBL", "HEXAWARE", "BIOCON", "FEDERALBNK",
    "GLAXO", "ANTHEMBIO", "LAURUSLABS", "LTTS", "PREMIERENERGY",
    "APLAPOLLO", "BALKRISIND", "VOLTAS", "TATACOMM", "DALBHARAT",
    "360ONE", "COCHINSHIP", "GODREJIND", "PGHH", "JUBLFOOD",
    "HUDCO", "KAYNES", "MAHABANK", "IRBINFRA" , "PETRONET",
    "CONCOR", "DATAINFRA"
]
# (⚠️ double-check NSE trading symbols, I mapped your names to likely tickers)

# Fetch in parallel
MARKET_CAP_LARGE = get_market_caps(LARGE_CAPS, max_workers=12)
MARKET_CAP_CANDIDATES = get_market_caps(CANDIDATES, max_workers=12)

# You now have two dicts
# print("Large Caps (sample):", list(MARKET_CAP_LARGE.items()))
# print("Candidate Caps (sample):", list(MARKET_CAP_CANDIDATES.items()))

def build_large_and_candidate_caches(refresh: bool = False) -> Tuple[Dict[str, float], Set[str], Dict[str, float], Set[str]]:
    mcap_large, large_set = build_cache(LARGE_CAPS, "market_caps_large.json", refresh=refresh)
    mcap_cands, cand_set = build_cache(CANDIDATES, "market_caps_candidates.json", refresh=refresh)
    return mcap_large, large_set, mcap_cands, cand_set


import json
with open("market_caps_large.json","w") as f:
    json.dump(MARKET_CAP_LARGE, f, indent=2)
with open("market_caps_candidates.json","w") as f:
    json.dump(MARKET_CAP_CANDIDATES, f, indent=2)
