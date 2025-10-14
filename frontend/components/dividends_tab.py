"""
Dividends Tab Component

This module contains the UI logic for the Dividends tab in the DATA mode.
It displays upcoming dividend events for large cap stocks.
"""

import streamlit as st
import pandas as pd
from datetime import datetime
from zoneinfo import ZoneInfo

# Timezone
IST = ZoneInfo("Asia/Kolkata")


def render_dividends_tab(cached_load_symbol_sets, cached_fetch_dividends):
    """
    Render the Dividends tab showing upcoming dividend events for large cap stocks.

    Args:
        cached_load_symbol_sets: Function to load symbol sets (large caps and candidates)
        cached_fetch_dividends: Function to fetch dividend data
    """
    st.subheader("💰 Dividends — Large Caps")

    days_ahead = st.slider("📅 Days ahead", min_value=1, max_value=120, value=90, step=7)
    st.caption(f"📊 Corporate actions from **{datetime.now(IST).strftime('%d-%m-%Y')}** to next **{days_ahead}** days")

    with st.spinner("📡 Fetching dividend data..."):
        large_syms, _ = cached_load_symbol_sets()
        large_set = set(large_syms)
        divs = cached_fetch_dividends(days_ahead=days_ahead)

    # Filter to large caps
    divs_large = [r for r in (divs or []) if isinstance(r, dict) and r.get("symbol") in large_set]

    # Display metrics
    sym_set = sorted({r.get("symbol") for r in divs_large if r.get("symbol")})
    col1, col2 = st.columns(2)
    with col1:
        st.metric("🏢 Companies", len(sym_set))
    with col2:
        st.metric("📋 Total Events", len(divs_large))

    if sym_set:
        df_div = pd.DataFrame(divs_large)
        if not df_div.empty:
            if "exDate" in df_div.columns:
                df_div["exDate_dt"] = pd.to_datetime(df_div["exDate"], errors="coerce", dayfirst=True)
                df_div = df_div.sort_values(["exDate_dt", "symbol"], na_position="last")
                df_div = df_div.drop(columns=["exDate_dt"])

            st.dataframe(df_div, use_container_width=True, hide_index=True, height=400)

            # Download
            csv_bytes = df_div.to_csv(index=False).encode("utf-8")
            st.download_button(
                "📥 Download Dividend Data (CSV)",
                data=csv_bytes,
                file_name=f"dividends_large_{datetime.now(IST).strftime('%Y%m%d_%H%M%S')}.csv",
                mime="text/csv",
            )
    else:
        st.info("📊 No dividend events found for the selected period.")
