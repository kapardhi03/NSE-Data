import MetaTrader5 as mt5
import pandas as pd
import numpy as np
from datetime import datetime

# Connect to MT5 terminal
if not mt5.initialize():
    print("❌ MT5 Initialization failed")
    quit()

# Login if needed (demo or real)
# mt5.login(account=123456, password="your_password", server="YourBroker-Server")


def atr(high, low, close, period=7):
    tr1 = high - low
    tr2 = abs(high - close.shift(1))
    tr3 = abs(low - close.shift(1))
    tr = pd.concat([tr1, tr2, tr3], axis=1).max(axis=1)
    return tr.rolling(period).mean()

def supertrend(high, low, close, period=7, multiplier=3.0):
    atr_val = atr(high, low, close, period)
    hl2 = (high + low) / 2
    upperband = hl2 + multiplier * atr_val
    lowerband = hl2 - multiplier * atr_val
    
    st = pd.Series(index=close.index)
    direction = pd.Series(index=close.index)

    for i in range(len(close)):
        if i == 0:
            st.iloc[i] = hl2.iloc[i]
            direction.iloc[i] = 1
        else:
            if close.iloc[i] > st.iloc[i-1]:
                st.iloc[i] = max(lowerband.iloc[i], st.iloc[i-1])
                direction.iloc[i] = 1
            else:
                st.iloc[i] = min(upperband.iloc[i], st.iloc[i-1])
                direction.iloc[i] = -1
    return st, direction

def psar(high, low, step=0.02, max_step=0.2):
    psar = pd.Series(index=high.index)
    bull = True
    af = step
    ep = low.iloc[0]
    psar.iloc[0] = low.iloc[0]

    for i in range(1, len(high)):
        prev_psar = psar.iloc[i-1]
        if bull:
            psar.iloc[i] = prev_psar + af * (ep - prev_psar)
            if high.iloc[i] > ep:
                ep = high.iloc[i]
                af = min(af + step, max_step)
            if low.iloc[i] < psar.iloc[i]:
                bull = False
                psar.iloc[i] = ep
                ep = low.iloc[i]
                af = step
        else:
            psar.iloc[i] = prev_psar + af * (ep - prev_psar)
            if low.iloc[i] < ep:
                ep = low.iloc[i]
                af = min(af + step, max_step)
            if high.iloc[i] > psar.iloc[i]:
                bull = True
                psar.iloc[i] = ep
                ep = high.iloc[i]
                af = step
    return psar

def buy_condition(df, level_one=5, atr_period=7, multiplier=3.0):
    high, low, close = df["high"], df["low"], df["close"]

    # Supertrend
    st, st_dir = supertrend(high, low, close, atr_period, multiplier)

    # PSAR
    sar = psar(high, low)

    # RangeHigh
    h1 = high.rolling(level_one).max()
    pivot_top = high[high > h1.shift(1)]
    range_high = pivot_top.shift(level_one - 2)

    psar_bullish = sar.iloc[-1] < close.iloc[-1]
    supertrend_bullish = st_dir.iloc[-1] == 1
    price_breakout = close.iloc[-1] > range_high.iloc[-1]
    rh_above_st = range_high.iloc[-1] > st.iloc[-1]

    return psar_bullish and supertrend_bullish and price_breakout and rh_above_st


def exit_condition(df):
    high, low, close = df["high"], df["low"], df["close"]
    sar = psar(high, low)
    psar_bearish = sar.iloc[-1] > close.iloc[-1]
    return psar_bearish


def get_candles(symbol="XAUUSD", timeframe=mt5.TIMEFRAME_M5, bars=500):
    rates = mt5.copy_rates_from_pos(symbol, timeframe, 0, bars)
    df = pd.DataFrame(rates)
    df["time"] = pd.to_datetime(df["time"], unit="s")
    return df

# Fetch recent candles
df = get_candles("XAUUSD", mt5.TIMEFRAME_M1, 300)

# Check conditions
if buy_condition(df):
    print("✅ BUY Signal for XAUUSD")

if exit_condition(df):
    print("❌ EXIT Signal for XAUUSD")
