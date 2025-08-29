# mcap_cache.py
import json, os, threading
from typing import Dict, Iterable, Tuple, Set
from concurrent.futures import ThreadPoolExecutor, as_completed
from NseUtility import NseUtils

# --- thread-local NSE client ---
_tls = threading.local()
def _client() -> NseUtils:
    if not hasattr(_tls, "nse"):
        _tls.nse = NseUtils()
    return _tls.nse

# --- core fetcher ---
def fetch_market_caps(symbols: Iterable[str], max_workers: int = 12, timeout_per: float = 8.0) -> Dict[str, float]:
    """
    Parallel fetch market caps for a unique list of symbols.
    Returns a dict {symbol: market_cap} (skips None).
    """
    uniq = list(dict.fromkeys(map(str, symbols)))   # de-dupe + stringify
    out: Dict[str, float] = {}

    def _work(sym: str):
        try:
            return sym, _client().get_market_cap(sym)
        except Exception:
            return sym, None

    with ThreadPoolExecutor(max_workers=max_workers) as ex:
        futs = {ex.submit(_work, s): s for s in uniq}
        for fut in as_completed(futs):
            sym = futs[fut]
            try:
                k, v = fut.result(timeout=timeout_per)
            except Exception:
                k, v = sym, None
            if v is not None:
                out[k] = v
    return out

# --- cache builder/loader ---
def build_cache(
    symbols: Iterable[str],
    cache_path: str,
    refresh: bool = False,
    max_workers: int = 12,
    timeout_per: float = 8.0,
) -> Tuple[Dict[str, float], Set[str]]:
    """
    Build (or load) a market-cap cache for the given symbols.
    - If refresh=False and cache exists, load it.
    - Otherwise fetch and write the cache.
    Returns (mcap_dict, symbol_set).
    """
    if (not refresh) and os.path.exists(cache_path):
        with open(cache_path, "r") as f:
            mcap = json.load(f)
        return mcap, set(mcap.keys())

    mcap = fetch_market_caps(symbols, max_workers=max_workers, timeout_per=timeout_per)
    with open(cache_path, "w") as f:
        json.dump(mcap, f, indent=2)
    return mcap, set(mcap.keys())
