# cache_loaders.py
import os
import json
import logging
import streamlit as st
import pandas as pd
from typing import Sequence, Tuple, Optional
from pathlib import Path

from data_service_v2 import (
    load_symbol_sets,
    load_mcap_cache,
    fetch_rows,
    fetch_dividends_from_today,
    fetch_agms_from_today,
)
from frontend.config import (
    SEVERITY_CACHE_PATH,
    CACHE_TTL_SYMBOL_SETS,
    CACHE_TTL_MCAP,
    CACHE_TTL_FETCH_ROWS,
    CACHE_TTL_DIVIDENDS,
    CACHE_TTL_AGMS,
    CACHE_TTL_RISE_IN_OI,
    CACHE_TTL_DERIVATIVES,
)

logger = logging.getLogger(__name__)


def load_severity_snapshot():
    """Read HIGH/MEDIUM/LOW severity symbols from cache/poc_cache.json"""
    if SEVERITY_CACHE_PATH.exists():
        try:
            with open(SEVERITY_CACHE_PATH, "r") as f:
                return json.load(f)
        except Exception:
            return {"HIGH": {}, "MEDIUM": {}, "LOW": {}}
    return {"HIGH": {}, "MEDIUM": {}, "LOW": {}}


@st.cache_data(ttl=CACHE_TTL_SYMBOL_SETS, show_spinner=False)
def cached_load_symbol_sets():
    try:
        return load_symbol_sets()
    except Exception as e:
        logger.error(f"Error loading symbol sets: {e}")
        return [], []


@st.cache_data(ttl=CACHE_TTL_MCAP, show_spinner=False)
def cached_load_mcap_cache(cache_path: str):
    try:
        if os.path.exists(cache_path):
            return load_mcap_cache(cache_path)
        return None
    except Exception as e:
        logger.error(f"Error loading market cap cache: {e}")
        return None


@st.cache_data(ttl=CACHE_TTL_FETCH_ROWS, show_spinner=False)
def _cached_fetch_rows_impl(symbols_tuple: Tuple[str, ...],
                            mcap_cache: Optional[dict],
                            max_workers: int,
                            force_refresh: bool):
    symbols = list(symbols_tuple)
    try:
        return fetch_rows(symbols, mcap_cache=mcap_cache, max_workers=max_workers,
                          timeout_per=30, force_refresh=force_refresh)
    except Exception as e:
        logger.error(f"Error in _cached_fetch_rows_impl: {e}")
        return pd.DataFrame()


def cached_fetch_rows(symbols: Sequence[str],
                      mcap_cache: Optional[dict] = None,
                      max_workers: int = 4,
                      force_refresh: bool = False):
    if symbols is None:
        symbols = []
    syms = [s for s in symbols if isinstance(s, str) and s.strip()]
    return _cached_fetch_rows_impl(tuple(syms), mcap_cache, max_workers, force_refresh)


@st.cache_data(ttl=CACHE_TTL_DIVIDENDS, show_spinner=False)
def cached_fetch_dividends(days_ahead: int = 90):
    try:
        return fetch_dividends_from_today(days_ahead=days_ahead)
    except Exception as e:
        logger.error(f"Error fetching dividends: {e}")
        return []


@st.cache_data(ttl=CACHE_TTL_AGMS, show_spinner=False)
def cached_fetch_agms(days_ahead: int = 90):
    try:
        return fetch_agms_from_today(days_ahead=days_ahead)
    except Exception as e:
        logger.error(f"Error fetching AGMs: {e}")
        return []


@st.cache_resource
def get_nse_client():
    from NseUtility import NseUtils
    return NseUtils()


@st.cache_data(ttl=CACHE_TTL_RISE_IN_OI, show_spinner=False)
def cached_fetch_rise_in_oi():
    try:
        w = get_nse_client()
        data = w.get_oi_spurts()  # returns dict of lists
        if not data:
            return {"RIOIRIP": [], "RIOISIP": []}
        def dedupe(symbols):
            seen = set(); out=[]
            for sym in (symbols or []):
                if sym and sym not in seen:
                    seen.add(sym); out.append(sym)
            return out
        return {"RIOIRIP": dedupe(data.get("RIOIRIP", [])), "RIOISIP": dedupe(data.get("RIOISIP", []))}
    except Exception as e:
        logger.error(f"Error fetching Rise in OI: {e}")
        return {"RIOIRIP": [], "RIOISIP": []}


@st.cache_data(ttl=CACHE_TTL_DERIVATIVES, show_spinner=False)
def cached_fetch_derivatives_not_in_equities(top_n: int = 10):
    """
    Get the top N most active derivatives which are not in the top 10 most active equities by volume.
    Uses the same pattern as cached_fetch_rise_in_oi.
    """
    try:
        client = get_nse_client()

        # Get top 10 most active equity stocks by volume
        top_equities = client.most_active_equity_stocks_by_volume()
        if not isinstance(top_equities, list):
            print("Failed to get equity stocks, got: %s", type(top_equities))
            top_equities = []

        # Get most active underlying derivatives (all of them, sorted by total turnover)
        all_derivatives = client.most_active_underlying(sort_by="totalTurnover", descending=True)
        if not isinstance(all_derivatives, list):
            print("Failed to get derivatives, got: %s", type(all_derivatives))
            all_derivatives = []

        # Convert to sets for efficient lookup, normalize to uppercase
        equity_set = {symbol.upper().strip() for symbol in top_equities[:10] if symbol}

        # Filter derivatives to exclude those in top 10 equities
        filtered_derivatives = []
        for symbol in all_derivatives:
            if symbol and symbol.upper().strip() not in equity_set:
                filtered_derivatives.append(symbol)

        # Return top N derivatives not in equities
        result = filtered_derivatives[:top_n]

        print(f"Top 10 equities: {top_equities[:10]}")
        print(f"Found {len(filtered_derivatives)} derivatives not in top equities")
        print(f"Returning top {top_n}: {result}")

        return result

    except Exception as e:
        logger.error(f"Error getting top derivatives not in equities: {e}")
        return []
