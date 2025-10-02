import time
import math
import logging
from datetime import datetime, timezone, timedelta

import pandas as pd
import numpy as np
import MetaTrader5 as mt5


SYMBOL = "XAUUSD"           # <-- Change to your broker symbol if needed (e.g. "XAUUSD.r", "GOLD")
TIMEFRAME = mt5.TIMEFRAME_M1  # timeframe for bars used in indicator calculations (1 minute here)
LOOKBACK_BARS = 200         # how many bars to fetch for indicator calculations
LOT_SIZE = 2             # trade size (lots). Adjust per your account/leverage/risk
SLIPPAGE_POINTS = 50        # allowable slippage in points (broker points, not pips). Tune per broker
SLEEP_SECONDS = 0.025           # loop frequency; 1 second is responsive but not extreme
MAX_ORDERS = 1              # allow only 1 position at a time for this strategy (as Pine var inTrade)
ATR_PERIOD = 7             # corresponds to your Pine variable atrPeriod
MULTIPLIER = 3.0            # supertrend multiplier, matches Pine variable multiplier
LEVEL_ONE = 5               # used to compute rangeHigh (N-bar highest)
PSAR_START = 0.02           # PSAR start
PSAR_INCREMENT = 0.02       # PSAR increment
PSAR_MAX = 0.2              # PSAR maximum

# Logging
logging.basicConfig(level=logging.INFO, format='%(asctime)s %(levelname)s: %(message)s')

# --------------------------
# Helper: connect / disconnect
# --------------------------
def connect_mt5():
    if not mt5.initialize():
        raise RuntimeError(f"Failed to initialize MT5, error code: {mt5.last_error()}")
    logging.info("MT5 initialized")

def shutdown_mt5():
    mt5.shutdown()
    logging.info("MT5 shutdown complete")

# --------------------------
# Helper: fetch OHLCV data as pandas DataFrame
# --------------------------
def get_ohlcv(symbol: str, timeframe: int, count: int) -> pd.DataFrame:
    """
    Returns a DataFrame with columns: time, open, high, low, close, tick_volume
    time is timezone-aware UTC datetime.
    """
    rates = mt5.copy_rates_from_pos(symbol, timeframe, 0, count)
    if rates is None:
        raise RuntimeError(f"Failed to get rates for {symbol}: {mt5.last_error()}")
    df = pd.DataFrame(rates)
    # Convert time (seconds) to datetime
    df['time'] = pd.to_datetime(df['time'], unit='s', utc=True)
    return df[['time', 'open', 'high', 'low', 'close', 'tick_volume']]

# --------------------------
# Indicators implementations
# --------------------------
def atr(series_high, series_low, series_close, period):
    """True Range / ATR implementation (pandas series -> numpy arrays)"""
    high = np.asarray(series_high)
    low = np.asarray(series_low)
    close = np.asarray(series_close)
    tr1 = high - low
    tr2 = np.abs(high - np.roll(close, 1))
    tr3 = np.abs(low - np.roll(close, 1))
    tr = np.maximum.reduce([tr1, tr2, tr3])
    # first TR for index 0 is tr1[0]
    atr = np.zeros_like(tr)
    # simple Wilder smoothing (exponential with alpha = 1/period)
    atr[0] = tr[0]
    alpha = 1.0 / period
    for i in range(1, len(tr)):
        atr[i] = (1 - alpha) * atr[i - 1] + alpha * tr[i]
    return atr

def compute_supertrend(df, period=ATR_PERIOD, multiplier=MULTIPLIER):
    """
    Returns supertrend series and direction series (1 for bull, -1 for bear)
    Simple implementation matching common Supertrend definition:
     - basic upper/lower bands = hl2 +/- multiplier * ATR
     - then final upper/lower with previous values to avoid flips
     - trend flips when close crosses band
    """
    hl2 = (df['high'] + df['low']) / 2.0
    atr_arr = atr(df['high'].values, df['low'].values, df['close'].values, period)
    upperband = hl2 + multiplier * atr_arr
    lowerband = hl2 - multiplier * atr_arr

    final_upper = np.copy(upperband)
    final_lower = np.copy(lowerband)
    supertrend = np.zeros(len(df))
    direction = np.ones(len(df), dtype=int)

    # initialize
    supertrend[0] = hl2.iloc[0]
    direction[0] = 1

    for i in range(1, len(df)):
        # final upper/lower adjust to previous
        final_upper[i] = min(upperband[i], final_upper[i - 1]) if (upperband[i - 1] is not None) else upperband[i]
        final_lower[i] = max(lowerband[i], final_lower[i - 1]) if (lowerband[i - 1] is not None) else lowerband[i]

        # determine trend
        if df['close'].iat[i] > final_upper[i - 1]:
            direction[i] = 1
        elif df['close'].iat[i] < final_lower[i - 1]:
            direction[i] = -1
        else:
            direction[i] = direction[i - 1]
            if direction[i] == 1:
                final_upper[i] = max(final_upper[i], upperband[i])
            else:
                final_lower[i] = min(final_lower[i], lowerband[i])

        # supertrend value
        supertrend[i] = final_lower[i] if direction[i] == 1 else final_upper[i]

    return supertrend, direction, atr_arr

