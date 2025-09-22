#!/usr/bin/env python3

import pandas as pd
import numpy as np
import datetime as dt
import yfinance as yf
import time

# Selected tickers
# TICKERS = ['RELIANCE.NS', 'INFY.NS', 'HDFCBANK.NS', '^NSEI', '^NSEBANK']
TICKERS = ["RELIANCE.NS"]
PRICE_BINS = 50
SESSIONS = 3
INTERVAL = "1m"  # 1m, 5m, 15m

def get_intraday_data(ticker, period="1d", interval=INTERVAL, max_retries: int = 3, retry_sleep: float = 1.0):
    """
    Robust intraday fetch:
      - retries on transient failures
      - returns a DataFrame or None (if no data)
      - does NOT raise on missing/delisted tickers (caller should handle None)
    """
    ticker = str(ticker).strip()
    attempt = 0
    last_exc = None
    while attempt < max_retries:
        attempt += 1
        try:
            df = yf.download(ticker, period=period, interval=interval, progress=False, auto_adjust=False)
            # sometimes yf returns an empty df without raising; treat as no-data
            if df is None or df.empty:
                last_exc = RuntimeError(f"No data found for {ticker} (attempt {attempt})")
                # sleep and retry for transient cases
                if attempt < max_retries:
                    time.sleep(retry_sleep * (2 ** (attempt - 1)))
                    continue
                else:
                    return None
            # ensure only desired columns and index as datetime
            df = df[['Open', 'High', 'Low', 'Close', 'Volume']].copy()
            df.index = pd.to_datetime(df.index)
            return df
        except Exception as e:
            last_exc = e
            # transient HTTP / network might be fixed by retrying
            if attempt < max_retries:
                time.sleep(retry_sleep * (2 ** (attempt - 1)))
                continue
            else:
                # final failure -> return None so caller can log/skip
                return None
    # fallback
    return None


def get_last_n_session_dates(df, n_sessions=3):
    """Return the last n unique session dates"""
    unique_dates = sorted(list(set(df.index.date)))
    return unique_dates[-n_sessions:]

def compute_session_poc(df_session, price_bins=PRICE_BINS):
    """Compute Session Volume Profile POC for a single session"""
    price_min = df_session['Low'].min()
    price_max = df_session['High'].max()

    # Ensure bin_centers is a proper 1D numpy array
    bins = np.linspace(price_min, price_max, price_bins + 1)
    bin_centers = ((bins[:-1] + bins[1:]) / 2).astype(float).ravel()  # <--- FORCE 1D

    vol_per_bin = np.zeros(len(bin_centers), dtype=float)

    for _, row in df_session.iterrows():
        lo, hi, vol = float(row['Low'].iloc[0]), float(row['High'].iloc[0]), float(row['Volume'].iloc[0])
        mask = (bin_centers >= lo) & (bin_centers <= hi)
        if mask.sum() == 0:
            idx = np.argmin(np.abs(bin_centers - (lo + hi)/2))
            vol_per_bin[idx] += vol
        else:
            vol_per_bin[mask] += vol / mask.sum()

    poc_idx = np.argmax(vol_per_bin)
    poc_price = bin_centers[poc_idx]
    return poc_price


# def main():
#     # print("Available tickers:", [t.replace(".NS","") if ".NS" in t else t for t in TICKERS])
#     # ticker_input = input("Enter ticker symbol: ").strip().upper()
#     # ticker_map = {t.replace(".NS","").upper(): t for t in TICKERS}

#     # ticker = ticker_map[ticker_input]
    
#     for ticker in TICKERS:
#         print(f"\nFetching data for {ticker}...")
#         df = get_intraday_data(ticker, interval=INTERVAL)
#         session_dates = get_last_n_session_dates(df, n_sessions=SESSIONS)

#         # print(f"Last {SESSIONS} sessions: {session_dates}\n")
#         for date in session_dates:
#             df_sess = df[df.index.date == date]
#             if df_sess.empty:
#                 print(f"Session {date}: No data")
#                 continue
#             poc = compute_session_poc(df_sess)
#             print(f"Session {date}: POC = {poc:.2f}")
#         print("-*-"*10)
# if __name__ == "__main__":
#     main()
