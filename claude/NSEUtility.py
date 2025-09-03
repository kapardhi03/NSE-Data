# Enhanced NSEUtility.py with caching and session reuse

import requests
import pandas as pd
from datetime import datetime, timedelta
import time
from typing import Dict, Any, Optional
from cachetools import TTLCache

class NseUtilsOptimized:
    def __init__(self, cache_ttl_seconds=60):
        self.headers = {
            'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/85.0.4183.83 Safari/537.36',
            'Upgrade-Insecure-Requests': "1",
            "DNT": "1",
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*,q=0.8",
            'Accept-Language': 'en-US,en;q=0.9',
            'Accept-Encoding': 'gzip, deflate',
            'Connection': 'keep-alive'
        }
        self.base_url = "http://nseindia.com"
        self.session = requests.Session()
        self.session.headers.update(self.headers)
        self.session.get("http://nseindia.com", headers=self.headers)
        self.cookies = self.session.cookies.get_dict()
        
        # TTL Cache for API responses (60 seconds default)
        self.response_cache = TTLCache(maxsize=1000, ttl=cache_ttl_seconds)
        
    def _cached_request(self, url: str, cache_key: str = None) -> Optional[Dict[str, Any]]:
        """Make cached HTTP request"""
        if cache_key is None:
            cache_key = url
            
        # Check cache first
        if cache_key in self.response_cache:
            return self.response_cache[cache_key]
            
        try:
            response = self.session.get(url, headers=self.headers, timeout=10)
            if response.status_code == 200:
                data = response.json()
                self.response_cache[cache_key] = data
                return data
        except Exception as e:
            print(f"Request failed for {url}: {e}")
            return None
            
    def equity_info_comprehensive(self, symbol: str) -> Dict[str, Any]:
        """
        Enhanced equity_info that fetches both basic and trade data in one go
        Returns comprehensive data structure with all available fields
        """
        symbol = symbol.replace(' ', '%20').replace('&', '%26')
        
        # Primary equity data
        ref_url = 'https://www.nseindia.com/get-quotes/equity?symbol=' + symbol
        try:
            ref = self.session.get(ref_url, headers=self.headers, timeout=5)
        except:
            pass
            
        url = 'https://www.nseindia.com/api/quote-equity?symbol=' + symbol
        basic_data = self._cached_request(url, f"equity_basic_{symbol}")
        
        if not basic_data:
            return {}
            
        # Trade data
        trade_url = url + "&section=trade_info" 
        trade_data = self._cached_request(trade_url, f"equity_trade_{symbol}")
        
        # Merge all data
        if trade_data:
            basic_data['tradeData'] = trade_data
            
        return basic_data
        
    def extract_all_fields_from_equity_info(self, symbol: str, equity_data: Dict[str, Any]) -> Dict[str, Any]:
        """
        Extract all possible fields from the comprehensive equity_info response
        This reduces the need for separate API calls
        """
        result = {
            "Symbol": symbol,
            "Name": None,
            "MarketCap": None,
            "CMP": None,
            "PE": None,
            "Sector": None,
            "52WH": None,
            "52WL": None,
            "VWAP": None,
            "TradeVolume": None,
            "Change%": None,
            "Public Holding %": None,
            "Promotor Holding %": None,
            "Promotor Pledge %": None,
        }
        
        if not equity_data:
            return result
            
        try:
            # Extract basic info
            result["Name"] = equity_data.get("info", {}).get("companyName") or equity_data.get("metadata", {}).get("companyName", symbol)
            
            # Market cap from trade data
            if "tradeData" in equity_data:
                trade_info = equity_data["tradeData"].get("marketDeptOrderBook", {}).get("tradeInfo", {})
                result["MarketCap"] = self._safe_float(trade_info.get("totalMarketCap"))
                result["TradeVolume"] = self._safe_float(trade_info.get("totalTradedVolume"))
            
            # Price info
            price_info = equity_data.get("priceInfo", {})
            result["CMP"] = self._safe_float(price_info.get("lastPrice"))
            result["VWAP"] = self._safe_float(price_info.get("vwap"))
            result["Change%"] = self._safe_float(price_info.get("pChange"))
            
            # PE ratio from metadata
            result["PE"] = self._safe_float(equity_data.get("metadata", {}).get("pdSectorPe"))
            
            # Sector from industryInfo
            result["Sector"] = equity_data.get("industryInfo", {}).get("sector")
            
        except Exception as e:
            print(f"Error extracting fields for {symbol}: {e}")
            
        return result
        
    def get_52week_high_low_batch(self, symbols: list) -> Dict[str, Dict]:
        """Get 52-week high/low for multiple symbols efficiently"""
        try:
            url = 'https://nsearchives.nseindia.com/content/CM_52_wk_High_low_25012024.csv'
            
            # Cache the CSV data
            csv_data = self._cached_request(url, "52week_csv_data")
            if not csv_data:
                # Fallback: fetch CSV directly
                response = self.session.get(url, headers=self.headers)
                from io import StringIO
                data = StringIO(response.text.replace(
                    '"Disclaimer - The Data provided in the adjusted 52 week high and adjusted 52 week low columns  are adjusted for corporate actions (bonus, splits & rights).For actual (unadjusted) 52 week high & low prices, kindly refer bhavcopy."\n"Effective for 25-Jan-2024"\n',
                    ''))
                df = pd.read_csv(data)
                self.response_cache["52week_csv_data"] = df.to_dict('records')
            else:
                df = pd.DataFrame(csv_data)
                
            # Create symbol lookup
            result = {}
            for _, row in df.iterrows():
                if row['SYMBOL'] in symbols:
                    result[row['SYMBOL']] = {
                        "52WH": self._safe_float(row["Adjusted 52_Week_High"]),
                        "52WL": self._safe_float(row["Adjusted 52_Week_Low"])
                    }
            return result
        except:
            return {}
    
    def _safe_float(self, value):
        """Safely convert to float"""
        try:
            if value is None or str(value).strip() in ['', 'N/A', 'None', 'nan', '-']:
                return None
            return float(value)
        except:
            return None
    
    def most_active_equity_stocks_by_volume(self):
        try:
            ref_url = 'https://www.nseindia.com/market-data/most-active-equities'
            ref = requests.get(ref_url, headers=self.headers)
            url = 'https://www.nseindia.com/api/live-analysis-most-active-securities?index=volume'
            response = self.session.get(url, headers=self.headers, cookies=ref.cookies.get_dict())

            data = response.json()  # Convert response to JSON

            # Convert JSON data to a DataFrame
            df = pd.DataFrame(data['data'])  # Extract the main data list

            if df.empty:
                return None
            else:
                return df
        except Exception as e:
            print("Error fetching Corporate Action Data. Check your input")
            return None

    def most_active_equity_stocks_by_value(self):
        try:
            ref_url = 'https://www.nseindia.com/market-data/most-active-equities'
            ref = requests.get(ref_url, headers=self.headers)
            url = 'https://www.nseindia.com/api/live-analysis-most-active-securities?index=value'
            response = self.session.get(url, headers=self.headers, cookies=ref.cookies.get_dict())

            data = response.json()  # Convert response to JSON

            # Convert JSON data to a DataFrame
            df = pd.DataFrame(data['data'])  # Extract the main data list

            if df.empty:
                return None
            else:
                return df
        except Exception as e:
            print("Error fetching Corporate Action Data. Check your input")
            return None