# fundamentals_cache.py
import os, json

FUNDAMENTALS_CACHE_FILE = "cache/fundamentals_cache.json"

def save_fundamentals_cache(all_data: dict):
    CACHED_FIELDS = [
        "MarketCap", "CMP", "eps", "EPS_TTM", "Growth", "Graham's Value",
        "PE", "PE Slab", "52WH", "52WL", "VWAP", "TradeVolume", "Change%", "CValuation%",
        "Public Holding %", "Promotor Holding %", "Promotor Pledge %",
        "Sector"
    ]
    cache = {}
    for sym, metrics in all_data.items():
        cache[sym] = {k: v for k, v in metrics.items() if k in CACHED_FIELDS}

    os.makedirs("cache", exist_ok=True)
    with open(FUNDAMENTALS_CACHE_FILE, "w") as f:
        json.dump(cache, f, indent=2)

def load_fundamentals_cache() -> dict:
    if os.path.exists(FUNDAMENTALS_CACHE_FILE):
        with open(FUNDAMENTALS_CACHE_FILE, "r") as f:
            return json.load(f)
    return {}
