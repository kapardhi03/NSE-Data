import requests
import pandas as pd
import json
from io import StringIO, BytesIO

class ScreenerUtils:
    def __init__(self):
        self.headers = {
            'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/85.0.4183.83 Safari/537.36',
            'Upgrade-Insecure-Requests': "1",
            "DNT": "1",
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*,q=0.8",
            'Accept-Language': 'en-US,en;q=0.9',
            'Accept-Encoding': 'gzip, deflate',
            'Connection': 'keep-alive'
        }
        self.base_url = "https://www.screener.in"
        self.session = requests.Session()
        self.session.get("https://www.screener.in", headers=self.headers)
        self.cookies = self.session.cookies.get_dict()
    
    def get_info(self, symbol: str):
        try:
            ref_url = self.base_url
            url = f"https://www.screener.in/company/{symbol}/consolidated"
            ref = requests.get(ref_url, headers=self.headers)
            response = self.session.get(url, headers=self.headers, cookies=ref.cookies.get_dict())

            from bs4 import BeautifulSoup
            soup = BeautifulSoup(response.content, 'html.parser')

            cash_flow_section = soup.find('section', {'id': 'cash-flow'})
            if not cash_flow_section:
                return None

            table = cash_flow_section.find('table')
            if not table:
                return None

            rows = table.find_all('tr')
            header_row = rows[0]
            years = [th.get_text().strip() for th in header_row.find_all(['th', 'td'])[1:] if 'Mar' in th.get_text().strip()]

            cash_flow_data = {}
            for row in rows[1:]:
                cells = row.find_all(['td', 'th'])
                if not cells:
                    continue
                metric_name = cells[0].get_text().strip()
                values = {}
                for i, cell in enumerate(cells[1:]):
                    if i < len(years):
                        value_text = cell.get_text().strip()
                        try:
                            if value_text in ['-', '']:
                                values[years[i]] = 0
                            else:
                                values[years[i]] = float(value_text.replace(',', ''))
                        except:
                            values[years[i]] = value_text
                cash_flow_data[metric_name] = values

            return {
                'symbol': symbol,
                'years': years,
                'cash_flow_data': cash_flow_data
            }
        except Exception as e:
            print(f"[ERROR:get_info] {symbol} → {e}")
            return None
    
    def get_latest_eps(self, symbol: str):
        try:
            url = f"https://www.screener.in/company/{symbol}/consolidated"
            response = self.session.get(url, headers=self.headers, cookies=self.cookies)

            from bs4 import BeautifulSoup
            soup = BeautifulSoup(response.content, "html.parser")

            pl_section = soup.find("section", {"id": "profit-loss"})
            if not pl_section:
                return None

            table = pl_section.find("table")
            if not table:
                return None

            rows = table.find_all("tr")
            header_row = rows[0]
            years = [th.get_text().strip() for th in header_row.find_all(["th", "td"])[1:]]

            for row in rows[1:]:
                cells = row.find_all(["td", "th"])
                if not cells:
                    continue
                metric = cells[0].get_text().strip()
                if metric.startswith("EPS"):
                    for i, cell in enumerate(cells[1:]):
                        val = cell.get_text().strip()
                        if years[i] == "TTM":
                            try:
                                return float(val.replace(",", ""))
                            except:
                                return val
                    last_val = cells[-1].get_text().strip()
                    try:
                        return float(last_val.replace(",", ""))
                    except:
                        return last_val
            return None
        except Exception as e:
            print(f"[ERROR:get_latest_eps] {symbol} → {e}")
            return None

    def get_ttm_profit_growth(self, symbol: str):
        try:
            url = f"https://www.screener.in/company/{symbol}/consolidated"
            response = self.session.get(url, headers=self.headers, cookies=self.cookies)

            from bs4 import BeautifulSoup
            soup = BeautifulSoup(response.content, "html.parser")

            tables = soup.find_all("table", {"class": "ranges-table"})
            for table in tables:
                th = table.find("th")
                if th and "Compounded Profit Growth" in th.get_text():
                    rows = table.find_all("tr")
                    for row in rows[1:]:
                        cells = row.find_all("td")
                        if len(cells) == 2:
                            label = cells[0].get_text().strip().replace(":", "")
                            value = cells[1].get_text().strip()
                            if label == "TTM":
                                return value
            return None
        except Exception as e:
            print(f"[ERROR:get_ttm_profit_growth] {symbol} → {e}")
            return None