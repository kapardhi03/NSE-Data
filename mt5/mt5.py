import time, math
import numpy as np
import pandas as pd
import MetaTrader5 as mt5
from datetime import datetime

SYMBOL = "XAUUSD"
LOT = 2.0
ATR_PERIOD = 7
MULTIPLIER = 3.0
LEVEL_ONE = 5
SLEEP = 0.025
TIMEFRAME = mt5.TIMEFRAME_M1
N_BARS = 300
DEVIATION = 10

def log(*args):
    print(datetime.utcnow().strftime("%Y-%m-%d %H:%M:%S.%f")[:-3], *args)

def init():
    if not mt5.initialize():
        log("mt5 initialize failed"); raise SystemExit()
    sym = mt5.symbol_info(SYMBOL)
    if sym is None:
        log("symbol missing"); mt5.shutdown(); raise SystemExit()
    if not sym.visible:
        mt5.symbol_select(SYMBOL, True)
    return sym

def round_price(p, point):
    return round(p/point) * point

def round_vol(v, step, vmin):
    steps = math.floor(v/step)
    vol = steps * step
    if vol < vmin:
        vol = vmin
    return float(round(vol, 8))

def get_bars(n):
    rates = mt5.copy_rates_from_pos(SYMBOL, TIMEFRAME, 0, n)
    if rates is None or len(rates) == 0:
        return None
    return pd.DataFrame(rates)

def atr(high, low, close, period):
    h = np.asarray(high, float); l = np.asarray(low, float); c = np.asarray(close, float)
    n = len(c)
    if n == 0: return np.array([])
    prev = np.concatenate(([c[0]], c[:-1]))
    tr = np.maximum.reduce([h - l, np.abs(h - prev), np.abs(l - prev)])
    a = np.full(n, np.nan)
    if n >= period:
        a[period-1] = tr[:period].mean()
        for i in range(period, n):
            a[i] = (a[i-1] * (period - 1) + tr[i]) / period
    return a

def supertrend(df, atr_period, multiplier):
    high = df['high'].to_numpy(); low = df['low'].to_numpy(); close = df['close'].to_numpy()
    n = len(close)
    at = atr(high, low, close, atr_period)
    st = np.full(n, np.nan); trend_up = np.full(n, False)
    for i in range(n):
        if np.isnan(at[i]): continue
        hl2 = (high[i] + low[i]) / 2.0
        upper = hl2 + multiplier * at[i]
        lower = hl2 - multiplier * at[i]
        if i == 0:
            st[i] = upper; trend_up[i] = close[i] > st[i]; continue
        prev_st = st[i-1]; prev_trend = trend_up[i-1]
        if prev_trend:
            s = min(upper, prev_st) if not math.isnan(prev_st) else upper
            if low[i] <= s:
                trend_up[i] = False; st[i] = upper
            else:
                trend_up[i] = True; st[i] = s
        else:
            s = max(lower, prev_st) if not math.isnan(prev_st) else lower
            if high[i] >= s:
                trend_up[i] = True; st[i] = lower
            else:
                trend_up[i] = False; st[i] = s
    return st, trend_up

def parabolic_sar(high, low, close, start=0.02, inc=0.02, maximum=0.2):
    h = np.asarray(high, float); l = np.asarray(low, float); c = np.asarray(close, float)
    n = len(c)
    sar = np.full(n, np.nan); trend = np.full(n, False)
    if n < 3: return pd.Series(sar), pd.Series(trend)
    trend[1] = True if c[1] > c[0] else False
    if trend[1]:
        ep = max(h[0], h[1]); sar[1] = min(l[0], l[1])
    else:
        ep = min(l[0], l[1]); sar[1] = max(h[0], h[1])
    af = start
    for i in range(2, n):
        prev_sar = sar[i-1]; prev_trend = trend[i-1]
        tentative = prev_sar + af * (ep - prev_sar)
        if prev_trend:
            s = min(tentative, min(l[i-1], l[i-2]))
            if h[i] > ep:
                ep = h[i]; af = min(af + inc, maximum)
            if l[i] < s:
                trend[i] = False; sar[i] = ep; ep = l[i]; af = start
            else:
                trend[i] = True; sar[i] = s
        else:
            s = max(tentative, max(h[i-1], h[i-2]))
            if l[i] < ep:
                ep = l[i]; af = min(af + inc, maximum)
            if h[i] > s:
                trend[i] = True; sar[i] = ep; ep = h[i]; af = start
            else:
                trend[i] = False; sar[i] = s
    return pd.Series(sar), pd.Series(trend)

def current_positions_map():
    res = {}
    for p in mt5.positions_get(symbol=SYMBOL) or []:
        res[int(p.ticket)] = float(p.volume)
    return res

def send_market_buy(volume):
    sym = mt5.symbol_info(SYMBOL); tick = mt5.symbol_info_tick(SYMBOL)
    vol = round_vol(volume, sym.volume_step, sym.volume_min)
    price = round_price(tick.ask, sym.point)
    req = {
        "action": mt5.TRADE_ACTION_DEAL,
        "symbol": SYMBOL,
        "volume": vol,
        "type": mt5.ORDER_TYPE_BUY,
        "price": float(price),
        "deviation": DEVIATION,
        "type_time": mt5.ORDER_TIME_GTC,
        "type_filling": mt5.ORDER_FILLING_IOC
    }
    res = mt5.order_send(req)
    log("BUY SEND", res, mt5.last_error())
    time.sleep(0.05)
    return res