def compute_psar(high, low, close, start=PSAR_START, inc=PSAR_INCREMENT, maximum=PSAR_MAX):
    """
    Parabolic SAR implementation (vectorized loop).
    Returns psar array where psar[i] is the PSAR value at bar i.
    """
    high = np.asarray(high)
    low = np.asarray(low)
    close = np.asarray(close)
    length = len(high)
    psar = np.zeros(length)
    # Direction flags: True -> uptrend, False -> downtrend
    up = True
    af = start
    ep = high[0]  # extreme point
    psar[0] = low[0]  # start value: near low

    for i in range(1, length):
        prev = psar[i-1]
        # compute provisional PSAR
        psar_val = prev + af * (ep - prev)

        # In uptrend, PSAR cannot be above previous two lows
        if up:
            if i >= 2:
                psar_val = min(psar_val, low[i-1], low[i-2])
        else:
            if i >= 2:
                psar_val = max(psar_val, high[i-1], high[i-2])

        # Check for reversal
        if up:
            if low[i] < psar_val:
                # reversal to downtrend
                up = False
                psar[i] = ep  # set to prior EP
                ep = low[i]
                af = start
            else:
                psar[i] = psar_val
                # update EP and AF
                if high[i] > ep:
                    ep = high[i]
                    af = min(af + inc, maximum)
        else:
            if high[i] > psar_val:
                # reversal to uptrend
                up = True
                psar[i] = ep
                ep = high[i]
                af = start
            else:
                psar[i] = psar_val
                if low[i] < ep:
                    ep = low[i]
                    af = min(af + inc, maximum)

    return psar

# --------------------------
# Trading helpers
# --------------------------
def symbol_info_check(symbol):
    info = mt5.symbol_info(symbol)
    if info is None:
        raise RuntimeError(f"Symbol {symbol} not found on server")
    if not info.visible:
        # try to enable trading for symbol
        if not mt5.symbol_select(symbol, True):
            raise RuntimeError(f"Failed to select symbol {symbol}")
    logging.info(f"Symbol {symbol} is ready. Tick size: {info.trade_tick_size}, digits: {info.digits}")

def get_position_for_symbol(symbol):
    positions = mt5.positions_get(symbol=symbol)
    if positions is None:
        return []
    return positions

def close_all_positions_for_symbol(symbol):
    positions = get_position_for_symbol(symbol)
    if not positions:
        return
    for pos in positions:
        ticket = pos.ticket
        volume = pos.volume
        if pos.type == mt5.POSITION_TYPE_BUY:
            order_type = mt5.ORDER_TYPE_SELL
            price = mt5.symbol_info_tick(symbol).bid
        else:
            order_type = mt5.ORDER_TYPE_BUY
            price = mt5.symbol_info_tick(symbol).ask
        request = {
            "action": mt5.TRADE_ACTION_DEAL,
            "symbol": symbol,
            "volume": volume,
            "type": order_type,
            "position": ticket,
            "price": price,
            "deviation": SLIPPAGE_POINTS,
            "magic": 123456,
            "comment": "exit_by_bot",
            "type_time": mt5.ORDER_TIME_GTC,
            "type_filling": mt5.ORDER_FILLING_IOC,
        }
        result = mt5.order_send(request)
        logging.info(f"Close position result: {result}")

def place_market_order(symbol, is_buy: bool, lot: float):
    tick = mt5.symbol_info_tick(symbol)
    if tick is None:
        raise RuntimeError("Failed to get tick data")
    price = tick.ask if is_buy else tick.bid
    order_type = mt5.ORDER_TYPE_BUY if is_buy else mt5.ORDER_TYPE_SELL
    request = {
        "action": mt5.TRADE_ACTION_DEAL,
        "symbol": symbol,
        "volume": lot,
        "type": order_type,
        "price": price,
        "deviation": SLIPPAGE_POINTS,
        "magic": 123456,
        "comment": "entry_by_bot",
        "type_time": mt5.ORDER_TIME_GTC,
        "type_filling": mt5.ORDER_FILLING_IOC,
    }
    result = mt5.order_send(request)
    return result

