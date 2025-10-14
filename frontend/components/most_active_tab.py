"""
Most Active Tab Component (MAE/MAD)

This module contains the UI logic for the Most Active Equities/Derivatives tab in the DATA mode.
It displays three columns: Most Active Equities (MAE), Most Active Derivatives (MAD),
and Derivatives not in Equities (D(-)M), with POC filtering.
"""

import streamlit as st
import pandas as pd
import numpy as np
from datetime import datetime
from zoneinfo import ZoneInfo
import logging

# Configure logging
logger = logging.getLogger(__name__)

# Timezone
IST = ZoneInfo("Asia/Kolkata")


def cached_fetch_most_active_equities(get_nse_client, top_n: int = 10):
    """
    Fetch most active equity stocks by volume.

    Args:
        get_nse_client: Function to get NSE client
        top_n: Number of top stocks to fetch

    Returns:
        List of symbol strings
    """
    try:
        client = get_nse_client()
        equities = client.most_active_equity_stocks_by_volume() or []
        equities = [s for s in equities if s][:top_n]
        return equities
    except Exception as e:
        logger.error(f"Error fetching most active equities: {e}")
        return []


def cached_fetch_most_active_derivatives(get_nse_client, top_n: int = 10):
    """
    Fetch most active derivatives by turnover.

    Args:
        get_nse_client: Function to get NSE client
        top_n: Number of top derivatives to fetch

    Returns:
        List of symbol strings
    """
    try:
        client = get_nse_client()
        derivatives = client.most_active_underlying(sort_by="totalTurnover", descending=True) or []
        derivatives = [s for s in derivatives if s][:top_n]
        return derivatives
    except Exception as e:
        logger.error(f"Error fetching most active derivatives: {e}")
        return []


def _find_poc_df():
    """
    Helper function to find POC dataframe from session state or globals.

    Returns:
        DataFrame or None
    """
    candidates = ["poc_df", "df_poc", "alerts_df", "df", "pocAlerts", "alerts"]
    for k in candidates:
        if k in st.session_state and isinstance(st.session_state[k], pd.DataFrame):
            return st.session_state[k]
    for k in candidates:
        val = globals().get(k)
        if isinstance(val, pd.DataFrame):
            return val
    return None


def _is_high_severity(val):
    """
    Determine if POC severity value is HIGH.

    Args:
        val: Severity value (string, int, or float)

    Returns:
        Boolean indicating if severity is HIGH
    """
    if pd.isna(val):
        return False
    if isinstance(val, (int, float, np.integer, np.floating)):
        return val >= 2  # adjust threshold if your system encodes differently
    sval = str(val).strip().lower()
    return any(x in sval for x in ("high", "h", "3", "critical"))


def highlight_symbol(val, high_set):
    """
    Apply styling to symbols with HIGH POC severity.

    Args:
        val: Symbol value
        high_set: Set of HIGH severity symbols

    Returns:
        CSS style string
    """
    try:
        sval = str(val).upper().strip()
    except Exception:
        return ""
    if sval in high_set:
        return "background-color: #008080; animation: blinkGreen 1s infinite;"
    return ""


