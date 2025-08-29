import json
import threading
from concurrent.futures import ThreadPoolExecutor, as_completed
from typing import Dict, Any, List, Optional
import pandas as pd
import numpy as np
from pprint import pprint
from NseUtility import NseUtils

# ------------------ Thread-local client ------------------
_tls = threading.local()
def _client() -> NseUtils:
    if not hasattr(_tls, "nse"):
        _tls.nse = NseUtils()
    return _tls.nse

# ------------------ Symbol loaders ------------------
def load_symbols_from_json(path: str):
    with open(path, "r") as f:
        data = json.load(f)
    return list(data.keys())

def load_symbol_sets(large_json="market_caps_large.json", cand_json="market_caps_candidates.json"):
    return load_symbols_from_json(large_json), load_symbols_from_json(cand_json)

# ------------------ Market Cap cache helpers ------------------
def load_mcap_cache(path: str):
    with open(path, "r") as f:
        return json.load(f)

def save_mcap_cache(path: str, cache: Dict[str, Optional[float]]):
    with open(path, "w") as f:
        json.dump(cache, f, indent=2)

# ------------------ Fast Market Cap fetch ------------------
def get_market_caps_fast(symbols: List[str], max_workers=16, timeout_per=8.0):
    symbols = list(dict.fromkeys(symbols))

    def _work(sym: str):
        try:
            return sym, _client().get_market_cap(sym)
        except Exception:
            return sym, None

    out: Dict[str, Optional[float]] = {}
    with ThreadPoolExecutor(max_workers=max_workers) as ex:
        futures = {ex.submit(_work, s): s for s in symbols}
        for fut in as_completed(futures):
            sym = futures[fut]
            try:
                k, v = fut.result(timeout=timeout_per)
            except Exception:
                k, v = sym, None
            out[k] = v
    return out

# ------------------ Core fetcher (engine) ------------------
def fetch_rows(
    symbols: List[str],
    mcap_cache: Optional[Dict[str, Optional[float]]] = None,
    max_workers: int = 16,
    timeout_per: float = 10.0
):
    symbols = list(dict.fromkeys(symbols))

    def _row(sym: str):
        w = _client()
        try:
            info = w.equity_info(sym)
            if not info:
                return None

            # Basic identity
            name   = (info.get("info", {}) or {}).get("companyName") or sym
            sector = (info.get("industryInfo", {}) or {}).get("sector")

            # Price info
            priceinfo = (info.get("priceInfo", {}) or {})
            cmp_ = priceinfo.get("lastPrice")
            pe   = w.get_stock_pe(sym)
            # Market cap (cache first)
            mcap = None
            if mcap_cache is not None:
                mcap = mcap_cache.get(sym)
            if mcap is None:
                try:
                    mcap = w.get_market_cap(sym)
                except Exception:
                    mcap = None

            return {
                "Symbol": sym,
                "Name": name,
                "CMP": cmp_,
                "MarketCap": mcap,
                "Sector": sector,
                "PE": pe,
                "PEG": None,
            }
        except Exception:
            return None


    rows: List[Dict[str, Any]] = []
    with ThreadPoolExecutor(max_workers=max_workers) as ex:
        futures = [ex.submit(_row, s) for s in symbols]
        for fut in as_completed(futures):
            try:
                r = fut.result(timeout=timeout_per)
            except Exception:
                r = None
            if r:
                rows.append(r)
    if not rows:
        return pd.DataFrame(columns=["Symbol","Name","MarketCap","CMP","PE", "Sector","PE Slab"])

    df = pd.DataFrame(rows)

    # ---- fix PE None issue ----
    df["PE"] = pd.to_numeric(df["PE"], errors="coerce")

    # PE Slabs
    bins = [0,10,20,30,40,50,100, float("inf")]
    labels = ["0-10","10-20","20-30","30-40","40-50","50-100","100+"]
    df["PE Slab"] = pd.cut(df["PE"], bins=bins, labels=labels, right=False)

    return df.sort_values(["Sector","Name"], na_position="last").reset_index(drop=True)


if __name__ == "__main__":
    large_syms, cand_syms = load_symbol_sets()
    print("Large cap symbols loaded:", len(large_syms))
    print("Candidate symbols loaded:", len(cand_syms))

    # Test on first 5 large cap symbols
    df = fetch_rows(large_syms[:], max_workers=8)
    pprint(df)
