# scripts/get_prices_range.py
import polars as pl
import os
import sys

DATA_DIR = os.path.join(os.path.dirname(__file__), "..", "data", "by_symbol")

def get_prices(symbol: str, start: str, end: str, interval: str = "1d"):
    path = os.path.join(DATA_DIR, f"{symbol}.parquet")
    if not os.path.exists(path):
        raise FileNotFoundError(f"No parquet file for {symbol}")

    df = pl.read_parquet(path)
    df = df.filter((pl.col("date") >= start) & (pl.col("date") <= end))

    if interval == "1d":
        return df.to_dict(as_series=False)

    if interval == "1w":
        df = df.group_by_dynamic("date", every="1w").agg([
            pl.first("open").alias("open"),
            pl.max("high").alias("high"),
            pl.min("low").alias("low"),
            pl.last("close").alias("close"),
            pl.sum("volume").alias("volume"),
        ])
    elif interval == "1mo":
        df = df.group_by_dynamic("date", every="1mo").agg([
            pl.first("open").alias("open"),
            pl.max("high").alias("high"),
            pl.min("low").alias("low"),
            pl.last("close").alias("close"),
            pl.sum("volume").alias("volume"),
        ])

    return df.to_dict(as_series=False)

if __name__ == "__main__":
    # CLI usage: python scripts/get_prices_range.py SYMBOL START END INTERVAL
    sym = sys.argv[1]
    start = sys.argv[2]
    end = sys.argv[3]
    interval = sys.argv[4] if len(sys.argv) > 4 else "1d"
    print(get_prices(sym, start, end, interval))
