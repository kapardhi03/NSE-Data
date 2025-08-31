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
            # 'Accept-Encoding': 'gzip, deflate, br, zstd',
            'Accept-Encoding': 'gzip, deflate',
            'Connection': 'keep-alive'
        }
        self.base_url = "https://www.screener.in"
        self.session = requests.Session()
        self.session.get("https://www.screener.in", headers=self.headers)
        self.cookies = self.session.cookies.get_dict()
    
    def get_info(self, symbol: str):
        ref_url = self.base_url
        url = f"https://www.screener.in/company/{symbol}/consolidated"
        print(url)
        ref = requests.get(ref_url, headers=self.headers)
        response = self.session.get(url, headers=self.headers, cookies=ref.cookies.get_dict())
        
        from bs4 import BeautifulSoup
        import re
        
        soup = BeautifulSoup(response.content, 'html.parser')
        
        # Find cash flow section
        cash_flow_section = soup.find('section', {'id': 'cash-flow'})
        if not cash_flow_section:
            return None
        
        table = cash_flow_section.find('table')
        if not table:
            return None
        
        rows = table.find_all('tr')
        
        # Extract years (column headers)
        header_row = rows[0]
        years = []
        for th in header_row.find_all(['th', 'td'])[1:]:  # Skip first column
            year_text = th.get_text().strip()
            if 'Mar' in year_text:  # Match "Mar 2024" format
                years.append(year_text)
        
        # Extract data rows
        cash_flow_data = {}
        
        for row in rows[1:]:  # Skip header row
            cells = row.find_all(['td', 'th'])
            if not cells:
                continue
                
            # Get metric name (first column)
            metric_name = cells[0].get_text().strip()
            
            # Get values for each year
            values = {}
            for i, cell in enumerate(cells[1:]):
                if i < len(years):
                    value_text = cell.get_text().strip()
                    # Convert to number or keep as string if conversion fails
                    try:
                        if value_text == '-' or value_text == '':
                            values[years[i]] = 0
                        else:
                            # Remove commas and convert to float
                            clean_value = value_text.replace(',', '')
                            values[years[i]] = float(clean_value)
                    except:
                        values[years[i]] = value_text
            
            cash_flow_data[metric_name] = values
        
        return {
            'symbol': symbol,
            'years': years,
            'cash_flow_data': cash_flow_data
        }

    # def get_cash_flow(self):
    #     ref_url = "https://www.screener.in/company/INFY/consolidated/#cash-flow"
    #     ref = requests.get(ref_url, headers=self.headers)
    #     url = f"https://www.screener.in/api/company/1489/schedules/?parent=Cash+from+Operating+Activity&section=cash-flow&consolidated="

scr = ScreenerUtils()
from pprint import pprint
# pprint(scr.get_info('INFY'))

scr = ScreenerUtils()
data = scr.get_info('INFY')

if data:
    print(f"Symbol: {data['symbol']}")
    print(f"Years: {data['years']}")
    
    # Print in table format like the image
    print("\nCash Flow Data:")
    print("-" * 150)
    
    # Print header
    print(f"{'Metric':<30}", end="")
    for year in data['years']:
        print(f"{year:>12}", end="")
    print()
    print("-" * 150)
    
    # Print each row
    for metric, values in data['cash_flow_data'].items():
        print(f"{metric:<30}", end="")
        for year in data['years']:
            value = values.get(year, 0)
            print(f"{value:>12}", end="")
        print()