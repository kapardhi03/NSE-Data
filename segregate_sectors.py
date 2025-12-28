import os
import pandas as pd
import time
import logging
from NseUtility import NseUtils

# Configure logging
logging.basicConfig(level=logging.INFO, format='%(asctime)s - %(levelname)s - %(message)s')
logger = logging.getLogger(__name__)

# Initialize NSE Utils
nse = NseUtils()

# User defined sectors
TARGET_SECTORS = {
    "Banking & Financials",
    "PSU & Government Enterprises",
    "Energy & Utilities",
    "Metals & Mining",
    "IT & Technology",
    "FMCG & Consumer",
    "Healthcare",
    "Infrastructure & Construction",
    "Automobiles & Auto Ancillaries",
    "Chemicals & Industrials"
}

# Mapping NSE 'Sector' or 'Industry' strings to Target Sectors
# This mapping needs to be comprehensive based on observed values
SECTOR_MAPPING = {
    "Financial Services": "Banking & Financials",
    "Automobile and Auto Components": "Automobiles & Auto Ancillaries",
    "Information Technology": "IT & Technology",
    "Telecommunication": "IT & Technology",
    "Media Entertainment & Publication": "IT & Technology", # Grouping Media with Tech for now or Others? User didn't specify Media.
    "Fast Moving Consumer Goods": "FMCG & Consumer",
    "Consumer Durables": "FMCG & Consumer",
    "Consumer Services": "FMCG & Consumer",
    "Metals & Mining": "Metals & Mining",
    "Construction": "Infrastructure & Construction",
    "Construction Materials": "Infrastructure & Construction",
    "Realty": "Infrastructure & Construction",
    "Power": "Energy & Utilities",
    "Oil Gas & Consumable Fuels": "Energy & Utilities",
    "Healthcare": "Healthcare",
    "Chemicals": "Chemicals & Industrials",
    "Capital Goods": "Chemicals & Industrials",
    "Textiles": "Chemicals & Industrials",
    "Forest Materials": "Chemicals & Industrials",
    "Services": "Chemicals & Industrials", # Defaulting misc services here or others
    "Diversified": "Chemicals & Industrials"
}

# Manual list of PSUs that might be missed by Index check
# Includes NBFC PSUs, Defense, Fertilizers, etc.
MANUAL_PSUS = {
    'HUDCO', 'IREDA', 'LICI', 'IRFC', 'RVNL', 'RITES', 'IRCON', 
    'MAZDOCK', 'COCHINSHIP', 'GRSE', 'BDL', 'HAL', 'BEL', 'BHEL', 
    'SAIL', 'NMDC', 'COALINDIA', 'NTPC', 'POWERGRID', 'ONGC', 'OIL', 
    'GAIL', 'IOC', 'BPCL', 'HPCL', 'MRPL', 'CHENNPETRO',
    'FFACT', 'RCF', 'NFL', 'GSFC', 'GNFC', # Fertilizers
    'SJVN', 'NHPC', 'NBCC', 'SCI', 'CONCOR', 'NALCO', 'NATIONALUM',
    'GICRE', 'NIACL', 'SBIN', 'BANKBARODA', 'PNB', 'CANBK', 'UNIONBANK', 
    'INDIANB', 'BANKINDIA', 'IOB', 'UCOBANK', 'CENTRALBK', 'PSB', 'MAHABANK'
}

def is_psu(symbol, metadata):
    """
    Check if a stock is a PSU based on index membership/manual list.
    """
    # Check Manual List First - Fast and reliable for known ones
    if symbol in MANUAL_PSUS:
        return True

    indices = metadata.get('pdSectorIndAll', [])
    # Ensure indices is a list
    if not isinstance(indices, list):
        return False
        
    psu_indices = ['NIFTY PSE', 'NIFTY PSU BANK', 'NIFTY CPSE', 'NIFTY INDIA RAILWAYS PSU']
    
    # Check if any PSU index is in the stock's index list
    for psu_idx in psu_indices:
        if psu_idx in indices:
            return True
            
    return False

def get_target_sector(symbol, info):
    """
    Determine the target sector for a symbol.
    """
    if not info:
        return "Others"

    # 1. Check for PSU/Govt Enterprise first (Overrides everything)
    metadata = info.get('metadata', {})
    if is_psu(symbol, metadata):
        return "PSU & Government Enterprises"

    # 2. Get NSE Sector string
    nse_sector = info.get('Sector')
    if not nse_sector:
        # Fallback to industry if sector is missing
        nse_sector = info.get('industryInfo', {}).get('macro')
    
    if not nse_sector:
        return "Others"

    # 3. Map to valid target sectors
    if nse_sector in SECTOR_MAPPING:
        return SECTOR_MAPPING[nse_sector]
    
    # Fuzzy match or partial string match can be added here if needed
    # For now, let's log unmapped sectors
    logger.warning(f"Unmapped sector '{nse_sector}' for {symbol}")
    return "Others"

def process_files(input_dir, output_dir):
    if not os.path.exists(output_dir):
        os.makedirs(output_dir)

    for filename in os.listdir(input_dir):
        if not filename.endswith(".csv"):
            continue
            
        file_path = os.path.join(input_dir, filename)
        logger.info(f"Processing {file_path}...")
        
        try:
            df = pd.read_csv(file_path)
            if 'Symbol' not in df.columns:
                logger.warning(f"No 'Symbol' column in {filename}, skipping.")
                continue

            # Dictionary to hold dataframes for each sector
            sector_data = {sector: [] for sector in TARGET_SECTORS}
            sector_data["Others"] = []

            total = len(df)
            for i, row in df.iterrows():
                symbol = row['Symbol']
                # Clean symbol if needed (remove spaces, etc)
                symbol = str(symbol).strip()
                
                try:
                    # Rate limit slightly to be polite to NSE
                    time.sleep(0.1) 
                    info = nse.equity_info(symbol)
                    sector = get_target_sector(symbol, info)
                except Exception as e:
                    logger.error(f"Error fetching info for {symbol}: {e}")
                    sector = "Others"

                logger.info(f"[{i+1}/{total}] {symbol} -> {sector}")
                sector_data[sector].append(row)

            # Write output files
            for sector, rows in sector_data.items():
                if not rows:
                    continue
                
                sector_df = pd.DataFrame(rows)
                # Sanitize filename
                safe_sector_name = sector.replace("/", "_")
                
                out_name = f"{sector}.csv"
                out_path = os.path.join(output_dir, out_name)
                
                header = not os.path.exists(out_path)
                sector_df.to_csv(out_path, mode='a', header=header, index=False)
                logger.info(f"Wrote {len(rows)} rows to {out_name}")

        except Exception as e:
            logger.error(f"Failed to process {filename}: {e}")

if __name__ == "__main__":
    INPUT_DIR = "Stock Lists"
    OUTPUT_DIR = os.path.join(INPUT_DIR, "Segregated")
    
    process_files(INPUT_DIR, OUTPUT_DIR)