# --------------------------
# Signal evaluator: applies strategy logic to bar data and indicators
# --------------------------
def evaluate_signals(df):
    """
    Compute indicators on df and return booleans: buy_signal, exit_signal
    Follows your Pine logic:
      - psarBullish = psar < close
      - supertrend bullish if stDir == 1
      - rawBuyCondition = psarBullish and stDir == 1 and close > rangeHigh and rangeHigh > st
      - rawExitCondition = psarBearish (psar > close)
    For rangeHigh we will use highest(high) of previous LEVEL_ONE bars (shift 1 to avoid using current bar)
    """
    if len(df) < max(LOOKBACK_BARS, LEVEL_ONE + 3):
        return False, False, {}

    # compute supertrend and direction
    st, stDir, atr_arr = compute_supertrend(df, period=ATR_PERIOD, multiplier=MULTIPLIER)

    # compute PSAR
    psar_arr = compute_psar(df['high'].values, df['low'].values, df['close'].values,
                            start=PSAR_START, inc=PSAR_INCREMENT, maximum=PSAR_MAX)

    # compute rangeHigh as highest of previous LEVEL_ONE bars (exclude current bar)
    highs = df['high']
    # shift by 1 to make it breakout over previous bars, like Pine common practice
    range_high_series = highs.shift(1).rolling(window=LEVEL_ONE, min_periods=1).max()
    # align arrays
    idx = -1  # last bar index
    close = df['close'].iat[idx]
    psar = psar_arr[idx]
    st_val = st[idx]
    st_dir = stDir[idx]
    range_high = range_high_series.iat[idx]

    psar_bullish = (psar < close)
    psar_bearish = (psar > close)
    raw_buy = psar_bullish and (st_dir == 1) and (close > range_high) and (range_high > st_val)
    raw_exit = psar_bearish

    debug = {
        "close": float(close),
        "psar": float(psar),
        "psar_bullish": bool(psar_bullish),
        "st_val": float(st_val),
        "st_dir": int(st_dir),
        "range_high": float(range_high) if not math.isnan(range_high) else None,
        "raw_buy": bool(raw_buy),
        "raw_exit": bool(raw_exit),
    }
    return raw_buy, raw_exit, debug

# --------------------------
# Main trading loop
# --------------------------
def main():
    connect_mt5()
    try:
        symbol_info_check(SYMBOL)

        last_signal_time = None
        in_trade = False

        logging.info("Starting main loop. Press Ctrl+C to exit.")
        while True:
            try:
                # fetch recent bars
                df = get_ohlcv(SYMBOL, TIMEFRAME, LOOKBACK_BARS)
                buy_sig, exit_sig, dbg = evaluate_signals(df)
                now = datetime.now(timezone.utc)

                # fetch current positions for symbol
                positions = get_position_for_symbol(SYMBOL)
                in_trade = len(positions) > 0

                logging.debug(f"DBG: {dbg}, in_trade={in_trade}")

                # Single-shot logic: only open when not in trade
                if (not in_trade) and buy_sig:
                    # Prevent repeated execution on the same bar by checking last_signal_time
                    last_bar_time = df['time'].iat[-1]
                    if last_signal_time == last_bar_time:
                        # already acted on this bar
                        pass
                    else:
                        logging.info(f"Buy signal detected. Debug: {dbg}")
                        result = place_market_order(SYMBOL, is_buy=True, lot=LOT_SIZE)
                        logging.info(f"Order send result: {result}")
                        if result is not None and result.retcode == mt5.TRADE_RETCODE_DONE:
                            last_signal_time = last_bar_time
                        # After sending, allow trade to show in positions next loop
                elif in_trade and exit_sig:
                    # Close all positions for symbol
                    last_bar_time = df['time'].iat[-1]
                    if last_signal_time == last_bar_time:
                        pass
                    else:
                        logging.info(f"Exit signal detected. Debug: {dbg}")
                        close_all_positions_for_symbol(SYMBOL)
                        last_signal_time = last_bar_time

                # Sleep and repeat
                time.sleep(SLEEP_SECONDS)

            except KeyboardInterrupt:
                logging.info("Keyboard interrupt, exiting loop.")
                break
            except Exception as e:
                logging.exception(f"Exception in main loop: {e}")
                # short sleep to avoid tight error loop
                time.sleep(2)

    finally:
        shutdown_mt5()

if __name__ == "__main__":
    main()
