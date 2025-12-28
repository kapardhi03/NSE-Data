import csv
import pandas as pd

def get_sectors_from_csv(file_path):
    """
    Reads a CSV file containing stock data and returns a list of unique sectors.

    :param file_path: Path to the CSV file.
    :return: List of unique sectors.
    """
    df = pd.read_csv(file_path)
    if 'Sector' in df.columns:
        unique_sectors = df['Sector'].dropna().unique().tolist()
        return unique_sectors
    else:
        raise ValueError("The CSV file does not contain a 'Sector' column.")
    

def extract_stocks(file_path):
    """
    Reads a CSV file containing stock data and returns a list of stocks with their sectors.

    :param file_path: Path to the CSV file.
    :return: List of dictionaries with stock symbol and sector.
    """
    df = pd.read_csv(file_path)
    if 'Symbol' in df.columns and 'Sector' in df.columns:
        stocks = df[['Symbol', 'Sector']].dropna().to_dict(orient='records')
        return stocks
    else:
        raise ValueError("The CSV file must contain 'Symbol' and 'Sector' columns.")
    
if __name__ == "__main__":
    csv_file_path = "Stock Lists/F&O Stocks.csv.csv"  # Replace with your CSV file path

    try:
        sectors = get_sectors_from_csv(csv_file_path)
        print("Unique Sectors:")
        for sector in sectors:
            print(sector)

        stocks = extract_stocks(csv_file_path)
        print("\nStocks with Sectors:")
        for stock in stocks:
            print(f"Symbol: {stock['Symbol']}, Sector: {stock['Sector']}")
    except ValueError as e:
        print(e)