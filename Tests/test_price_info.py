import requests
import pandas as pd
from pprint import pprint

headers = {
            'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/85.0.4183.83 Safari/537.36',
            'Upgrade-Insecure-Requests': "1",
            "DNT": "1",
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*,q=0.8",
            'Accept-Language': 'en-US,en;q=0.9',
            # 'Accept-Encoding': 'gzip, deflate, br, zstd',
            'Accept-Encoding': 'gzip, deflate',
            'Connection': 'keep-alive'
        }

session = requests.Session()
session.get("http://nseindia.com", headers=headers)
cookies = session.cookies.get_dict()
def price_info(symbol):
        """
        Gets all key price related information for a given stock
        :param symbol:
        :param trade_info:
        :return:
        """
        symbol = symbol.replace(' ', '%20').replace('&', '%26')
        ref_url = 'https://www.nseindia.com/get-quotes/equity?symbol=' + symbol
        ref = requests.get(ref_url, headers=headers)
        url = 'https://www.nseindia.com/api/quote-equity?symbol=' + symbol
        data = requests.get(url, headers=headers, cookies=ref.cookies.get_dict()).json()
        if not data:
            return None
        if 'error' in data:
            return None
        # print("-*-"*50)
        # pprint(f'Type: {type(data)}')
        # pprint(data)
        # print("-*-"*50)
        
        
        def get_market_cap():
            issued_Size = data['securityInfo']['issuedSize']
            last_Price = data['priceInfo']['lastPrice']
            market_cap = issued_Size * last_Price
            return f"Market Cap: {market_cap}"
        
        return {
            "Symbol": symbol,
            "Market Cap": get_market_cap(),
            "LastTradedPrice": data['priceInfo']['lastPrice'],
            "PreviousClose": data['priceInfo']['previousClose'],
            "Change": data['priceInfo']['change'],
            "PercentChange": data['priceInfo']['pChange'],
            "Open": data['priceInfo']['open'],
            "Close": data['priceInfo']['close'],
            "High": data['priceInfo']['intraDayHighLow']['max'],
            "Low": data['priceInfo']['intraDayHighLow']['min'],
            "VWAP": data['priceInfo']['vwap'],
            "UpperCircuit": data['priceInfo']['upperCP'],
            "LowerCircuit": data['priceInfo']['lowerCP'],
        }
res = price_info('INFY')
Market_Cap = res['Market Cap']
