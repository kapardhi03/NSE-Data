"""
AGMs Tab Component

This module contains the UI logic for the AGMs tab in the DATA mode.
It displays upcoming AGM events for large cap stocks that also have dividends.
"""

import streamlit as st
import pandas as pd
from datetime import datetime
from zoneinfo import ZoneInfo

# Timezone
IST = ZoneInfo("Asia/Kolkata")


def render_agms_tab(cached_load_symbol_sets, cached_fetch_dividends, cached_fetch_agms):
    """
    Render the AGMs tab showing upcoming AGM events for large cap stocks with dividends.

    Args:
        cached_load_symbol_sets: Function to load symbol sets (large caps and candidates)
        cached_fetch_dividends: Function to fetch dividend data
        cached_fetch_agms: Function to fetch AGM data
    """
    st.subheader("🏛️ AGMs — Large Caps WITH Dividends")

    days_ahead = st.slider("📅 Days ahead", min_value=1, max_value=120, value=90, step=7, key="agm_days")
    st.caption(f"📊 AGMs from companies that also have dividends in the next **{days_ahead}** days")

    with st.spinner("📡 Fetching AGM and dividend data..."):
        large_syms, _ = cached_load_symbol_sets()
        large_set = set(large_syms)

        divs = cached_fetch_dividends(days_ahead=days_ahead)
        agms = cached_fetch_agms(days_ahead=days_ahead)

    div_syms = {r.get("symbol") for r in (divs or []) if isinstance(r, dict) and r.get("symbol") in large_set}
    agm_filtered = [r for r in (agms or []) if isinstance(r, dict) and r.get("symbol") in div_syms]

    # Display metrics
    sym_set = sorted({r.get("symbol") for r in agm_filtered if r.get("symbol")})
    col1, col2 = st.columns(2)
    with col1:
        st.metric("🏢 Companies", len(sym_set))
    with col2:
        st.metric("📋 AGM Events", len(agm_filtered))

    if sym_set:
        st.code(", ".join(sym_set), language="text")

        df_agm = pd.DataFrame(agm_filtered)
        if not df_agm.empty:
            if "exDate" in df_agm.columns:
                df_agm["exDate_dt"] = pd.to_datetime(df_agm["exDate"], errors="coerce", dayfirst=True)
                df_agm = df_agm.sort_values(["exDate_dt", "symbol"], na_position="last")
                df_agm = df_agm.drop(columns=["exDate_dt"])

            st.dataframe(df_agm, use_container_width=True, hide_index=True, height=400)

            # Download
            csv_bytes = df_agm.to_csv(index=False).encode("utf-8")
            st.download_button(
                "📥 Download AGM Data (CSV)",
                data=csv_bytes,
                file_name=f"agms_with_dividends_large_{datetime.now(IST).strftime('%Y%m%d_%H%M%S')}.csv",
                mime="text/csv",
            )
    else:
        st.info("📊 No AGMs found for companies with upcoming dividends.")
