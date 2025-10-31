import requests
import pandas as pd
import json
import numpy as np
import math
from bs4 import BeautifulSoup
import time

class ScreenerUtils:
    BASE = "https://www.screener.in"
    def __init__(self):
        self.headers = {
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/122.0",
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
            "Accept-Language": "en-US,en;q=0.9",
            "DNT": "1",
            "Connection": "keep-alive",
        }
        self.session = requests.Session()
        # warm the session once (keeps cookies)
        try:
            self.session.get(self.BASE, headers=self.headers, timeout=10)
            self.cookies = self.session.cookies.get_dict()
        except Exception:
            self.cookies = {}
        # cache: symbol -> dict of parsed artifacts
        self._cache = {}

    # ----------------------- public API -----------------------

    def get_stock_summary(self, symbol: str):
        """
        Returns summary object (compatible with your JSON export).
        Adds 'compounded_profit_growth' dictionary (decimals) alongside existing fields.
        """
        self._ensure_cached(symbol)
        latest_q = self.get_latest_quarter_eps(symbol)
        prev_eps = self.get_prev_eps(symbol)
        gr       = self.get_est_growth_rate(symbol)
        cpg      = self.get_compounded_profit_growth(symbol)

        return {
            "symbol": symbol,
            "eps": {
                "quarterly_latest": latest_q["eps"] if latest_q else None,
                "quarterly_quarter": latest_q["quarter"] if latest_q else None,
                "annual_prev": prev_eps["eps"] if prev_eps else None,
                "annual_year": prev_eps["year"] if prev_eps else None,
            },
            "growth": {
                "estimate": gr["estimate"] if gr else None,
                "components": gr["components"] if gr else None,
            },
            "compounded_profit_growth": cpg  # new: {"10y":0.21, "5y":0.21, "3y":0.23, "ttm":0.04}
        }

    def get_latest_quarter_eps(self, symbol: str):
        self._ensure_cached(symbol)
        data = self._cache[symbol]["quarters"]["map"]  # metric -> {q -> val}
        quarters = self._cache[symbol]["quarters"]["columns"]
        eps_keys = [k for k in data if k.lower().startswith("eps")]
        if not eps_keys: return None
        key = eps_keys[0]
        for col in reversed(quarters):
            v = data[key].get(col)
            if v not in (None, "", 0):
                return {"symbol": symbol, "quarter": col, "eps": v}
        return None

    def get_prev_eps(self, symbol: str):
        self._ensure_cached(symbol)
        years   = self._cache[symbol]["pl"]["columns"]   # includes TTM if present
        eps_row = self._cache[symbol]["pl"]["rows"].get("eps_row_vals")
        if not years or not eps_row: return None
        idx = years.index("TTM") - 1 if "TTM" in years else len(years) - 1
        if idx < 0 or idx >= len(eps_row): return None
        return {"symbol": symbol, "year": years[idx], "eps": eps_row[idx]}

    def get_pl_eps_series(self, symbol: str):
        self._ensure_cached(symbol)
        years   = self._cache[symbol]["pl"]["columns"]
        vals    = self._cache[symbol]["pl"]["rows"].get("eps_row_vals", [])
        if "TTM" in years:
            ttm_idx = years.index("TTM")
            years = years[:ttm_idx]; vals = vals[:ttm_idx]
        clean_y, clean_v = [], []
        for y, v in zip(years, vals):
            if isinstance(v, (int, float)) and v and v > 0:
                clean_y.append(y); clean_v.append(float(v))
        return {"years": clean_y, "values": clean_v} if clean_y else None

    def get_ttm_profit_growth(self, symbol: str):
        self._ensure_cached(symbol)
        # older parser stored it as 'profit_growth_ttm' — keep backward compatibility
        ranges = self._cache[symbol].get("ranges", {})
        # Either direct key or nested 'compounded_profit_growth' dict
        val = ranges.get("profit_growth_ttm")
        if val is None:
            cpg = ranges.get("compounded_profit_growth")
            if isinstance(cpg, dict):
                val = cpg.get("ttm")
        return val

    def get_est_growth_rate(self, symbol: str, blend=True):
        series = self.get_pl_eps_series(symbol)
        if not series: return None
        vals = series["values"]
        cagr3 = self._cagr(vals, 3) if len(vals) >= 4 else None
        cagr5 = self._cagr(vals, 5) if len(vals) >= 6 else None
        # cagr10 = self._cagr(vals, 10) if len(vals) >= 8 else None
        trend = self._trend(vals)
        ttm_pg = self._parse_pct(self.get_ttm_profit_growth(symbol))

        components = {"cagr_3y": cagr3, "cagr_5y": cagr5, "trend_lr": trend, "ttm_profit_growth": ttm_pg}
        if not blend:
            return {"symbol": symbol, "estimate": None, "components": components, "years": series["years"]}

        # Weighted blend as before but now prefers actual components and ttm_pct
        weights, values = [], []
        if cagr3 is not None: weights.append(0.5); values.append(cagr3)
        if cagr5 is not None: weights.append(0.3); values.append(cagr5)
        if ttm_pg is not None: weights.append(0.2); values.append(ttm_pg)
        est = (np.dot(np.array(weights)/sum(weights), np.array(values))).item() if values else trend
        if est is not None: est = max(-1.0, min(3.0, float(est)))
        return {"symbol": symbol, "estimate": est, "components": components, "years": series["years"]}

    def get_compounded_profit_growth(self, symbol: str):
        """
        Return a dictionary:
        {"10y": <decimal or None>, "5y": <decimal or None>,
        "3y": <decimal or None>, "ttm": <decimal or None>,
        "GrowthRate": <decimal or None>}

        GrowthRate is computed as the average of available 10y and 5y values.
        If neither 10y nor 5y is present, it falls back to 3y, then ttm.
        The function does NOT mutate the cached dict (returns a shallow copy).
        """
        self._ensure_cached(symbol)
        ranges = self._cache.get(symbol, {}).get("ranges", {})
        cpg = ranges.get("compounded_profit_growth")

        if not isinstance(cpg, dict):
            return None

        # Build a safe copy with floats or None
        out = {
            "10y": float(cpg["10y"]) if cpg.get("10y") is not None else None,
            "5y":  float(cpg["5y"])  if cpg.get("5y")  is not None else None,
            "3y":  float(cpg["3y"])  if cpg.get("3y")  is not None else None,
            "ttm": float(cpg["ttm"]) if cpg.get("ttm") is not None else None,
        }

        # Compute GrowthRate: prefer average of 10y & 5y, else 3y, else ttm
        vals = [v for k, v in out.items() if k in ("10y", "5y") and v is not None]
        if vals:
            gr = sum(vals) / len(vals)
        elif out["3y"] is not None:
            gr = out["3y"]
        elif out["ttm"] is not None:
            gr = out["ttm"]
        else:
            gr = None

        out["GrowthRate"] = round(gr, 6) if gr is not None else None
        return out


    # ----------------------- caching & parsing -----------------------

    def _ensure_cached(self, symbol: str):
        if symbol in self._cache: return
        html = self._fetch_consolidated(symbol)
        soup = BeautifulSoup(html, "html.parser")
        # build cache entry — ranges parser will include the compounded profit growth dict
        self._cache[symbol] = {
            "soup": soup,
            "quarters": self._parse_quarters(soup),
            "pl": self._parse_profit_loss(soup),
            "cash_flow": self._parse_cash_flow(soup),
            "ranges": self._parse_ranges_tables(soup),
        }

    def _fetch_consolidated(self, symbol: str):
        url = f"{self.BASE}/company/{symbol}/consolidated"
        r = self.session.get(url, headers=self.headers, cookies=self.cookies, timeout=20)
        r.raise_for_status()
        return r.text

    # ---------- individual parsers read from soup (no network) ----------

    def _parse_quarters(self, soup: BeautifulSoup):
        sec = soup.find("section", {"id": "quarters"})
        if not sec: return {"columns": [], "map": {}, "df": pd.DataFrame()}
        table = sec.find("table"); rows = table.find_all("tr") if table else []
        header_cells = rows[0].find_all(["th","td"]) if rows else []
        cols = [c.get_text(strip=True) for c in header_cells[1:] if c.get_text(strip=True)]
        data = {}
        for r in rows[1:]:
            cells = r.find_all(["th","td"])
            if not cells: continue
            metric = cells[0].get_text(strip=True)
            if not metric: continue
            values = {cols[i]: self._to_number(cells[i+1].get_text(strip=True)) for i in range(min(len(cols), len(cells)-1))}
            data[metric] = values
        df = pd.DataFrame.from_dict(data, orient="index", columns=cols) if data else pd.DataFrame()
        return {"columns": cols, "map": data, "df": df}

    def _parse_profit_loss(self, soup: BeautifulSoup):
        sec = soup.find("section", {"id": "profit-loss"})
        if not sec: return {"columns": [], "rows": {}}
        table = sec.find("table"); rows = table.find_all("tr") if table else []
        header = [c.get_text(strip=True) for c in (rows[0].find_all(["th","td"]) if rows else [])]
        cols = [c for c in header[1:] if c]
        eps_vals = None
        for r in rows[1:]:
            cells = r.find_all(["th","td"])
            if not cells: continue
            label = cells[0].get_text(strip=True).lower()
            if label.startswith("eps"):
                eps_vals = [self._to_number(c.get_text(strip=True)) for c in cells[1:]]
                break
        return {"columns": cols, "rows": {"eps_row_vals": eps_vals}}

    def _parse_cash_flow(self, soup: BeautifulSoup):
        sec = soup.find("section", {"id": "cash-flow"})
        if not sec: return {"columns": [], "map": {}}
        table = sec.find("table"); rows = table.find_all("tr") if table else []
        header = rows[0].find_all(["th","td"]) if rows else []
        years = [th.get_text(strip=True) for th in header[1:] if "Mar" in th.get_text(strip=True)]
        data = {}
        for r in rows[1:]:
            cells = r.find_all(["th","td"])
            if not cells: continue
            metric = cells[0].get_text(strip=True)
            vals = {}
            for i, cell in enumerate(cells[1:]):
                if i >= len(years): break
                t = cell.get_text(strip=True)
                vals[years[i]] = self._to_number(t)
            data[metric] = vals
        return {"columns": years, "map": data}

    def _parse_ranges_tables(self, soup: BeautifulSoup):
        """
        Parse tables with class 'ranges-table'. We specifically extract:
          - Compounded Profit Growth rows (10 Years, 5 Years, 3 Years, TTM)
        Returns a dict which may contain:
          - profit_growth_ttm (legacy string)
          - compounded_profit_growth: {"10y":0.21, "5y":0.21, "3y":0.23, "ttm":0.04}
        """
        out = {}
        for table in soup.find_all("table", {"class":"ranges-table"}):
            th = table.find("th")
            title = th.get_text(strip=True) if th else ""
            # normalize title for detection
            title_l = title.lower()
            if "compounded profit growth" in title_l or "compounded profit" in title_l:
                # iterate rows
                cpg = {"10y": None, "5y": None, "3y": None, "ttm": None}
                for row in table.find_all("tr")[1:]:
                    tds = row.find_all("td")
                    if len(tds) < 2:
                        continue
                    label = tds[0].get_text(strip=True)
                    val = tds[1].get_text(strip=True)
                    if not label:
                        continue
                    lab_l = label.lower()
                    # flexible matching
                    if "10" in lab_l and "year" in lab_l:
                        cpg["10y"] = self._parse_pct(val)
                    elif "5" in lab_l and "year" in lab_l:
                        cpg["5y"] = self._parse_pct(val)
                    elif ("3" in lab_l and "year" in lab_l) or lab_l.startswith("3"):
                        cpg["3y"] = self._parse_pct(val)
                    elif lab_l.strip().lower().startswith("ttm"):
                        cpg["ttm"] = self._parse_pct(val)
                # also keep legacy single TTM string for backwards compatibility
                if cpg.get("ttm") is not None:
                    out["profit_growth_ttm"] = "{:.2%}".format(cpg["ttm"])
                out["compounded_profit_growth"] = cpg
            else:
                # fallback: some ranges tables include TTM info as labelled rows
                for row in table.find_all("tr")[1:]:
                    tds = row.find_all("td")
                    if len(tds) == 2:
                        label = tds[0].get_text(strip=True).replace(":","")
                        val = tds[1].get_text(strip=True)
                        if label and "ttm" in label.lower():
                            out["profit_growth_ttm"] = val
        return out

    # ----------------------- helpers -----------------------

    @staticmethod
    def _to_number(x: str):
        if x is None: return None
        t = x.strip()
        if t in {"","-"}: return 0
        t = t.replace(",", "")
        if t.endswith("%"):
            try: return float(t[:-1].strip())
            except: return x
        try: return float(t)
        except: return x

    @staticmethod
    def _parse_pct(s):
        if s is None: return None
        t = str(s).strip().replace(",", "")
        if t == "": return None
        if t.endswith("%"): t = t[:-1].strip()
        try:
            # return decimal, e.g. "21" -> 0.21
            return float(t)/100.0
        except:
            return None

    @staticmethod
    def _cagr(values, n_years=None):
        if not values or len(values) < 2: return None
        n = (len(values)-1) if n_years is None else n_years
        if n <= 0: return None
        first, last = values[-(n+1)], values[-1]
        if first <= 0 or last <= 0: return None
        try: return (last/first)**(1.0/n) - 1.0
        except: return None

    @staticmethod
    def _trend(values):
        if not values or len(values) < 3: return None
        y = np.array(values, dtype=float)
        if np.any(y <= 0): return None
        t = np.arange(len(y), dtype=float)
        b, a = np.polyfit(t, np.log(y), 1)
        try: return math.exp(b) - 1.0
        except: return None


    import time
    def _export_stocks_to_json(self, symbols, filename, batch_size=15, pause_sec=5):
        """
        Export stock summaries to JSON in batches, pausing between batches.
        Uses the current instance (self) so session/cookies/cache are reused.
        """
        all_data = []
        total = len(symbols)

        for start in range(0, total, batch_size):
            end = min(start + batch_size, total)
            batch = symbols[start:end]
            batch_no = start // batch_size + 1
            print(f"\nBatch {batch_no}: {start+1}-{end} of {total}")

            for sym in batch:
                try:
                    print(f"  Processing {sym} ...", end="")
                    summary = self.get_stock_summary(sym)   # use self (reuse session / cache)
                    all_data.append(summary)
                    print(" done.")
                except Exception as e:
                    print(f" failed: {e}")

            # checkpoint after each batch
            with open(filename, "w", encoding="utf-8") as f:
                json.dump(all_data, f, indent=4, ensure_ascii=False)

            # pause unless that was the last batch
            if end < total:
                print(f"Pausing {pause_sec}s before next batch...")
                time.sleep(pause_sec)

        print(f"\nSaved {len(all_data)} stocks → {filename}")
        return all_data


    # --- updated public functions using the helper ---
    def export_lstocks_to_json(self, symbols, filename="large_caps_summary.json", batch_size=10, pause_sec=30):
        return self._export_stocks_to_json(symbols, filename, batch_size=batch_size, pause_sec=pause_sec)

    def export_cstocks_to_json(self, symbols, filename="small_caps_summary.json", batch_size=10, pause_sec=30):
        return self._export_stocks_to_json(symbols, filename, batch_size=batch_size, pause_sec=pause_sec)



    def load_symbol_sets(self):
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

src = ScreenerUtils()
print(src.get_latest_quarter_eps("INFY"))
# l, c = src.load_symbol_sets()
# src.export_lstocks_to_json(l, batch_size=10, pause_sec=15)
# src.export_cstocks_to_json(c, batch_size=10, pause_sec=15)