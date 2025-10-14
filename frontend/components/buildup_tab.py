"""
Buildup Tab Component

This module contains the UI logic for the Buildup (Rise in OI) tab in the DATA mode.
It displays long buildup (RIOIRIP) and short buildup (RIOISIP) data.
"""

import streamlit as st
import pandas as pd
from datetime import datetime
from zoneinfo import ZoneInfo

# Timezone
IST = ZoneInfo("Asia/Kolkata")


def render_buildup_tab(cached_fetch_rise_in_oi):
    """
    Render the Buildup tab showing Rise in Open Interest data (Long and Short buildup).

    Args:
        cached_fetch_rise_in_oi: Function to fetch rise in OI data
    """
    st.subheader("📈 Buildup Analysis")

    col1 = st.columns(1)[0]
    with col1:
        refresh_oi = st.button("🔄 Refresh OI Data", type="primary", key="refresh_oi")

    need_fetch_oi = (
        refresh_oi
        or "df_rip" not in st.session_state
        or "df_sip" not in st.session_state
    )

    if need_fetch_oi:
        if refresh_oi:
            # Clear the cached function so next call re-fetches
            try:
                cached_fetch_rise_in_oi.clear()
            except Exception:
                pass

        with st.spinner("📡 Fetching Rise in OI data..."):
            oi_data = cached_fetch_rise_in_oi()

            if oi_data:
                df_rip = pd.DataFrame(oi_data["RIOIRIP"])
                df_sip = pd.DataFrame(oi_data["RIOISIP"])

                st.session_state["df_rip"] = df_rip
                st.session_state["df_sip"] = df_sip
                st.session_state["last_refresh_oi"] = datetime.now()
            else:
                df_rip, df_sip = pd.DataFrame(), pd.DataFrame()
    else:
        df_rip = st.session_state.get("df_rip", pd.DataFrame())
        df_sip = st.session_state.get("df_sip", pd.DataFrame())

    col_rip, col_sip = st.columns(2)

    with col_rip:
        st.markdown("### 📊 Long Buildup")
        if not df_rip.empty:
            st.metric("Total Symbols", len(df_rip))
            st.dataframe(df_rip, use_container_width=True, hide_index=True)
            csv_bytes = df_rip.to_csv(index=False).encode("utf-8")
            st.download_button(
                "📥 Download RIP Data (CSV)",
                data=csv_bytes,
                file_name=f"rise_in_oi_rip_{datetime.now(IST).strftime('%Y%m%d_%H%M%S')}.csv",
                mime="text/csv",
            )
        else:
            st.info("📊 No Long buildup data found at this time.")

    with col_sip:
        st.markdown("### 📉 Short Buildup")
        if not df_sip.empty:
            st.metric("Total Symbols", len(df_sip))
            st.dataframe(df_sip, use_container_width=True, hide_index=True)
            csv_bytes = df_sip.to_csv(index=False).encode("utf-8")
            st.download_button(
                "📥 Download SIP Data (CSV)",
                data=csv_bytes,
                file_name=f"rise_in_oi_sip_{datetime.now(IST).strftime('%Y%m%d_%H%M%S')}.csv",
                mime="text/csv",
            )
        else:
            st.info("📉 No Short Buildup data found at this time.")
