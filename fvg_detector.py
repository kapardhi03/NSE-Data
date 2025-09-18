"""
Volumetric Fair Value Gap (Bullish) Detector
Author: ChatGPT (POC)

Drop-in script to run nightly after your screener/ohlcv update.
- Reads symbols from market_caps_large.json (or other JSON format)
- Loads per-symbol OHLCV from CSV or Parquet in a directory
- Computes derived metrics (ATR, EMA, rolling vol)
- Detects bullish 3-bar FVGs, requires prior downtrend, reversal (EMA+vol spike), retest and bullish reaction
- Marks post-FVG retest candles with entry price/stop/tp
- Parallel processing across symbols

Outputs: results CSV/Parquet with one row per discovered post-FVG entry across universe.

Usage example:
    python fvg_detector.py --symbols market_caps_large.json --ohlcv-dir /data/ohlcv --out out/fvg_entries.parquet

Tune parameters in the Params dataclass or via CLI args.
"""

from __future__ import annotations
import argparse
import json
from dataclasses import dataclass
from pathlib import Path
from typing import List, Optional, Dict, Any
import pandas as pd
import numpy as np
import math
import logging
from concurrent.futures import ProcessPoolExecutor, as_completed

logging.basicConfig(level=logging.INFO, format='%(asctime)s %(levelname)s %(message)s')
logger = logging.getLogger("fvg_detector")

# -----------------------------
# Parameters
# -----------------------------

@dataclass
class Params:
    lookback_window: int = 30
    down_pct_threshold: float = 10.0  # percent decline required to qualify prior downtrend
    ema_period: int = 20
    vol_mult_reversal: float = 1.5
    retest_max_bars: int = 30
    reaction_bars: int = 5
    reaction_min_move_pct: float = 0.5
    atr_period: int = 14
    vol_ma_windows: tuple = (20, 50)
    min_fvg_atr_ratio: float = 0.2  # min FVG size = min_fvg_atr_ratio * ATR
    require_retest_close_inside: bool = False  # if True, require close inside FVG to mark retest
    skip_very_low_volume: bool = True
    min_avg_volume: float = 1000  # skip symbols with avg volume < this (set to 0 to disable)

# -----------------------------
# Utilities: load symbols / OHLCV
# -----------------------------


def load_symbols_from_file(path: str) -> List[str]:
    """Load symbols robustly from a JSON file (dict, list-of-strings, list-of-(sym,cap))."""
    p = Path(path)
    if not p.exists():
        logger.warning(f"Symbols file not found: {path}")
        return []
    with open(p, "r") as f:
        obj = json.load(f)
    if isinstance(obj, dict):
        syms = list(obj.keys())
    elif isinstance(obj, list):
        syms = []
        for v in obj:
            if isinstance(v, (list, tuple)) and len(v) >= 1:
                syms.append(v[0])
            else:
                syms.append(v)
    else:
        raise ValueError(f"Unsupported JSON format in {path}")
    return [str(s).strip() for s in syms if s is not None and str(s).strip() != ""]


def load_ohlcv_for_symbol(symbol: str, ohlcv_dir: Path) -> Optional[pd.DataFrame]:
    """Load OHLCV for a symbol. Supports parquet or csv files named SYMBOL.parquet/.parq/.csv
    Returns DataFrame sorted ascending by datetime with columns datetime,open,high,low,close,volume
    """
    candidates = [f"{symbol}.parquet", f"{symbol}.parq", f"{symbol}.csv", f"{symbol}.pkl"]
    for fn in candidates:
        p = ohlcv_dir / fn
        if p.exists():
            try:
                if p.suffix.lower() in {'.parquet', '.parq'}:
                    df = pd.read_parquet(p)
                elif p.suffix.lower() == '.csv':
                    df = pd.read_csv(p)
                else:
                    df = pd.read_pickle(p)
            except Exception as e:
                logger.exception(f"Failed reading {p}: {e}")
                return None
            # Ensure required columns
            cols = set(c.lower() for c in df.columns)
            rename = {}
            for c in ['datetime','date','timestamp']:
                if c in cols and 'datetime' not in df.columns:
                    rename[c] = 'datetime'
                    break
            for col in list(df.columns):
                lower = col.lower()
                if lower in ('open','high','low','close','volume') and lower != col:
                    rename[col] = lower
            if rename:
                df = df.rename(columns=rename)

            required = {'datetime','open','high','low','close','volume'}
            if not required.issubset(set(df.columns)):
                logger.warning(f"File {p} missing required OHLCV columns. Found: {df.columns.tolist()}")
                return None
            # ensure datetime type
            df['datetime'] = pd.to_datetime(df['datetime'])
            df = df.sort_values('datetime').reset_index(drop=True)
            # drop rows with na close
            df = df.dropna(subset=['close']).reset_index(drop=True)
            return df
    return None

