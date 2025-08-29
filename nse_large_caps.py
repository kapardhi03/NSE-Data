#!/usr/bin/env python3
"""
Fetch NSE stocks, filter for large caps (> ₹50,000 Cr), and export a tidy CSV.

Outputs:
  - nse_large_caps.csv
  - Also prints the first few rows.

Requires: python>=3.9
pip install pandas requests tenacity

Notes:
- Data is pulled from official NSE endpoints (unofficial usage).
- NSE often blocks requests without proper headers/cookies. This script handles that.
- PEG requires a growth metric which NSE doesn't publish consistently; we leave it blank (NaN).
"""
import time
import math
import json
from typing import Dict, Any, List, Optional

import pandas as pd
import requests
from tenacity import retry, stop_after_attempt, wait_exponential, retry_if_exception_type

NSE_BASE = "https://www.nseindia.com"
HEADERS = {
    "Accept": "application/json, text/plain, */*",
    "Accept-Language": "en-US,en;q=0.9",
    "Cache-Control": "no-cache",
    "Pragma": "no-cache",
    "DNT": "1",
    "Connection": "keep-alive",
    "Referer": "https://www.nseindia.com/",
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
    "X-Requested-With": "XMLHttpRequest",
    "Sec-Fetch-Site": "same-origin",
    "Sec-Fetch-Mode": "cors",
    "Sec-Fetch-Dest": "empty",
}

class NSEClient:
    def __init__(self):
        self.s = requests.Session()
        self.s.headers.update(HEADERS)
        # Prime cookies by hitting the homepage
        self._prime()

    @retry(stop=stop_after_attempt(5), wait=wait_exponential(multiplier=0.7, min=1, max=8),
           retry=retry_if_exception_type(requests.RequestException))
    def _get(self, url: str, **kwargs) -> requests.Response:
        resp = self.s.get(url, timeout=20, **kwargs)
        if resp.status_code in (401, 403):
            # Re-prime cookies and try once more; then raise to let tenacity retry.
            self._prime()
            resp = self.s.get(url, timeout=20, **kwargs)
        if resp.status_code != 200:
            raise requests.RequestException(f"Bad status {resp.status_code} for {url}")
        return resp

    def _prime(self):
        try:
            self.s.get(NSE_BASE + "/", timeout=15)
            # hit a common api to receive cookies
            self.s.get(NSE_BASE + "/api/marketStatus", timeout=15, headers={"Referer": NSE_BASE + "/"})
            # pre-open endpoint also tends to set cookies
            self.s.get(NSE_BASE + "/api/market-data-pre-open?key=NIFTY%2050", timeout=15,
                       headers={"Referer": NSE_BASE + "/market-data/pre-open-market-cm-and-emerge-market"})
        except Exception:
            # try once more with a different UA
            self.s.headers["User-Agent"] = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
            self.s.get(NSE_BASE + "/", timeout=15)

    def get_index_constituents(self, index: str = "NIFTY 500"):
        """
        Returns a list of dicts with at least: symbol, identifier, open, dayHigh, dayLow, lastPrice, perChange, marketCap
        """
        url = NSE_BASE + "/api/equity-stockIndices"
        params = {"index": index}
        headers = {"Referer": NSE_BASE + f"/market-data/live-equity-market?symbol={index.replace(" ", "%20")}"}
        data = self._get(url, params=params, headers=headers).json()
        return data.get("data", [])

    def get_quote(self, symbol: str):
        """
        Detailed quote for a symbol. Returns nested dict with priceInfo, industryInfo, metadata, securityInfo.
        """
        url = NSE_BASE + "/api/quote-equity"
        params = {"symbol": symbol}
        headers = {"Referer": NSE_BASE + f"/market-data/live-equity-market?symbol={index.replace(" ", "%20")}"}
        data = self._get(url, params=params, headers=headers).json()
        return data

def pe_slab(pe: Optional[float]) -> str:
    if pe is None or not math.isfinite(pe):
        return "NA"
    bins = [(0,10),(10,20),(20,30),(30,40),(40,50)]
    for lo, hi in bins:
        if pe >= lo and pe < hi:
            return f"{lo}-{hi}"
    return "50+"

def safe_get(d: Dict[str, Any], *keys, default=None):
    cur = d
    for k in keys:
        if cur is None:
            return default
        cur = cur.get(k)
    return cur if cur is not None else default

def main():
    client = NSEClient()

    # Pull a wide set (NIFTY 500); you can change to "NIFTY 200" etc.
    base = client.get_index_constituents("NIFTY 500")
    # Some items may not have marketCap; guard with 0
    rows = []
    for item in base:
        symbol = item.get("symbol")
        if not symbol:
            continue
        mcap_cr = item.get("marketCap")  # market cap in Rs Cr (as provided by NSE for index page)
        # If not present, try to fetch from quote later
        rows.append({"symbol": symbol, "name": item.get("symbol"), "mcap_cr": mcap_cr})

    # Filter preliminarily (where available)
    prelim = [r for r in rows if (isinstance(r["mcap_cr"], (int, float)) and r["mcap_cr"] is not None and r["mcap_cr"] >= 50000) or (r["mcap_cr"] is None)]
    results = []
    for r in prelim:
        sym = r["symbol"]
        try:
            q = client.get_quote(sym)
            price = safe_get(q, "priceInfo", "lastPrice", default=None)
            # Some quotes have "pe" under "metadata" or "priceInfo" -> "pe"
            pe = safe_get(q, "priceInfo", "pe", default=None)
            if pe is None:
                pe = safe_get(q, "metadata", "pdSymbolPe", default=None)
            # Market cap: sometimes under "priceInfo" -> "marketCap"
            mcap = r["mcap_cr"]
            if mcap is None:
                mcap = safe_get(q, "priceInfo", "marketCap", default=None)
                # If comes in rupees, convert to Cr if it's too large
                if isinstance(mcap, (int, float)) and mcap > 1e7:
                    mcap = mcap / 1e7  # convert Rs to Cr (approx)
            sector = safe_get(q, "industryInfo", "industry", default=None)
            # PEG (needs growth rate; NSE doesn't provide consistent EPS growth) -> leave as NaN
            peg = None

            # Keep only large caps
            if isinstance(mcap, (int, float)) and mcap is not None and mcap >= 50000:
                results.append({
                    "Symbol": sym,
                    "Name": r["name"],
                    "Sector": sector,
                    "CMP": price,
                    "MarketCapCr": mcap,
                    "PE": pe,
                    "PE_Slab": pe_slab(pe if isinstance(pe, (int, float)) else None),
                    "PEG": peg,
                })
        except Exception as e:
            # Skip symbols that fail after retries
            continue
        # Be polite to NSE
        time.sleep(0.15)

    df = pd.DataFrame(results).sort_values("MarketCapCr", ascending=False).reset_index(drop=True)
    # Save
    out_path = "nse_large_caps.csv"
    df.to_csv(out_path, index=False)
    print(f"Saved {len(df)} rows to {out_path}")
    # Show a quick preview
    with pd.option_context("display.max_columns", None):
        print(df.head(20))

if __name__ == "__main__":
    main()
