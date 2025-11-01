"""
    * NSE UTILITY (refactored) *

    Description: Python utility to get publicly available data from the NSE India site.
    Notes:
      - This refactor centralizes session/cookie priming, adds retries/timeouts,
        safer JSON parsing, and removes duplicate code.
      - Still depends on public NSE endpoints; behavior may change if NSE changes APIs.
"""

import requests
import pandas as pd
from datetime import datetime, timedelta
from io import BytesIO
import zipfile
import json
import logging
from typing import Optional, List, Dict, Any
from urllib.parse import quote
from requests.adapters import HTTPAdapter, Retry
from functools import lru_cache

logger = logging.getLogger(__name__)
logging.basicConfig(level=logging.INFO)


class NseUtils:
    
    equity_market_list = ['NIFTY 50', 'NIFTY NEXT 50', 'NIFTY MIDCAP 50', 'NIFTY MIDCAP 100',
                          'NIFTY MIDCAP 150', 'NIFTY SMALLCAP 50', 'NIFTY SMALLCAP 100', 'NIFTY SMALLCAP 250',
                          'NIFTY MIDSMALLCAP 400', 'NIFTY 100', 'NIFTY 200', 'NIFTY AUTO',
                          'NIFTY BANK', 'NIFTY ENERGY', 'NIFTY FINANCIAL SERVICES', 'NIFTY FINANCIAL SERVICES 25/50',
                          'NIFTY FMCG', 'NIFTY IT', 'NIFTY MEDIA', 'NIFTY METAL', 'NIFTY PHARMA', 'NIFTY PSU BANK',
                          'NIFTY REALTY', 'NIFTY PRIVATE BANK', 'Securities in F&O', 'Permitted to Trade',
                          'NIFTY DIVIDEND OPPORTUNITIES 50', 'NIFTY50 VALUE 20', 'NIFTY100 QUALITY 30',
                          'NIFTY50 EQUAL WEIGHT', 'NIFTY100 EQUAL WEIGHT', 'NIFTY100 LOW VOLATILITY 30',
                          'NIFTY ALPHA 50', 'NIFTY200 QUALITY 30', 'NIFTY ALPHA LOW-VOLATILITY 30',
                          'NIFTY200 MOMENTUM 30', 'NIFTY COMMODITIES', 'NIFTY INDIA CONSUMPTION', 'NIFTY CPSE',
                          'NIFTY INFRASTRUCTURE', 'NIFTY MNC', 'NIFTY GROWTH SECTORS 15', 'NIFTY PSE',
                          'NIFTY SERVICES SECTOR', 'NIFTY100 LIQUID 15', 'NIFTY MIDCAP LIQUID 15']

    pre_market_list = ['NIFTY 50', 'Nifty Bank', 'Emerge', 'Securities in F&O', 'Others', 'All']

    # Category thresholds in crores
    LARGE_CAP_CR = 50_000
    MID_CAP_MIN_CR = 15_000

    def __init__(self, timeout: int = 10, retries: int = 3, backoff: float = 0.5):
        self.headers = {
            'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/122.0',
            'Upgrade-Insecure-Requests': "1",
            "DNT": "1",
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
            'Accept-Language': 'en-US,en;q=0.9',
            'Accept-Encoding': 'gzip, deflate',
            'Connection': 'keep-alive'
        }
        self.base_url = "https://www.nseindia.com"
        self.timeout = timeout
        self.session = requests.Session()
        retries_cfg = Retry(
            total=retries,
            backoff_factor=backoff,
            status_forcelist=(429, 500, 502, 503, 504),
            allowed_methods=frozenset(['GET', 'POST'])
        )
        self.session.mount("https://", HTTPAdapter(max_retries=retries_cfg))
        self.session.mount("http://", HTTPAdapter(max_retries=retries_cfg))

        try:
            self._prime_session()       
        except Exception:
            logger.debug("Initial session priming failed; priming will be attempted per-request.")

        try:
            self.large_caps = self.get_large_caps()
        except Exception:
            self.large_caps = set()

    # -------------------- helpers --------------------
    def safe_float(self, value, default=None):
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
    
    def _prime_session(self, ref_path: str = "/"):
        """Hit an NSE page to obtain required cookies (do once)."""
        url = self.base_url + ref_path
        resp = self.session.get(url, headers=self.headers, timeout=self.timeout)
        resp.raise_for_status()
        return resp.cookies.get_dict()

    def _get_ref_cookies(self, ref_path: str):
        """
        Request an HTML page to get cookies and return its cookies dict.
        Use this before calling JSON endpoints that require UI cookies.
        """
        try:
            ref = self.session.get(self.base_url + ref_path, headers=self.headers, timeout=self.timeout)
            ref.raise_for_status()
            return ref.cookies.get_dict()
        except requests.RequestException as e:
            logger.warning("Failed to prime reference URL %s: %s", ref_path, e)
            try:
                return self._prime_session("/")
            except Exception:
                return {}

    def _get_json(self, url: str, ref_path: str = "/", params: Optional[Dict] = None) -> Any:
        """
        Centralized JSON loader that primes cookies and returns response.json() or raises.
        """
        cookies = self._get_ref_cookies(ref_path)
        try:
            r = self.session.get(url, headers=self.headers, cookies=cookies, timeout=self.timeout, params=params)
            r.raise_for_status()
            return r.json()
        except requests.HTTPError as e:
            logger.error("HTTP error for %s: %s", url, e)
            raise
        except ValueError as e:
            logger.error("Invalid JSON from %s: %s", url, e)
            raise
        except Exception as e:
            logger.error("Request error for %s: %s", url, e)
            raise

    @staticmethod
    def _encode_symbol(symbol: str) -> str:
        """URL-encode a symbol for use in query strings."""
        return quote(symbol, safe='')

    @lru_cache(maxsize=1)
    def get_large_caps(self) -> set:
        """Load large cap symbols once from disk (cached)."""
        try:
            with open("market_caps_large.json") as f:
                d = json.load(f)
            return set(d.keys() if isinstance(d, dict) else list(d))
        except Exception as e:
            logger.warning("Could not load large caps: %s", e)
            return set()

    def _get_table_df_from_url(self, url: str, ref_path: str = "/", json_key: Optional[str] = None) -> Optional[pd.DataFrame]:
        """Call a JSON API and convert inner list/dict to DataFrame safely."""
        try:
            data = self._get_json(url, ref_path=ref_path)
            if json_key and isinstance(data, dict):
                data = data.get(json_key, [])
            if not data:
                return None
            return pd.DataFrame(data)
        except Exception:
            return None
    # -------------------- public methods --------------------
    def pre_market_info(self, category: str = 'All') -> pd.DataFrame:
        mapping = {"NIFTY 50": "NIFTY", "Nifty Bank": "BANKNIFTY", "Emerge": "SME",
                   "Securities in F&O": "FO", "Others": "OTHERS", "All": "ALL"}
        key = mapping.get(category, "ALL")
        ref_path = "/market-data/pre-open-market-cm-and-emerge-market"
        url = f"{self.base_url}/api/market-data-pre-open?key={key}"
        data = self._get_json(url, ref_path=ref_path)
        rows = [i.get("metadata", {}) for i in data.get("data", [])] if isinstance(data, dict) else []
        if not rows:
            return pd.DataFrame()
        df = pd.DataFrame(rows).set_index("symbol", drop=True)
        return df

    def get_index_details(self, category: str, list_only: bool = False):
        encoded = quote(category.upper().replace('&', '%26').replace(' ', '%20'), safe='')
        ref_path = "/market-data/live-equity-market"
        url = f"{self.base_url}/api/equity-stockIndices?index={encoded}"
        data = self._get_json(url, ref_path=ref_path)
        df = pd.DataFrame(data.get('data', []))
        if not df.empty:
            df = df.drop(columns=['meta'], errors='ignore')
        if 'symbol' in df.columns:
            df = df.set_index("symbol", drop=True)
        if list_only:
            return sorted(df.index.tolist()) if not df.empty else []
        return df

    def clearing_holidays(self, list_only: bool = False):
        ref_path = "/"
        url = f"{self.base_url}/api/holiday-master?type=clearing"
        data = self._get_json(url, ref_path=ref_path)
        df = pd.DataFrame(list(data.values())[0])
        if list_only:
            return df['tradingDate'].tolist()
        return df

    def trading_holidays(self, list_only: bool = False):
        ref_path = "/"
        url = f"{self.base_url}/api/holiday-master?type=trading"
        data = self._get_json(url, ref_path=ref_path)
        df = pd.DataFrame(list(data.values())[0])
        if list_only:
            return df['tradingDate'].tolist()
        return df

    def is_nse_trading_holiday(self, date_str: Optional[str] = None) -> Optional[bool]:
        date_format = "%d-%b-%Y"
        if date_str:
            try:
                date_obj = datetime.strptime(date_str, date_format)
            except ValueError:
                logger.error("Invalid date format for is_nse_trading_holiday: %s", date_str)
                return None
        else:
            date_obj = datetime.today()
        holidays = self.trading_holidays(list_only=True)
        return date_obj.strftime(date_format) in holidays

    def is_nse_clearing_holiday(self, date_str: Optional[str] = None) -> Optional[bool]:
        date_format = "%d-%b-%Y"
        if date_str:
            try:
                date_obj = datetime.strptime(date_str, date_format)
            except ValueError:
                logger.error("Invalid date format for is_nse_clearing_holiday: %s", date_str)
                return None
        else:
            date_obj = datetime.today()
        holidays = self.clearing_holidays(list_only=True)
        return date_obj.strftime(date_format) in holidays

    def equity_info(self, symbol: str) -> Dict:
        """Return merged quote + trade_info JSON for a symbol."""
        enc = self._encode_symbol(symbol)
        ref_path = f"/get-quotes/equity?symbol={enc}"
        url = f"{self.base_url}/api/quote-equity?symbol={enc}"
        data = self._get_json(url, ref_path=ref_path)
        trade_url = url + "&section=trade_info"
        trade = self._get_json(trade_url, ref_path=ref_path)
        data['tradeData'] = trade
        market_cap = data['tradeData']['marketDeptOrderBook']['tradeInfo']['totalMarketCap']
        market_cap = f"{market_cap:,.2f}" if market_cap is not None else None
        pe = data.get('metadata', {}).get('pdSectorPe')
        sector = data.get('industryInfo', {}).get('sector')
        data.update({
            "MarketCap": market_cap,
            "PE": pe,
            "Sector": sector
        })
        return data

    def price_info(self, symbol: str) -> Optional[Dict]:
        enc = self._encode_symbol(symbol)
        ref_path = f"/get-quotes/equity?symbol={enc}"
        url = f"{self.base_url}/api/quote-equity?symbol={enc}"
        try:
            data = self._get_json(url, ref_path=ref_path)
        except Exception:
            return None
        if not data or 'error' in data:
            return None
        pi = data.get('priceInfo', {})
        week = pi.get('weekHighLow', {})
        _52wh = week.get('max')
        _52wl = week.get('min')

        return {
            "Symbol": symbol,
            "LastTradedPrice": pi.get('lastPrice'),
            "PreviousClose": pi.get('previousClose'),
            "Change": pi.get('change'),
            "PercentChange": pi.get('pChange'),
            "Open": pi.get('open'),
            "Close": pi.get('close'),
            "High": pi.get('intraDayHighLow', {}).get('max'),
            "Low": pi.get('intraDayHighLow', {}).get('min'),
            "VWAP": pi.get('vwap'),
            "UpperCircuit": pi.get('upperCP'),
            "LowerCircuit": pi.get('lowerCP'),
            "52WeekHigh": _52wh,
            "52WeekLow": _52wl,
            "data": data,
        }

    def get_market_cap(self, symbol: str) -> Optional[float]:
        """Return market cap (raw number) or None."""
        try:
            data = self.equity_info(symbol)
            return data['tradeData']['marketDeptOrderBook']['tradeInfo']['totalMarketCap']
        except Exception as e:
            logger.warning("Failed to get market cap for %s: %s", symbol, e)
            return None

    def get_market_cap_formatted(self, symbol: str) -> Optional[str]:
        mc = self.get_market_cap(symbol)
        if mc is None:
            return None
        try:
            return f"Market Cap: {mc:,.2f}"
        except Exception:
            return str(mc)

    def get_category(self, symbol: str) -> Optional[str]:
        mc = self.get_market_cap(symbol)
        if mc is None:
            return None
        market_cap_cr = mc / 1e7  # 1 crore = 1e7
        if market_cap_cr >= self.LARGE_CAP_CR:
            return "Large Cap"
        elif market_cap_cr >= self.MID_CAP_MIN_CR:
            return "Mid Cap"
        else:
            return "Small Cap"

    def get_corporate_filings(self):
        """Return corporate-filings JSON if available."""
        api_url = f"{self.base_url}/companies-listing/corporate-filings-actions"
        try:
            return self._get_json(api_url, ref_path="/companies-listing/corporate-filings-actions")
        except Exception as e:
            logger.warning("Error fetching corporate filings: %s", e)
            return None

    def get_Promotors_Pledge(self, symbol: str):
        """Fetch promoter encumbrance (pledge) details."""
        try:
            enc = self._encode_symbol(symbol)
            ref_path = f"/get-quotes/equity?symbol={enc}"
            url = f"{self.base_url}/api/corp-info?symbol={enc}&corpType=promoterenc&market=equities"
            data = self._get_json(url, ref_path=ref_path)
            if isinstance(data, list) and data:
                return data[0].get('per2')
        except Exception:
            return None

    def get_Promotors_and_Public(self, symbol: str):
        """Fetch promoters vs public shareholding (latest available date)."""
        try:
            enc = self._encode_symbol(symbol)
            ref_path = f"/get-quotes/equity?symbol={enc}"
            url = f"{self.base_url}/api/corp-info?symbol={enc}&corpType=shp&market=equities"
            data = self._get_json(url, ref_path=ref_path)
            if not data:
                return None
            latest_date = max(data.keys(), key=lambda d: datetime.strptime(d, "%d-%b-%Y"))
            latest_records = data[latest_date]
            flat = {list(item.keys())[0]: list(item.values())[0] for item in latest_records}
            result = {
                "Promotor": flat.get("Promoter & Promoter Group", "").strip(),
                "Public": flat.get("Public", "").strip()
            }
            return result
        except Exception:
            return None

    def futures_data(self, symbol: str, indices: bool = False) -> pd.DataFrame:
        enc = self._encode_symbol(symbol)
        ref_path = f"/get-quotes/derivatives?symbol={enc}"
        url = f"{self.base_url}/api/quote-derivative?symbol={enc}"
        data = self._get_json(url, ref_path=ref_path)
        stocks = data.get("stocks", []) if isinstance(data, dict) else []
        lst = [i.get("metadata", {}) for i in stocks if i.get("metadata", {}).get("instrumentType") == ("Index Futures" if indices else "Stock Futures")]
        if not lst:
            return pd.DataFrame()
        return pd.DataFrame(lst).set_index("identifier", drop=True)

    def get_option_chain(self, symbol: str, indices: bool = False) -> pd.DataFrame:
        enc = self._encode_symbol(symbol)
        ref_path = "/get-quotes/derivatives"
        url = f"{self.base_url}/api/option-chain-indices?symbol={enc}" if indices else f"{self.base_url}/api/option-chain-equities?symbol={enc}"
        data = self._get_json(url, ref_path=ref_path).get("records", {})
        rows = []
        for item in data.get("data", []):
            for k in ("CE", "PE"):
                v = item.get(k)
                if v:
                    v2 = v.copy()
                    v2['instrumentType'] = k
                    v2['timestamp'] = data.get("timestamp")
                    rows.append(v2)
        if not rows:
            return pd.DataFrame()
        df = pd.DataFrame(rows).set_index("identifier", drop=True)
        return df

    def get_agms(self, from_date_str: str, to_date_str: str):
        """Fetch AGM corporate actions for given date range (dd-mm-YYYY)."""
        try:
            ref_path = "/companies-listing/corporate-filings-actions"
            url = f"{self.base_url}/api/corporates-corporateActions?index=equities&from_date={from_date_str}&to_date={to_date_str}&subject=AGM"
            data = self._get_json(url, ref_path=ref_path)
            return pd.DataFrame(data) if data else pd.DataFrame()
        except Exception as e:
            logger.warning("Error fetching AGM corporate actions: %s", e)
            return None

    def get_dividends(self, from_date_str: str, to_date_str: str):
        """Fetch Dividend corporate actions for given date range (dd-mm-YYYY)."""
        try:
            ref_path = "/companies-listing/corporate-filings-actions"
            url = f"{self.base_url}/api/corporates-corporateActions?index=equities&from_date={from_date_str}&to_date={to_date_str}&subject=Dividend"
            data = self._get_json(url, ref_path=ref_path)
            return data
        except Exception as e:
            logger.warning("Error fetching Dividend corporate actions: %s", e)
            return None

    def get_oi_spurts(self):
        ref_path = '/market-data/oi-spurts'
        url = f"{self.base_url}/api/live-analysis-oi-spurts-contracts"
        try:
            data = self._get_json(url, ref_path=ref_path)
            # safe checks & defaults
            data_list = data.get("data", []) if isinstance(data, dict) else []
            rip_block = data_list[2].get("Rise-in-OI-Rise", []) if len(data_list) > 2 else []
            sip_block = data_list[3].get("Rise-in-OI-Slide", []) if len(data_list) > 3 else []
            filtered_data_RIP = [entry.get("symbol") for entry in rip_block if entry.get("symbol") in self.large_caps]
            filtered_data_SIP = [entry.get("symbol") for entry in sip_block if entry.get("symbol") in self.large_caps]
            return {"RIOIRIP": filtered_data_RIP, "RIOISIP": filtered_data_SIP}
        except Exception as e:
            logger.warning("Error fetching OI Spurts: %s", e)
            return None

    def fno_bhav_copy(self, trade_date: str = "") -> pd.DataFrame:
        trade_dt = datetime.strptime(trade_date, "%d-%m-%Y")
        base = 'https://nsearchives.nseindia.com/content/fo/BhavCopy_NSE_FO_0_0_0_'
        payload = f"{trade_dt.strftime('%Y%m%d')}_F_0000.csv.zip"
        r = self.session.get(base + payload, headers=self.headers, timeout=self.timeout)
        if r.status_code == 200:
            z = zipfile.ZipFile(BytesIO(r.content))
            frames = [pd.read_csv(z.open(fn)) for fn in z.namelist() if fn]
            return pd.concat(frames, ignore_index=True) if frames else pd.DataFrame()
        else:
            # fallback endpoint
            url2 = ("https://www.nseindia.com/api/reports?archives="
                    "%5B%7B%22name%22%3A%22F%26O%20-%20Bhavcopy(csv)%22%2C%22type%22%3A%22archives%22%2C%22category%22"
                    "%3A%22derivatives%22%2C%22section%22%3A%22equity%22%7D%5D&date="
                    f"{trade_dt.strftime('%d-%b-%Y')}&type=equity&mode=single")
            r2 = self.session.get(url2 + payload, headers=self.headers, timeout=self.timeout)
            if r2.status_code == 200:
                z = zipfile.ZipFile(BytesIO(r2.content))
                frames = [pd.read_csv(z.open(fn)) for fn in z.namelist() if fn]
                return pd.concat(frames, ignore_index=True) if frames else pd.DataFrame()
            else:
                raise FileNotFoundError('Data not found, change the date...')

    def bhav_copy_with_delivery(self, trade_date: str) -> pd.DataFrame:
        trade_dt = datetime.strptime(trade_date, "%d-%m-%Y")
        use_date = trade_dt.strftime("%d%m%Y")
        url = f'https://nsearchives.nseindia.com/products/content/sec_bhavdata_full_{use_date}.csv'
        r = self.session.get(url, headers=self.headers, timeout=self.timeout)
        if r.status_code == 200:
            df = pd.read_csv(BytesIO(r.content))
            df.columns = [name.replace(' ', '') for name in df.columns]
            if 'SERIES' in df.columns:
                df['SERIES'] = df['SERIES'].str.replace(' ', '')
            if 'DATE1' in df.columns:
                df['DATE1'] = df['DATE1'].str.replace(' ', '')
            return df
        else:
            raise FileNotFoundError('Data not found, change the trade_date...')

    def equity_bhav_copy(self, trade_date: str) -> pd.DataFrame:
        trade_dt = datetime.strptime(trade_date, "%d-%m-%Y")
        url = 'https://nsearchives.nseindia.com/content/cm/BhavCopy_NSE_CM_0_0_0_'
        payload = f"{trade_dt.strftime('%Y%m%d')}_F_0000.csv.zip"
        r = self.session.get(url + payload, headers=self.headers, timeout=self.timeout)
        if r.status_code == 200:
            z = zipfile.ZipFile(BytesIO(r.content))
            frames = [pd.read_csv(z.open(fn)) for fn in z.namelist() if fn]
            return pd.concat(frames, ignore_index=True) if frames else pd.DataFrame()
        else:
            raise FileNotFoundError('Data not found, change the trade_date...')

    def bhav_copy_indices(self, trade_date: str) -> pd.DataFrame:
        trade_dt = datetime.strptime(trade_date, "%d-%m-%Y")
        url = f"https://nsearchives.nseindia.com/content/indices/ind_close_all_{trade_dt.strftime('%d%m%Y').upper()}.csv"
        r = self.session.get(url, headers=self.headers, timeout=self.timeout)
        if r.status_code != 200:
            raise FileNotFoundError(f"No data available for : {trade_dt}")
        try:
            return pd.read_csv(BytesIO(r.content))
        except Exception as e:
            raise FileNotFoundError(f'Bhav copy indices not found for : {trade_dt} :: NSE error : {e}')

    def fii_dii_activity(self) -> Optional[pd.DataFrame]:
        url = f"{self.base_url}/api/fiidiiTradeReact"
        try:
            data_json = self._get_json(url, ref_path="/")
            return pd.DataFrame(data_json)
        except Exception as e:
            logger.warning("Error fetching FII/DII activity: %s", e)
            return None

    def get_live_option_chain(self, symbol: str, expiry_date: str = None, oi_mode: str = "full", indices=False) -> pd.DataFrame:
        enc = self._encode_symbol(symbol)
        ref_path = '/option-chain'
        url = f"{self.base_url}/api/option-chain-indices?symbol={enc}" if indices else f"{self.base_url}/api/option-chain-equities?symbol={enc}"
        payload = self._get_json(url, ref_path=ref_path)
        records = payload.get('records', {}) if isinstance(payload, dict) else {}
        if expiry_date:
            exp_date = pd.to_datetime(expiry_date, format='%d-%m-%Y')
            expiry_date = exp_date.strftime('%d-%b-%Y')
        col_names_full = ['Fetch_Time', 'Symbol', 'Expiry_Date', 'CALLS_OI', 'CALLS_Chng_in_OI', 'CALLS_Volume',
                          'CALLS_IV', 'CALLS_LTP', 'CALLS_Net_Chng', 'CALLS_Bid_Qty', 'CALLS_Bid_Price', 'CALLS_Ask_Price',
                          'CALLS_Ask_Qty', 'Strike_Price', 'PUTS_Bid_Qty', 'PUTS_Bid_Price', 'PUTS_Ask_Price', 'PUTS_Ask_Qty',
                          'PUTS_Net_Chng', 'PUTS_LTP', 'PUTS_IV', 'PUTS_Volume', 'PUTS_Chng_in_OI', 'PUTS_OI']
        col_names_compact = ['Fetch_Time', 'Symbol', 'Expiry_Date', 'CALLS_OI', 'CALLS_Chng_in_OI', 'CALLS_Volume',
                             'CALLS_IV', 'CALLS_LTP', 'CALLS_Net_Chng', 'Strike_Price', 'PUTS_OI', 'PUTS_Chng_in_OI',
                             'PUTS_Volume', 'PUTS_IV', 'PUTS_LTP', 'PUTS_Net_Chng']
        col_names = col_names_compact if oi_mode == 'compact' else col_names_full
        oi_data = []
        for rec in records.get('data', []):
            if not expiry_date or rec.get('expiryDate') == expiry_date:
                row = {'Fetch_Time': records.get('timestamp'), 'Symbol': symbol, 'Expiry_Date': rec.get('expiryDate')}
                strike = rec.get('strikePrice')
                row['Strike_Price'] = strike
                ce = rec.get('CE', {})
                pe = rec.get('PE', {})
                # calls
                row['CALLS_OI'] = ce.get('openInterest', 0)
                row['CALLS_Chng_in_OI'] = ce.get('changeinOpenInterest', 0)
                row['CALLS_Volume'] = ce.get('totalTradedVolume', 0)
                row['CALLS_IV'] = ce.get('impliedVolatility', 0)
                row['CALLS_LTP'] = ce.get('lastPrice', 0)
                row['CALLS_Net_Chng'] = ce.get('change', 0)
                if oi_mode == 'full':
                    row['CALLS_Bid_Qty'] = ce.get('bidQty', 0)
                    row['CALLS_Bid_Price'] = ce.get('bidprice', 0)
                    row['CALLS_Ask_Price'] = ce.get('askPrice', 0)
                    row['CALLS_Ask_Qty'] = ce.get('askQty', 0)
                # puts
                row['PUTS_OI'] = pe.get('openInterest', 0)
                row['PUTS_Chng_in_OI'] = pe.get('changeinOpenInterest', 0)
                row['PUTS_Volume'] = pe.get('totalTradedVolume', 0)
                row['PUTS_IV'] = pe.get('impliedVolatility', 0)
                row['PUTS_LTP'] = pe.get('lastPrice', 0)
                row['PUTS_Net_Chng'] = pe.get('change', 0)
                if oi_mode == 'full':
                    row['PUTS_Bid_Qty'] = pe.get('bidQty', 0)
                    row['PUTS_Bid_Price'] = pe.get('bidprice', 0)
                    row['PUTS_Ask_Price'] = pe.get('askPrice', 0)
                    row['PUTS_Ask_Qty'] = pe.get('askQty', 0)
                # ensure full dict for DataFrame columns
                full_row = {k: row.get(k, 0) for k in col_names}
                oi_data.append(full_row)
        if not oi_data:
            return pd.DataFrame(columns=col_names)
        df = pd.DataFrame(oi_data)[col_names]
        return df

    def get_market_depth(self, symbol: str):
        """Return market depth (ask/bid) dict from equity_info."""
        try:
            data = self.equity_info(symbol)
            return {
                'ask': data['tradeData']['marketDeptOrderBook']['ask'],
                'bid': data['tradeData']['marketDeptOrderBook']['bid']
            }
        except Exception as e:
            logger.warning("Failed to get market depth for %s: %s", symbol, e)
            return None

    def get_index_historic_data(self, index: str, from_date: str = None, to_date: str = None):
        """
        get historical index data for the specific time period.
        from_date/to_date -> 'dd-mm-YYYY'
        """
        index_data_columns = ['TIMESTAMP', 'INDEX_NAME', 'OPEN_INDEX_VAL', 'HIGH_INDEX_VAL', 'CLOSE_INDEX_VAL',
                              'LOW_INDEX_VAL', 'TRADED_QTY', 'TURN_OVER']
        if not from_date or not to_date:
            raise ValueError(' Please provide the valid parameters')
        try:
            from_dt = datetime.strptime(from_date, "%d-%m-%Y")
            to_dt = datetime.strptime(to_date, "%d-%m-%Y")
            time_delta = (to_dt - from_dt).days
            if time_delta < 1:
                raise ValueError('to_date should be greater than from_date')
        except Exception as e:
            logger.error("Invalid date parameters: %s", e)
            raise ValueError(f'either or both from_date = {from_date} || to_date = {to_date} are not valid value')

        nse_df = pd.DataFrame(columns=index_data_columns)
        load_from = datetime.strptime(from_date, "%d-%m-%Y")
        load_days = (datetime.strptime(to_date, "%d-%m-%Y") - load_from).days

        while load_days > 0:
            if load_days > 365:
                end_dt = (load_from + timedelta(364))
                start_date = load_from.strftime("%d-%m-%Y")
                end_date = end_dt.strftime("%d-%m-%Y")
            else:
                start_date = load_from.strftime("%d-%m-%Y")
                end_date = datetime.strptime(to_date, "%d-%m-%Y").strftime("%d-%m-%Y")
            data_df = self.get_index_data(index=index, from_date=start_date, to_date=end_date)
            load_from = load_from + timedelta(days=365)
            load_days = (datetime.strptime(to_date, "%d-%m-%Y") - load_from).days
            if nse_df.empty:
                nse_df = data_df
            else:
                nse_df = pd.concat([nse_df, data_df], ignore_index=True)
        return nse_df

    def get_index_data(self, index: str, from_date: str, to_date: str):
        index_data_columns = ['TIMESTAMP', 'INDEX_NAME', 'OPEN_INDEX_VAL', 'HIGH_INDEX_VAL', 'CLOSE_INDEX_VAL',
                              'LOW_INDEX_VAL', 'TRADED_QTY', 'TURN_OVER']
        index_enc = quote(index.replace(' ', '%20').upper(), safe='')
        ref_path = '/reports-indices-historical-index-data'
        url = f"{self.base_url}/api/historical/indicesHistory?indexType={index_enc}&from={from_date}&to={to_date}"
        try:
            data_json = self._get_json(url, ref_path=ref_path)
            data_close_df = pd.DataFrame(data_json['data']['indexCloseOnlineRecords']).drop(columns=['_id', "EOD_TIMESTAMP"], errors='ignore')
            data_turnover_df = pd.DataFrame(data_json['data']['indexTurnoverRecords']).drop(columns=['_id', 'HIT_INDEX_NAME_UPPER'], errors='ignore')
            data_df = pd.merge(data_close_df, data_turnover_df, on='TIMESTAMP', how='inner')
        except Exception as e:
            logger.error("Resource not available for index data: %s", e)
            raise RuntimeError("Resource not available")
        data_df.drop(columns='TIMESTAMP', inplace=True, errors='ignore')
        unwanted_str_list = ['FH_', 'EOD_', 'HIT_']
        new_col = data_df.columns
        for unwanted in unwanted_str_list:
            new_col = [name.replace(f'{unwanted}', '') for name in new_col]
        data_df.columns = new_col
        return data_df[index_data_columns]

    def get_equity_full_list(self, list_only: bool = False):
        url = "https://archives.nseindia.com/content/equities/EQUITY_L.csv"
        try:
            nse_resp = self.session.get(url, headers=self.headers, cookies=self.session.cookies.get_dict(), timeout=self.timeout)
            nse_resp.raise_for_status()
            data_df = pd.read_csv(BytesIO(nse_resp.content))
        except Exception as e:
            raise FileNotFoundError(f"No equity list available: {e}")
        # Columns may vary; be defensive
        cols = [c for c in ['SYMBOL', 'NAME OF COMPANY', ' SERIES', ' DATE OF LISTING', ' FACE VALUE'] if c in data_df.columns]
        data_df = data_df[cols] if cols else data_df
        if list_only:
            return data_df['SYMBOL'].tolist() if 'SYMBOL' in data_df.columns else []
        return data_df

    def get_fno_full_list(self, list_only: bool = False):
        ref_path = '/products-services/equity-derivatives-list-underlyings-information'
        url = f"{self.base_url}/api/underlying-information"
        try:
            response = self._get_json(url, ref_path=ref_path)
            print(response)
            data_df = pd.DataFrame(response.get('data', {}).get('UnderlyingList', []))
            if list_only:
                return data_df['symbol'].tolist() if 'symbol' in data_df.columns else []
            return data_df
        except Exception as e:
            logger.error("Resource not available for fno list: %s", e)
            raise RuntimeError("Resource not available for fno_equity_list")

    def get_gainers_losers(self):
        try:
            ref_path = '/market-data/top-gainers-losers'
            url_gain = f"{self.base_url}/api/live-analysis-variations?index=gainers"
            data_gain = self._get_json(url_gain, ref_path=ref_path)
            ref_path2 = '/market-data/top-gainers-losers'
            url_loss = f"{self.base_url}/api/live-analysis-variations?index=loosers"
            data_loss = self._get_json(url_loss, ref_path=ref_path2)

            def symbols_from_block(block):
                return pd.DataFrame(block.get('data', [])).symbol.to_list() if block and block.get('data') else []

            gain_dict = {
                'Nifty Gainer': symbols_from_block(data_gain.get('NIFTY', {})),
                'Bank Nifty Gainer': symbols_from_block(data_gain.get('BANKNIFTY', {})),
                'Nifty Next 50 Gainer': symbols_from_block(data_gain.get('NIFTYNEXT50', {})),
                'All Securities Gainer': symbols_from_block(data_gain.get('allSec', {})),
                'FNO Gainer': symbols_from_block(data_gain.get('FOSec', {}))
            }

            loss_dict = {
                'Nifty Loser': symbols_from_block(data_loss.get('NIFTY', {})),
                'Bank Nifty Loser': symbols_from_block(data_loss.get('BANKNIFTY', {})),
                'Nifty Next 50 Loser': symbols_from_block(data_loss.get('NIFTYNEXT50', {})),
                'All Securities Loser': symbols_from_block(data_loss.get('allSec', {})),
                'FNO Loser': symbols_from_block(data_loss.get('FOSec', {}))
            }

            return gain_dict, loss_dict
        except Exception as e:
            logger.error("Error fetching gainers/losers: %s", e)
            raise RuntimeError("Resource not available for gainers/losers")

    def get_corporate_action(self, from_date_str: Optional[str] = None, to_date_str: Optional[str] = None, filter: Optional[str] = None):
        if from_date_str is None:
            from_date = datetime.now() - timedelta(days=30)
            from_date_str = from_date.strftime("%d-%m-%Y")
        if to_date_str is None:
            to_date_str = datetime.now().strftime("%d-%m-%Y")
        ref_path = '/companies-listing/corporate-filings-actions'
        url = f"{self.base_url}/api/corporates-corporateActions?index=equities&from_date={from_date_str}&to_date={to_date_str}"
        try:
            df = pd.DataFrame(self._get_json(url, ref_path=ref_path))
            if filter is not None:
                df = df[df['subject'].str.contains(filter, case=False, na=False)]
            return df
        except Exception as e:
            logger.warning("Error fetching Corporate Action Data: %s", e)
            return None

    def get_corporate_announcement(self, from_date_str: Optional[str] = None, to_date_str: Optional[str] = None):
        if from_date_str is None:
            from_date = datetime.now() - timedelta(days=30)
            from_date_str = from_date.strftime("%d-%m-%Y")
        if to_date_str is None:
            to_date_str = datetime.now().strftime("%d-%m-%Y")
        ref_path = '/companies-listing/corporate-filings-announcements'
        url = f"{self.base_url}/api/corporate-announcements?index=equities&from_date={from_date_str}&to_date={to_date_str}"
        try:
            return pd.DataFrame(self._get_json(url, ref_path=ref_path))
        except Exception as e:
            logger.warning("Error fetching Corporate Announcements: %s", e)
            return None

    def get_index_pe_ratio(self):
        try:
            ref_path = '/market-data/index-performances'
            url = f"{self.base_url}/api/allIndices"
            data = self._get_json(url, ref_path=ref_path)
            df = pd.json_normalize(data.get('data', []))
            if df.empty:
                return None
            df = df[['indexSymbol', 'key', 'pe']].copy()
            df = df[df['pe'].astype(str).str.strip() != '']
            df = df[df['pe'].astype(str).str.strip().str.lower() != 'none']
            df.columns = ['Index', 'Type', 'Profit Earning Ratio']
            return df
        except Exception as e:
            logger.warning("Error fetching index PE: %s", e)
            return None

    def get_index_pb_ratio(self):
        try:
            ref_path = '/market-data/index-performances'
            url = f"{self.base_url}/api/allIndices"
            data = self._get_json(url, ref_path=ref_path)
            df = pd.json_normalize(data.get('data', []))
            if df.empty:
                return None
            df = df[['indexSymbol', 'key', 'pb']].copy()
            df = df[df['pb'].astype(str).str.strip() != '']
            df = df[df['pb'].astype(str).str.strip().str.lower() != 'none']
            df.columns = ['Index', 'Type', 'Price Book Ratio']
            return df
        except Exception as e:
            logger.warning("Error fetching index PB: %s", e)
            return None

    def get_index_div_yield(self):
        try:
            ref_path = '/market-data/index-performances'
            url = f"{self.base_url}/api/allIndices"
            data = self._get_json(url, ref_path=ref_path)
            df = pd.json_normalize(data.get('data', []))
            if df.empty:
                return None
            df = df[['indexSymbol', 'key', 'dy']].copy()
            df = df[df['dy'].astype(str).str.strip() != '']
            df = df[df['dy'].astype(str).str.strip().str.lower() != 'none']
            df.columns = ['Index', 'Type', 'Div Yield']
            return df
        except Exception as e:
            logger.warning("Error fetching index dividend yield: %s", e)
            return None

    def get_advance_decline(self):
        try:
            ref_path = '/market-data/live-market-indices'
            url = f"{self.base_url}/api/allIndices"
            data = self._get_json(url, ref_path=ref_path)
            df = pd.json_normalize(data.get('data', []))
            if df.empty:
                return None
            df = df[['indexSymbol', 'advances', 'declines', 'unchanged']].dropna().copy()
            df.columns = ['Index', 'Advances', 'Declines', 'Unchanged']
            return df
        except Exception as e:
            logger.warning("Error fetching advance/decline: %s", e)
            return None

    def most_active_equity_stocks_by_volume(self):
        """
        Get list of most active equity stocks by volume.
        
        Returns:
            list: List of symbols of most active equity stocks by volume
        """
        ref = '/market-data/most-active-equities'
        url = f"{self.base_url}/api/live-analysis-most-active-securities?index=volume"
        
        try:
            df = self._get_table_df_from_url(url, ref_path=ref)
            
            if df is not None and not df.empty and 'data' in df.columns:
                symbols = []
                for _, row in df.iterrows():
                    data_dict = row['data']
                    if isinstance(data_dict, dict) and 'symbol' in data_dict:
                        symbols.append(data_dict['symbol'])
                return symbols
        except Exception as e:
            logger.debug(f"Error extracting symbols: {e}")
        
        return []

    def most_active_equity_stocks_by_value(self):
        """
        Get list of most active equity stocks by value.
        
        Returns:
            list: List of symbols of most active equity stocks by value
        """
        ref = '/market-data/most-active-equities'
        url = f"{self.base_url}/api/live-analysis-most-active-securities?index=value"
        
        try:
            df = self._get_table_df_from_url(url, ref_path=ref)
            
            if df is not None and not df.empty and 'data' in df.columns:
                symbols = []
                for _, row in df.iterrows():
                    data_dict = row['data']
                    if isinstance(data_dict, dict) and 'symbol' in data_dict:
                        symbols.append(data_dict['symbol'])
                return symbols
        except Exception as e:
            logger.debug(f"Error extracting symbols: {e}")
        
        return []

    def most_active_index_calls(self):
        ref = '/market-data/most-active-contracts'
        url = f"{self.base_url}/api/snapshot-derivatives-equity?index=calls-index-vol"
        return self._get_table_df_from_url(url, ref_path=ref)

    def most_active_index_puts(self):
        ref = '/market-data/most-active-contracts'
        url = f"{self.base_url}/api/snapshot-derivatives-equity?index=puts-index-vol"
        return self._get_table_df_from_url(url, ref_path=ref)

    def most_active_stock_calls(self):
        ref = '/market-data/most-active-contracts'
        url = f"{self.base_url}/api/snapshot-derivatives-equity?index=calls-stocks-vol"
        return self._get_table_df_from_url(url, ref_path=ref)

    def most_active_stock_puts(self):
        ref = '/market-data/most-active-contracts'
        url = f"{self.base_url}/api/snapshot-derivatives-equity?index=puts-stocks-vol"
        return self._get_table_df_from_url(url, ref_path=ref)

    def most_active_contracts_by_oi(self):
        ref = '/market-data/most-active-contracts'
        url = f"{self.base_url}/api/snapshot-derivatives-equity?index=oi"
        return self._get_table_df_from_url(url, ref_path=ref)

    def most_active_contracts_by_volume(self):
        ref = '/market-data/most-active-contracts'
        url = f"{self.base_url}/api/snapshot-derivatives-equity?index=contracts"
        return self._get_table_df_from_url(url, ref_path=ref)

    def most_active_futures_contracts_by_volume(self):
        ref = '/market-data/most-active-contracts'
        url = f"{self.base_url}/api/snapshot-derivatives-equity?index=futures"
        return self._get_table_df_from_url(url, ref_path=ref)

    def most_active_options_contracts_by_volume(self):
        ref = '/market-data/most-active-contracts'
        url = f"{self.base_url}/api/snapshot-derivatives-equity?index=options&limit=20"
        return self._get_table_df_from_url(url, ref_path=ref)
    
    def most_active_underlying(self, sort_by: str = "totalTurnover", descending: bool = True):
        """
        Get list of NSE Most Active Underlying symbols.
        
        Args:
            sort_by (str): Column to sort by. Options: 'totalTurnover', 'futTurnover', 
                        'optTurnover', 'totalVolume', 'futVolume', 'optVolume', 'openInterest'
            descending (bool): Sort in descending order if True
            
        Returns:
            list: List of most active underlying symbols
        """
        import pandas as pd
        
        ref_path = "/market-data/most-active-underlying"
        url = f"{self.base_url}/api/live-analysis-most-active-underlying"
        
        try:
            data = self._get_json(url, ref_path=ref_path)
            
            # Handle different response structures
            if isinstance(data, dict):
                for key in ['data', 'records', 'underlyingList', 'underlying']:
                    if key in data and data[key]:
                        df = pd.DataFrame(data[key])
                        break
                else:
                    df = pd.DataFrame([data])
            elif isinstance(data, list):
                df = pd.DataFrame(data)
            else:
                return []
                
            if not df.empty and 'symbol' in df.columns:
                # Sort if requested column exists
                if sort_by in df.columns:
                    df = df.sort_values(by=sort_by, ascending=not descending)
                
                return df['symbol'].tolist()
                
        except Exception as e:
            logger.debug(f"API endpoint failed: {e}")
        
        return []

    def get_insider_trading(self, from_date: str = None, to_date: str = None):
        try:
            if from_date is None:
                start = datetime.now() - timedelta(days=30)
                from_date = start.strftime("%d-%m-%Y")
            if to_date is None:
                to_date = datetime.now().strftime("%d-%m-%Y")
            ref_path = '/companies-listing/corporate-filings-insider-trading'
            url = f"{self.base_url}/api/corporates-pit?index=equities&from_date={from_date}&to_date={to_date}"
            data = self._get_json(url, ref_path=ref_path)
            df = pd.DataFrame(data.get('data', [])) if isinstance(data, dict) else pd.DataFrame(data)
            return df
        except Exception as e:
            logger.warning("Error fetching insider trading data: %s", e)
            return None

    def get_upcoming_results_calendar(self):
        try:
            ref_path = '/companies-listing/corporate-filings-event-calendar'
            url = f"{self.base_url}/api/event-calendar?"
            data = self._get_json(url, ref_path=ref_path)
            df = pd.DataFrame(data if isinstance(data, list) else data.get('data', []) if isinstance(data, dict) else data)
            events = df[df['purpose'].str.contains('Results', case=False, na=False)] if not df.empty and 'purpose' in df.columns else pd.DataFrame()
            return events
        except Exception as e:
            logger.warning("Error fetching upcoming results calendar: %s", e)
            return None

    def get_etf_list(self):
        try:
            ref_path = '/market-data/exchange-traded-funds-etf'
            url = f"{self.base_url}/api/etf"
            data = self._get_json(url, ref_path=ref_path)
            df = pd.DataFrame(data.get('data', [])) if isinstance(data, dict) else pd.DataFrame(data)
            return df if not df.empty else None
        except Exception as e:
            logger.warning("Error fetching ETF list: %s", e)
            return None
        
    def get_bulk_deals(self, days_back=30):
        try:
            # Calculate date range based on days_back parameter
            to_date = datetime.today()
            from_date = to_date - timedelta(days=days_back)

            # Format dates as DD-MM-YYYY for NSE API
            from_date_str = from_date.strftime("%d-%m-%Y")
            to_date_str = to_date.strftime("%d-%m-%Y")
            ref_path = "/report-detail/display-bulk-and-block-deals"
            url = f"{self.base_url}/api/historicalOR/bulk-block-short-deals?optionType=bulk_deals&from={from_date_str}&to={to_date_str}"

            # Fetch JSON data (assuming your _get_json handles cookies & headers)
            data = self._get_json(url, ref_path=ref_path)

            # Convert to DataFrame safely
            df = pd.DataFrame(data.get('data', [])) if isinstance(data, dict) else pd.DataFrame(data)

            return df if not df.empty else None

        except Exception as e:
            logger.warning("Error fetching bulk deals: %s", e)
            return None

    def get_block_deals(self, days_back=30):
        try:
            # Calculate date range based on days_back parameter
            to_date = datetime.today()
            from_date = to_date - timedelta(days=days_back)

            # Format dates as DD-MM-YYYY for NSE API
            from_date_str = from_date.strftime("%d-%m-%Y")
            to_date_str = to_date.strftime("%d-%m-%Y")
            ref_path = "/report-detail/display-bulk-and-block-deals"
            url = f"{self.base_url}/api/historicalOR/bulk-block-short-deals?optionType=block_deals&from={from_date_str}&to={to_date_str}"

            # Fetch JSON data (assuming your _get_json handles cookies & headers)
            data = self._get_json(url, ref_path=ref_path)

            # Convert to DataFrame safely
            df = pd.DataFrame(data.get('data', [])) if isinstance(data, dict) else pd.DataFrame(data)

            return df if not df.empty else None

        except Exception as e:
            logger.warning("Error fetching block deals: %s", e)
            return None
        
    def get_short_selling(self, days_back=30):
        try:
            # Calculate date range based on days_back parameter
            to_date = datetime.today()
            from_date = to_date - timedelta(days=days_back)

            # Format dates as DD-MM-YYYY for NSE API
            from_date_str = from_date.strftime("%d-%m-%Y")
            to_date_str = to_date.strftime("%d-%m-%Y")
            ref_path = "/report-detail/display-bulk-and-block-deals"
            url = f"{self.base_url}/api/historicalOR/bulk-block-short-deals?optionType=short_selling&from={from_date_str}&to={to_date_str}"

            # Fetch JSON data (assuming your _get_json handles cookies & headers)
            data = self._get_json(url, ref_path=ref_path)

            # Convert to DataFrame safely
            df = pd.DataFrame(data.get('data', [])) if isinstance(data, dict) else pd.DataFrame(data)

            return df if not df.empty else None

        except Exception as e:
            logger.warning("Error fetching short selling: %s", e)
            return None
        