# -----------------------------
# Derived indicators
# -----------------------------

def add_derived(df: pd.DataFrame, params: Params) -> pd.DataFrame:
    df = df.copy()
    # True Range and ATR
    high = df['high']; low = df['low']; close = df['close']
    tr1 = (high - low).abs()
    tr2 = (high - close.shift(1)).abs()
    tr3 = (low - close.shift(1)).abs()
    tr = pd.concat([tr1, tr2, tr3], axis=1).max(axis=1)
    df['TR'] = tr
    df['ATR'] = df['TR'].rolling(window=params.atr_period, min_periods=1).mean()

    # Rolling volumes
    for w in params.vol_ma_windows:
        df[f'vol_{w}'] = df['volume'].rolling(window=w, min_periods=1).mean()

    # EMAs
    df[f'EMA_{params.ema_period}'] = df['close'].ewm(span=params.ema_period, adjust=False).mean()

    # change percent
    df['Change%'] = df['close'].pct_change() * 100

    # volume spike flag example
    df['vol_spike'] = df['volume'] > (params.vol_mult_reversal * df.get('vol_20', df['volume'].rolling(window=20, min_periods=1).mean()))

    # rolling_high used for down pct detection
    df['rolling_high'] = df['high'].rolling(window=params.lookback_window, min_periods=1).max()
    df['down_pct_from_rolling_high'] = (df['rolling_high'] - df['low']) / df['rolling_high'] * 100

    return df

# -----------------------------
# FVG detection per symbol
# -----------------------------

def detect_post_fvgs_for_symbol(symbol: str, df: pd.DataFrame, params: Params) -> pd.DataFrame:
    """Return a DataFrame of detected post-FVG entries for this symbol (one row per entry)
    Columns include: ticker, datetime_retest, post_fvg_entry_price, post_fvg_stop, post_fvg_takeprofit, fvg_top, fvg_bottom, fvg_index, reversal_index
    """
    res_rows = []
    if df is None or df.shape[0] < max(10, params.lookback_window + 5):
        return pd.DataFrame()

    # optionally skip low-volume symbols
    if params.skip_very_low_volume and df['volume'].mean() < params.min_avg_volume:
        logger.info(f"Skipping {symbol} due to low avg volume {df['volume'].mean():.1f}")
        return pd.DataFrame()

    d = add_derived(df, params)
    n = len(d)

    i = 2
    while i < n:
        top_candidate = d.at[i-2, 'low']
        bottom_candidate = d.at[i, 'high']
        if not (pd.isna(top_candidate) or pd.isna(bottom_candidate)) and top_candidate > bottom_candidate:
            fvg_size = top_candidate - bottom_candidate
            atr_local = d.at[i, 'ATR'] if not pd.isna(d.at[i, 'ATR']) else d['ATR'].median()
            min_fvg = max(params.min_fvg_atr_ratio * atr_local, 0.0)
            if fvg_size >= min_fvg:
                # prior downtrend requirement
                start_look = max(0, i - params.lookback_window)
                max_down_pct_prior = d.loc[start_look:i, 'down_pct_from_rolling_high'].max()
                if max_down_pct_prior >= params.down_pct_threshold:
                    fvg_top = top_candidate
                    fvg_bottom = bottom_candidate
                    fvg_index = i
                    # Find reversal after i: close > EMA and vol spike > vol_mult_reversal * vol_mean
                    reversal_idx = None
                    for j in range(i+1, n):
                        ema = d.at[j, f'EMA_{params.ema_period}']
                        if pd.isna(ema):
                            continue
                        vol_mean = d.at[j, 'vol_20'] if 'vol_20' in d.columns else d['volume'].rolling(window=20, min_periods=1).mean().iloc[j]
                        if (d.at[j, 'close'] > ema) and (d.at[j, 'volume'] > params.vol_mult_reversal * vol_mean):
                            reversal_idx = j
                            break
                    if reversal_idx is not None:
                        # search for retest within retest_max_bars after reversal
                        end_retest_search = min(n, reversal_idx + params.retest_max_bars + 1)
                        retest_idx = None
                        for k in range(reversal_idx+1, end_retest_search):
                            lowk = d.at[k, 'low']; highk = d.at[k, 'high']; closek = d.at[k, 'close']
                            touched = (lowk <= fvg_top) and (highk >= fvg_bottom)
                            close_inside = (closek <= fvg_top) and (closek >= fvg_bottom)
                            if touched and ((not params.require_retest_close_inside) or (params.require_retest_close_inside and close_inside)):
                                retest_idx = k
                                break
                        if retest_idx is not None:
                            # check bullish reaction
                            end_reaction = min(n, retest_idx + params.reaction_bars + 1)
                            max_close_after = d.loc[retest_idx+1:end_reaction-1, 'close'].max() if (retest_idx+1 < end_reaction) else np.nan
                            if not pd.isna(max_close_after):
                                move_pct = (max_close_after - d.at[retest_idx, 'close']) / d.at[retest_idx, 'close'] * 100
                                if (move_pct >= params.reaction_min_move_pct) or (max_close_after >= fvg_top):
                                    entry_price = d.at[retest_idx, 'close']
                                    stop_price = fvg_bottom * 0.995
                                    risk = max(1e-6, entry_price - stop_price)
                                    tp_price = entry_price + 2 * risk
                                    row = dict(
                                        ticker=symbol,
                                        datetime_retest=d.at[retest_idx, 'datetime'],
                                        index_retest=retest_idx,
                                        entry_price=entry_price,
                                        stop_price=stop_price,
                                        tp_price=tp_price,
                                        fvg_top=fvg_top,
                                        fvg_bottom=fvg_bottom,
                                        fvg_index=fvg_index,
                                        reversal_index=reversal_idx,
                                        fvg_size=fvg_size,
                                        atr_at_fvg=atr_local,
                                    )
                                    res_rows.append(row)
                                    # move i forward to avoid overlapping detections
                                    i = retest_idx + 1
                                    continue
        i += 1

    if len(res_rows) == 0:
        return pd.DataFrame()
    out = pd.DataFrame(res_rows)
    return out

