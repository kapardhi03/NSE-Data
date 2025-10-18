#!/usr/bin/env python3
"""
Background script to update fundamentals cache with rate limiting.

This script fetches stock data slowly with proper delays to avoid NSE IP blocking.
Run this periodically (e.g., every 30 minutes) as a cron job or scheduler.

Usage:
    python scripts/update_fundamentals_cache.py
    python scripts/update_fundamentals_cache.py --symbols TCS,INFY,RELIANCE
    python scripts/update_fundamentals_cache.py --dataset large_caps
"""

import sys
import os
import json
import time
import argparse
from datetime import datetime
from pathlib import Path

# Add parent directory to path
sys.path.insert(0, str(Path(__file__).parent.parent))

from data_service_v2 import load_symbol_sets, _client, safe_float, safe_str
from fundamentals_cache import save_fundamentals_cache, load_fundamentals_cache

# Rate limiting configuration (critical to avoid NSE blocks!)
DELAY_BETWEEN_SYMBOLS = 0.5  # 500ms between symbols
DELAY_BETWEEN_API_CALLS = 0.3  # 300ms between API calls for same symbol
BATCH_SIZE = 50  # Process in batches to save intermediate results


def fetch_symbol_data_throttled(symbol: str) -> dict:
    """
    Fetch data for a single symbol with proper rate limiting.
    Returns dict with fundamental data or empty dict on error.
    """
    client = _client()

    try:
        print(f"  Fetching {symbol}...", end=" ", flush=True)

        # Fetch equity_info with delay
        time.sleep(DELAY_BETWEEN_API_CALLS)
        try:
            equity_info = client.equity_info(symbol) or {}
        except Exception as e:
            print(f"equity_info error: {e}")
            equity_info = {}

        # Fetch price_info with delay
        time.sleep(DELAY_BETWEEN_API_CALLS)
        try:
            price_info = client.price_info(symbol) or {}
        except Exception as e:
            print(f"price_info error: {e}")
            price_info = {}

        # Extract data
        mcap = equity_info.get("MarketCap")
        pe_val = safe_float(equity_info.get("PE"))
        sector = safe_str(equity_info.get("Sector"))

        cmp = safe_float(
            price_info.get("data", {}).get("priceInfo", {}).get("lastPrice")
            or price_info.get("LastTradedPrice")
            or price_info.get("lastPrice")
        )

        _52wh = safe_float(
            price_info.get("priceInfo", {}).get("weekHighLow", {}).get("max")
            or price_info.get("52WeekHigh")
        )
        _52wl = safe_float(
            price_info.get("priceInfo", {}).get("weekHighLow", {}).get("min")
            or price_info.get("52WeekLow")
        )

        VWAP = safe_float(price_info.get("VWAP"))

        totalTradedVolume = safe_float(
            equity_info.get("tradeData", {})
                       .get("marketDeptOrderBook", {})
                       .get("tradeInfo", {})
                       .get("totalTradedVolume")
        )

        pChange = safe_float(
            equity_info.get("priceInfo", {}).get("pChange")
            or price_info.get("PercentChange")
            or price_info.get("pChange")
        )

        _change_in_val = (cmp - _52wh)/_52wh * 100 if cmp and _52wh and _52wh != 0 else None

        # These are expensive - fetch only occasionally (skip for now)
        # In production, fetch these in a separate slower batch job
        prom_per = None
        public_per = None
        prom_pledge = None

        result = {
            "MarketCap": mcap,
            "CMP": cmp,
            "PE": pe_val,
            "Sector": sector,
            "52WH": _52wh,
            "52WL": _52wl,
            "VWAP": VWAP,
            "TradeVolume": totalTradedVolume,
            "Change%": pChange,
            "CValuation%": _change_in_val,
            "Public Holding %": public_per,
            "Promotor Holding %": prom_per,
            "Promotor Pledge %": prom_pledge,
        }

        print("✓")
        return result

    except Exception as e:
        print(f"✗ Error: {e}")
        return {}


def update_cache(symbols: list, incremental: bool = True):
    """
    Update fundamentals cache for given symbols.

    Args:
        symbols: List of stock symbols to update
        incremental: If True, save after each batch
    """
    print(f"\n{'='*60}")
    print(f"Starting cache update: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}")
    print(f"Symbols to process: {len(symbols)}")
    print(f"{'='*60}\n")

    # Load existing cache
    cache = load_fundamentals_cache()
    print(f"Loaded existing cache with {len(cache)} symbols\n")

    # Process in batches
    updated_count = 0
    error_count = 0

    for i in range(0, len(symbols), BATCH_SIZE):
        batch = symbols[i:i + BATCH_SIZE]
        batch_num = (i // BATCH_SIZE) + 1
        total_batches = (len(symbols) + BATCH_SIZE - 1) // BATCH_SIZE

        print(f"[Batch {batch_num}/{total_batches}] Processing {len(batch)} symbols...")

        for symbol in batch:
            # Rate limit between symbols
            if updated_count > 0:
                time.sleep(DELAY_BETWEEN_SYMBOLS)

            data = fetch_symbol_data_throttled(symbol)

            if data:
                cache[symbol] = data
                updated_count += 1
            else:
                error_count += 1

        # Save after each batch
        if incremental:
            save_fundamentals_cache(cache)
            print(f"  → Saved batch {batch_num} (Total: {len(cache)} symbols)\n")

    # Final save
    save_fundamentals_cache(cache)

    print(f"\n{'='*60}")
    print(f"Cache update completed: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}")
    print(f"Successfully updated: {updated_count}")
    print(f"Errors: {error_count}")
    print(f"Total cached symbols: {len(cache)}")
    print(f"{'='*60}\n")


def main():
    parser = argparse.ArgumentParser(description="Update fundamentals cache with rate limiting")
    parser.add_argument(
        "--symbols",
        type=str,
        help="Comma-separated list of symbols (e.g., TCS,INFY,RELIANCE)"
    )
    parser.add_argument(
        "--dataset",
        type=str,
        choices=["large_caps", "candidates", "both"],
        default="large_caps",
        help="Dataset to update (default: large_caps)"
    )
    parser.add_argument(
        "--limit",
        type=int,
        help="Limit number of symbols to process (for testing)"
    )

    args = parser.parse_args()

    # Determine symbols to process
    if args.symbols:
        symbols = [s.strip() for s in args.symbols.split(",")]
    else:
        large_syms, cand_syms = load_symbol_sets()

        if args.dataset == "large_caps":
            symbols = large_syms
        elif args.dataset == "candidates":
            symbols = cand_syms
        else:  # both
            symbols = list(set(large_syms + cand_syms))

    # Apply limit if specified
    if args.limit:
        symbols = symbols[:args.limit]

    # Run update
    update_cache(symbols, incremental=True)


if __name__ == "__main__":
    main()
