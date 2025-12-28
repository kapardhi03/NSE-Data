from NseUtility import NseUtils
import json

nse = NseUtils()
symbols = ['TATASTEEL', 'MARUTI', 'RELIANCE', 'ITC', 'ULTRACEMCO', 'BHARTIARTL', 'SUNPHARMA']

for s in symbols:
    try:
        info = nse.equity_info(s)
        sector = info.get('Sector')
        pd_sector_ind_all = info.get('metadata', {}).get('pdSectorIndAll', [])
        print(f"{s}: Sector='{sector}'")
        # print(f"pdSectorIndAll={pd_sector_ind_all}")
    except Exception as e:
        print(f"{s}: Error {e}")