def close_volume_by_ticket(ticket, volume):
    positions = {int(p.ticket): p for p in (mt5.positions_get(symbol=SYMBOL) or [])}
    p = positions.get(int(ticket))
    if p is None:
        log("close_volume_by_ticket: ticket not found", ticket); return None
    sym = mt5.symbol_info(SYMBOL); tick = mt5.symbol_info_tick(SYMBOL)
    to_close = min(float(p.volume), float(volume))
    to_close = round_vol(to_close, sym.volume_step, sym.volume_min)
    price = round_price(tick.bid if p.type == 0 else tick.ask, sym.point)
    req = {
        "action": mt5.TRADE_ACTION_DEAL,
        "symbol": SYMBOL,
        "volume": to_close,
        "type": mt5.ORDER_TYPE_SELL if p.type == 0 else mt5.ORDER_TYPE_BUY,
        "position": int(p.ticket),
        "price": float(price),
        "deviation": DEVIATION,
        "type_time": mt5.ORDER_TIME_GTC,
        "type_filling": mt5.ORDER_FILLING_IOC
    }
    res = mt5.order_send(req)
    log("CLOSE SEND ticket", ticket, "vol", to_close, res, mt5.last_error())
    time.sleep(0.05)
    return res

def close_amount_across(tickets, amount):
    remaining = amount
    for t in tickets:
        if remaining <= 0: break
        positions = {int(p.ticket): p for p in (mt5.positions_get(symbol=SYMBOL) or [])}
        p = positions.get(int(t))
        if p is None: continue
        avail = float(p.volume)
        if avail <= 0: continue
        take = min(avail, remaining)
        close_volume_by_ticket(t, take)
        remaining -= take

def tracked_unrealized_profit(tracked):
    total = 0.0
    positions = {int(p.ticket): p for p in (mt5.positions_get(symbol=SYMBOL) or [])}
    for t in tracked:
        p = positions.get(int(t))
        if p is not None:
            total += float(p.profit)
    return total

def tracked_total_volume(tracked):
    total = 0.0
    positions = {int(p.ticket): p for p in (mt5.positions_get(symbol=SYMBOL) or [])}
    for t in tracked:
        p = positions.get(int(t))
        if p is not None:
            total += float(p.volume)
    return total

sym = init()
in_trade = False
tracked_tickets = []

while True:
    try:
        df = get_bars(N_BARS)
        if df is None:
            time.sleep(SLEEP); continue
        st_series, _ = supertrend(df, ATR_PERIOD, MULTIPLIER)
        if len(st_series) < 2:
            time.sleep(SLEEP); continue
        prev_close = float(df['close'].iloc[-2]); prev_st = float(st_series[-2])
        latest_close = float(df['close'].iloc[-1]); latest_st = float(st_series[-1])
        point = sym.point
        entry = (prev_close <= prev_st) and (latest_close > latest_st) and ((latest_close - latest_st) >= LEVEL_ONE * point)
        sar_series, _ = parabolic_sar(df['high'], df['low'], df['close'])
        latest_sar = sar_series.iloc[-1]
        latest_high = float(df['high'].iloc[-1])
        sar_above_bar = (not np.isnan(latest_sar)) and (float(latest_sar) > latest_high)
        if (not in_trade) and entry:
            before = current_positions_map()
            res = send_market_buy(LOT)
            after = current_positions_map()
            new_tickets = [t for t in after.keys() if t not in before.keys()]
            if new_tickets:
                tracked_tickets = new_tickets.copy()
                in_trade = True
                log("Entered trade, tickets:", tracked_tickets, "volume_total:", tracked_total_volume(tracked_tickets))
            else:
                # maybe the position merged into existing ticket; find delta by volume
                before_vol = sum(before.values())
                after_vol = sum(after.values())
                if after_vol - before_vol >= 0.0000001:
                    # assign all current tickets (best effort)
                    tracked_tickets = list(after.keys())
                    in_trade = True
                    log("Entered trade (no new ticket identified). tracked:", tracked_tickets, "vol:", after_vol)
                else:
                    log("Buy sent but no position detected")
        if in_trade:
            profit = tracked_unrealized_profit(tracked_tickets)
            vol = tracked_total_volume(tracked_tickets)
            log("STATUS profit:", round(profit,2), "tracked_vol:", vol, "tickets:", tracked_tickets)
            if profit >= 500.0 and vol >= 1.0:
                log("Profit threshold reached, closing 1 lot")
                close_amount_across(tracked_tickets, 1.0)
                time.sleep(0.05)
                vol = tracked_total_volume(tracked_tickets)
                if vol <= 0.0000001:
                    in_trade = False; tracked_tickets = []; log("All closed after profit-close")
            else:
                if sar_above_bar and vol > 0.0:
                    log("SAR above bar detected, closing remaining", vol, "lots")
                    close_amount_across(tracked_tickets, vol)
                    time.sleep(0.05)
                    in_trade = False; tracked_tickets = []; log("All closed on SAR")
        time.sleep(SLEEP)
    except KeyboardInterrupt:
        log("Stopping"); mt5.shutdown(); break
    except Exception as e:
        log("ERROR", e)
        time.sleep(0.5)