def render_most_active_tab(
    get_nse_client,
    cached_fetch_most_active_equities_st,
    cached_fetch_most_active_derivatives_st,
    cached_fetch_derivatives_not_in_equities
):
    """
    Render the Most Active tab with three-column layout (MAE, MAD, D(-)M).

    Args:
        get_nse_client: Function to get NSE client
        cached_fetch_most_active_equities_st: Streamlit cached function for equities
        cached_fetch_most_active_derivatives_st: Streamlit cached function for derivatives
        cached_fetch_derivatives_not_in_equities: Cached function for filtered derivatives
    """
    st.subheader("🔄 Most Active: Equities & Derivatives (side-by-side)")

    # Controls row (global)
    col_ctrl_left, col_ctrl_mid, col_ctrl_right, col_ctrl_poc = st.columns([1, 1, 1, 1])
    with col_ctrl_left:
        top_n_equities = st.selectbox("📈 Equities: Number to show", [5, 10, 15, 20, 25], index=1, key="top_n_equities")
        refresh_equities = st.button("🔄 Refresh Equities", key="refresh_equities")
    with col_ctrl_mid:
        top_n_derivatives = st.selectbox("📉 Derivatives: Number to show", [5, 10, 15, 20, 25], index=1, key="top_n_derivatives")
        refresh_derivatives = st.button("🔄 Refresh Derivatives", key="refresh_derivatives_middle")
    with col_ctrl_right:
        top_n_deriv_not_in_eq = st.selectbox("📊 Derivatives (not in equities): Number to show", [5, 10, 15, 20, 25], index=1, key="top_n_deriv_not_in_eq")
        refresh_deriv_not_in_eq = st.button("🔄 Refresh Derivatives (not in equities)", key="refresh_deriv_not_in_eq")

    # -----------------------
    # Determine whether to fetch / use cache (equities)
    need_fetch_equities = (
        refresh_equities
        or "equities_data" not in st.session_state
        or st.session_state.get("equities_top_n") != top_n_equities
    )
    if need_fetch_equities:
        if refresh_equities:
            try:
                cached_fetch_most_active_equities_st.clear()
            except Exception:
                pass
        with st.spinner("📡 Fetching most active equities..."):
            equities_symbols = cached_fetch_most_active_equities_st(top_n=top_n_equities)
            st.session_state["equities_data"] = equities_symbols
            st.session_state["equities_top_n"] = top_n_equities
            st.session_state["last_equities_refresh"] = datetime.now()
    else:
        equities_symbols = st.session_state.get("equities_data", [])

    # (derivatives middle)
    need_fetch_derivatives_mid = (
        refresh_derivatives
        or "derivatives_data" not in st.session_state
        or st.session_state.get("derivatives_top_n") != top_n_derivatives
    )
    if need_fetch_derivatives_mid:
        if refresh_derivatives:
            try:
                cached_fetch_most_active_derivatives_st.clear()
            except Exception:
                pass
        with st.spinner("📡 Fetching most active derivatives..."):
            derivatives_symbols = cached_fetch_most_active_derivatives_st(top_n=top_n_derivatives)
            st.session_state["derivatives_data"] = derivatives_symbols
            st.session_state["derivatives_top_n"] = top_n_derivatives
            st.session_state["last_derivatives_refresh_mid"] = datetime.now()
    else:
        derivatives_symbols = st.session_state.get("derivatives_data", [])

    # (derivatives not in equities - right)
    need_fetch_deriv_not_in_eq = (
        refresh_deriv_not_in_eq
        or "deriv_not_in_eq_data" not in st.session_state
        or st.session_state.get("deriv_not_in_eq_top_n") != top_n_deriv_not_in_eq
    )
    if need_fetch_deriv_not_in_eq:
        if refresh_deriv_not_in_eq:
            try:
                cached_fetch_derivatives_not_in_equities.clear()
            except Exception:
                pass
        with st.spinner("📡 Fetching derivatives (not in equities)..."):
            deriv_not_in_eq_symbols = cached_fetch_derivatives_not_in_equities(top_n=top_n_deriv_not_in_eq)
            st.session_state["deriv_not_in_eq_data"] = deriv_not_in_eq_symbols
            st.session_state["deriv_not_in_eq_top_n"] = top_n_deriv_not_in_eq
            st.session_state["last_deriv_not_in_eq_refresh"] = datetime.now()
    else:
        deriv_not_in_eq_symbols = st.session_state.get("deriv_not_in_eq_data", [])

    # -----------------------
    # Display columns side-by-side (4 columns)

    sev = st.session_state.get("severity_snapshot", {"HIGH": {}, "MEDIUM": {}, "LOW": {}})
    _high_set = {str(k).upper().strip() for k in sev.get("HIGH", {}).keys()}

    # inject blinkGreen CSS
    st.markdown("""
    <style>
    @keyframes blinkGreen {
    0% { background-color: #008080; }
    50% { background-color: #008080; }
    100% { background-color: #008080; }
    }
    </style>
    """, unsafe_allow_html=True)

    col_left, col_mid, col_right, col_poc = st.columns([1.1, 1, 1, 1], gap="large")

    # Left - Most active Equities
    with col_left:
        st.subheader("📈 MAE")
        if not equities_symbols:
            st.warning("No equities data yet. Click 'Refresh Equities'.")
        else:
            if st.session_state.get("last_equities_refresh"):
                st.metric("🕒 Last Updated", st.session_state["last_equities_refresh"].strftime("%H:%M:%S"))

            df_eq = pd.DataFrame({"Symbol": equities_symbols})
            df_eq.index = range(1, len(df_eq) + 1)
            df_eq.index.name = "Rank"
            df_eq_styled = df_eq.style.map(lambda v: highlight_symbol(v, _high_set), subset=["Symbol"])
            st.dataframe(df_eq_styled, hide_index=False, height=260, width=300)
            st.caption("Top equity symbols by traded volume")
            st.code(", ".join(equities_symbols), language="text")

            try:
                timestamp = datetime.now(IST).strftime("%Y%m%d_%H%M%S")
            except Exception:
                timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
            csv_bytes = df_eq.to_csv(index=False).encode("utf-8")
            st.download_button("📄 Download Equities CSV", csv_bytes, file_name=f"most_active_equities_{top_n_equities}_{timestamp}.csv", mime="text/csv")

    # Middle - Most active Derivatives
    with col_mid:
        st.subheader("📉 MAD")
        if not derivatives_symbols:
            st.warning("No derivatives data yet. Click 'Refresh Derivatives'.")
        else:
            if st.session_state.get("last_derivatives_refresh_mid"):
                st.metric("🕒 Last Updated", st.session_state["last_derivatives_refresh_mid"].strftime("%H:%M:%S"))

            df_der = pd.DataFrame({"Symbol": derivatives_symbols})
            df_der.index = range(1, len(df_der) + 1)
            df_der.index.name = "Rank"
            df_der_styled = df_der.style.map(lambda v: highlight_symbol(v, _high_set), subset=["Symbol"])
            st.dataframe(df_der_styled, hide_index=False, height=260, width=300)
            st.caption("Most active underlying derivatives (by turnover)")
            st.code(", ".join(derivatives_symbols), language="text")

            try:
                timestamp = datetime.now(IST).strftime("%Y%m%d_%H%M%S")
            except Exception:
                timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
            csv_bytes = df_der.to_csv(index=False).encode("utf-8")
            st.download_button("📄 Download Derivatives CSV", csv_bytes, file_name=f"most_active_derivatives_{top_n_derivatives}_{timestamp}.csv", mime="text/csv")

    # Right - Most active derivatives NOT in top equities
    with col_right:
        st.subheader("📊 D(-)M")
        if not deriv_not_in_eq_symbols:
            st.warning("No data yet. Click 'Refresh Derivatives (not in equities)'.")
        else:
            if st.session_state.get("last_deriv_not_in_eq_refresh"):
                st.metric("🕒 Last Updated", st.session_state["last_deriv_not_in_eq_refresh"].strftime("%H:%M:%S"))

            df_der_not_eq = pd.DataFrame({"Symbol": deriv_not_in_eq_symbols})
            df_der_not_eq.index = range(1, len(df_der_not_eq) + 1)
            df_der_not_eq.index.name = "Rank"
            df_der_not_eq_styled = df_der_not_eq.style.map(lambda v: highlight_symbol(v, _high_set), subset=["Symbol"])
            st.dataframe(df_der_not_eq_styled, hide_index=False, height=260, width=300)

            st.caption("Derivatives filtered against top equities (top 10 by volume).")
            st.code(", ".join(deriv_not_in_eq_symbols), language="text")

            try:
                timestamp = datetime.now(IST).strftime("%Y%m%d_%H%M%S")
            except Exception:
                timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
            csv_bytes = df_der_not_eq.to_csv(index=False).encode("utf-8")
            st.download_button("📄 Download Filtered Derivatives CSV", csv_bytes, file_name=f"derivatives_not_in_equities_{top_n_deriv_not_in_eq}_{timestamp}.csv", mime="text/csv")

        # small spacer
        st.markdown(" ")

    with col_poc:
        st.subheader("📌 D(-)M ^ POC")
        if st.session_state.get("last_deriv_not_in_eq_refresh"):
                st.metric("🕒 Last Updated", st.session_state["last_deriv_not_in_eq_refresh"].strftime("%H:%M:%S"))

        poc_df = _find_poc_df()

        if poc_df is None:
            st.info("POC alerts dataframe not found in `st.session_state` or global scope — cannot show filtered POC table.")
            st.caption("Tip: upload a CSV above or set `st.session_state['poc_df']` from your data pipeline.")
        else:
            # detect symbol & severity columns heuristically
            lower_cols = {c.lower(): c for c in poc_df.columns}
            sym_candidates = ("symbol", "ticker", "underlying", "code")
            sev_candidates = ("poc_alert_severity", "pocseverity", "severity", "alert_severity", "poc_alert")

            sym_col = next((lower_cols[c] for c in sym_candidates if c in lower_cols), None)
            sev_col = next((lower_cols[c] for c in sev_candidates if c in lower_cols), None)

            # fuzzy fallback
            if sym_col is None:
                for c in poc_df.columns:
                    if any(k in c.lower() for k in ("sym", "tick", "code", "under")):
                        sym_col = c
                        break
            if sev_col is None:
                for c in poc_df.columns:
                    if any(k in c.lower() for k in ("poc", "sev", "alert")):
                        sev_col = c
                        break

            if not sym_col or not sev_col:
                st.warning("Couldn't detect symbol/severity columns in POC df. Available columns: " + ", ".join(poc_df.columns))
            else:
                # matching set (uppercase) and prepare working df
                deriv_set = {s.upper() for s in deriv_not_in_eq_symbols} if deriv_not_in_eq_symbols else set()
                poc_work = poc_df.copy()
                poc_work["_symbol_upper_for_match"] = poc_work[sym_col].astype(str).str.upper()

                try:
                    poc_work["_is_high"] = poc_work[sev_col].apply(_is_high_severity)
                except Exception:
                    poc_work["_is_high"] = poc_work[sev_col].astype(str).str.lower().str.contains("high|critical")

                filtered = poc_work[poc_work["_symbol_upper_for_match"].isin(deriv_set) & poc_work["_is_high"]].copy()

                if filtered.empty:
                    st.info("No 'Derivatives (not in equities)' symbols were found with High POC severity.")
                else:
                    # choose columns to display (symbol, severity, plus up to 4 extras)
                    display_cols = [sym_col, sev_col] + [
                        c for c in poc_work.columns
                        if c not in (sym_col, sev_col, "_symbol_upper_for_match", "_is_high")
                    ]
                    display_cols = ["Symbol"]

                    df_show = filtered[display_cols].reset_index(drop=True)

                    # set 1-based Rank index to match other tables
                    df_show.index = range(1, len(df_show) + 1)
                    df_show.index.name = "Rank"

                    # show table with same compact height and style
                    st.dataframe(df_show, hide_index=False, height=260, width=300)
                    st.code(", ".join(df_show[sym_col].astype(str).tolist()), language="text")

                    # timestamp fallback and download
                    try:
                        timestamp = datetime.now(IST).strftime('%Y%m%d_%H%M%S')
                    except Exception:
                        timestamp = datetime.now().strftime('%Y%m%d_%H%M%S')
                    csv_bytes = df_show.to_csv(index=False).encode("utf-8")
                    st.download_button(
                        "📄 Download Filtered High-POC CSV",
                        csv_bytes,
                        file_name=f"deriv_not_in_equities_high_poc_{len(df_show)}_{timestamp}.csv",
                        mime="text/csv",
                    )