# -----------------------------
# Universe run
# -----------------------------

def process_symbol_worker(args: Dict[str, Any]) -> Optional[pd.DataFrame]:
    symbol = args['symbol']
    ohlcv_dir = Path(args['ohlcv_dir'])
    params = args['params']
    try:
        df = load_ohlcv_for_symbol(symbol, ohlcv_dir)
        if df is None:
            return None
        out = detect_post_fvgs_for_symbol(symbol, df, params)
        return out
    except Exception as e:
        logger.exception(f"Error processing {symbol}: {e}")
        return None


def run_on_universe(symbols: List[str], ohlcv_dir: Path, params: Params, workers: int = 4) -> pd.DataFrame:
    args_list = [{'symbol': s, 'ohlcv_dir': str(ohlcv_dir), 'params': params} for s in symbols]
    results = []
    with ProcessPoolExecutor(max_workers=workers) as ex:
        futures = {ex.submit(process_symbol_worker, arg): arg['symbol'] for arg in args_list}
        for fut in as_completed(futures):
            sym = futures[fut]
            try:
                res = fut.result()
                if isinstance(res, pd.DataFrame) and not res.empty:
                    results.append(res)
                    logger.info(f"Found {len(res)} entries for {sym}")
            except Exception as e:
                logger.exception(f"Worker failed for {sym}: {e}")
    if not results:
        return pd.DataFrame()
    all_df = pd.concat(results, ignore_index=True, sort=False)
    # sort by datetime_retest
    all_df = all_df.sort_values('datetime_retest').reset_index(drop=True)
    return all_df

# -----------------------------
# CLI
# -----------------------------

def parse_args():
    p = argparse.ArgumentParser()
    p.add_argument('--symbols', required=True, help='Path to symbols JSON (market_caps_large.json)')
    p.add_argument('--ohlcv-dir', required=True, help='Directory containing per-symbol OHLCV files (csv/parquet)')
    p.add_argument('--out', required=True, help='Output path (.csv or .parquet)')
    p.add_argument('--workers', type=int, default=6, help='Parallel workers')
    # optional overrides
    p.add_argument('--down-pct', type=float, help='Override down_pct_threshold')
    p.add_argument('--lookback', type=int, help='Override lookback_window')
    return p.parse_args()


def main():
    args = parse_args()
    symbols = load_symbols_from_file(args.symbols)
    logger.info(f"Loaded {len(symbols)} symbols from {args.symbols}")
    if args.down_pct:
        Params.down_pct_threshold = args.down_pct
    params = Params()
    if args.down_pct:
        params.down_pct_threshold = args.down_pct
    if args.lookback:
        params.lookback_window = args.lookback

    ohlcv_dir = Path(args.ohlcv_dir)
    out_path = Path(args.out)
    all_entries = run_on_universe(symbols, ohlcv_dir, params, workers=args.workers)
    if all_entries.empty:
        logger.info("No post-FVG entries found in universe.")
    else:
        logger.info(f"Total entries found: {len(all_entries)}")
        out_path.parent.mkdir(parents=True, exist_ok=True)
        if out_path.suffix.lower() in ('.parquet', '.parq'):
            all_entries.to_parquet(out_path, index=False)
        else:
            all_entries.to_csv(out_path, index=False)
        logger.info(f"Wrote results to {out_path}")

if __name__ == '__main__':
    main()
