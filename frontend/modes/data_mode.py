"""
Data Mode Module

This module handles the DATA mode of the NSE Stock Analysis application.
It orchestrates all 6 tabs: Stocks, Dividends, AGMs, Buildup, MAE/MAD, and News.
"""

import io
import os
import streamlit as st
import pandas as pd
from pandas.api.types import CategoricalDtype
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo
import time
import logging
from typing import Optional
import requests
import plotly.graph_objects as go

# Import news tab renderer
from frontend.tabs import render_news_tab

# Logger
logger = logging.getLogger(__name__)

# Timezone
IST = ZoneInfo("Asia/Kolkata")


def render_data_mode(
    cached_load_symbol_sets,
    cached_load_mcap_cache,
    cached_fetch_rows,
    cached_fetch_dividends,
    cached_fetch_agms,
    cached_fetch_rise_in_oi,
    cached_fetch_derivatives_not_in_equities,
    get_nse_client
):
    """
    Render the DATA mode with all 6 tabs.

    This function orchestrates the complete DATA mode interface including:
    - Stocks tab with filtering and sorting
    - Dividends tab for corporate actions
    - AGMs tab for annual general meetings
    - Buildup tab for OI analysis
    - MAE/MAD tab for most active equities and derivatives
    - News tab (commented out section)

    Args:
        cached_load_symbol_sets: Function to load symbol sets
        cached_load_mcap_cache: Function to load market cap cache
        cached_fetch_rows: Function to fetch stock data rows
        cached_fetch_dividends: Function to fetch dividend data
        cached_fetch_agms: Function to fetch AGM data
        cached_fetch_rise_in_oi: Function to fetch rise in OI data
        cached_fetch_derivatives_not_in_equities: Function to fetch filtered derivatives
        get_nse_client: Function to get NSE client instance
    """

    # Tabs
    tabs = st.tabs(["📊 Stocks", "💰 Dividends", "🏛️ AGMs", "📈 Buildup", "🔄 MAE/MAD", "📰 News", "💼 Deals"])

    # ============== TAB 1: Stocks ==============
    with tabs[0]:
        # Controls
        col1, col2, col3 = st.columns([2, 1, 1])

        with col1:
            dataset = st.selectbox(
                "📈 Dataset",
                ["Large Caps", "Candidates"],
                index=0,
                help="Select the stock universe to analyze"
            )

        with col2:
            refresh = st.button("🔄 Refresh Data", type="primary")

        with col3:
            auto_refresh = st.checkbox("🔄 Auto-refresh (5min)", value=False)

        # Load symbols with caching
        with st.spinner("🔍 Loading symbols..."):
            large_syms, cand_syms = cached_load_symbol_sets()

        symbols = large_syms if dataset == "Large Caps" else cand_syms

        # Display metrics
        col1, col2 = st.columns(2)
        with col1:
            st.metric("📊 Total Symbols", len(symbols))
        with col2:
            st.metric("🏢 Universe", dataset)

        # Determine if we need to fetch data
        need_fetch = (
            refresh or
            "df" not in st.session_state or
            st.session_state.get("last_dataset") != dataset or
            (auto_refresh and (
                st.session_state.last_refresh is None or
                (datetime.now() - (st.session_state.last_refresh or datetime.min)).seconds > 300
            ))
        )

        if need_fetch and symbols:
            # Progress bar for better UX
            progress_bar = st.progress(0)
            status_text = st.empty()

            try:
                status_text.text("📡 Loading market cap cache...")
                progress_bar.progress(20)

                cache_path = "market_caps_large.json" if dataset == "Large Caps" else "market_caps_candidates.json"
                mcap_cache = cached_load_mcap_cache(cache_path)

                status_text.text("🚀 Fetching live stock data...")
                progress_bar.progress(40)

                # Use fewer workers for stability in cloud deployment
                df = cached_fetch_rows(
                    symbols,
                    mcap_cache=mcap_cache,
                    max_workers=6,  # Reduced for better stability
                    force_refresh=refresh
                )

                progress_bar.progress(80)
                status_text.text("✅ Processing data...")

                if isinstance(df, pd.DataFrame) and not df.empty:
                    st.session_state["df"] = df
                    st.session_state["last_dataset"] = dataset
                    st.session_state.last_refresh = datetime.now()

                progress_bar.progress(100)
                status_text.text("✅ Data loaded successfully!")
                time.sleep(1)
                status_text.empty()
                progress_bar.empty()

            except Exception as e:
                progress_bar.empty()
                status_text.empty()
                logger.error(f"Error in data fetch: {e}")
                st.error(f"❌ Failed to fetch data: {str(e)}")
                st.info("💡 Try refreshing the page or check your internet connection.")

        # Display data
        df = st.session_state.get("df", pd.DataFrame())

        if (not isinstance(df, pd.DataFrame) or df.empty) and symbols:
            st.warning("📊 No data available yet. Click 'Refresh Data' to load stock information.")
            st.stop()
        elif (not isinstance(df, pd.DataFrame) or df.empty):
            st.error("❌ No symbols found for the selected dataset.")
            st.stop()

        # Process dataframe
        df = df.copy()
        df["Sector"] = (
            df.get("Sector", "")
            .astype(str)
            .str.strip()
            .replace({"None": "Unknown", "nan": "Unknown"})
        )

        # 🔹 Screener data status
        df["Screener ✅"] = df.get("eps").apply(lambda x: "✅" if pd.notnull(x) else "❌")

        # PE Slab ordering
        slab_order = ["0-10","10-20","20-30","30-40","40-50","50-100","100+"]
        df["PE Slab"] = df.get("PE Slab").astype(CategoricalDtype(slab_order, ordered=True))

        # Filters (Sector + PE Slab + Sort)
        sector_counts = df["Sector"].value_counts().sort_index()
        sector_options = ["All Sectors"] + list(sector_counts.index)
        slab_options = ["All PE Slabs"] + slab_order

        fcol1, fcol2, fcol3 = st.columns(3)
        with fcol1:
            chosen_sector = st.selectbox("Sector Filter", sector_options, index=0)
        with fcol2:
            chosen_slab = st.selectbox("PE Slab Filter", slab_options, index=0)
        with fcol3:
            sort_options = ["None", "Symbol", "POC_Alert_Severity", "CMP_to_nearest_POC", "POC_1", "Grahams", "Market Cap", "PE", "Change%", "CValuation%"]
            sort_by = st.selectbox("📊 Sort By", sort_options, index=0)

        # Apply filters
        if chosen_sector != "All Sectors":
            view = df[df["Sector"] == chosen_sector].copy()
        else:
            view = df.copy()
        if chosen_slab != "All PE Slabs":
            view = view[view["PE Slab"] == chosen_slab].copy()

        # Sort data
        ascending = st.checkbox("⬆️ Ascending Order", value=True)

        if sort_by == "Market Cap":
            view = view.sort_values(["MarketCap"], ascending=[ascending], na_position="last")
        elif sort_by == "PE":
            view = view.sort_values(["PE"], ascending=[ascending], na_position="last")
        elif sort_by == "Change%":
            view = view.sort_values(["Change%"], ascending=[ascending], na_position="last")
        elif sort_by == "CValuation%":
            view = view.sort_values(["CValuation%"], ascending=[ascending], na_position="last")
        elif sort_by == "Grahams":
            view = view.dropna(subset=["Graham's Value", "CMP"]).copy()
            view["Margin"] = view["CMP"] - view["Graham's Value"]
            view = view[view["Margin"] < 0]
            view = view.sort_values(["Margin"], ascending=[ascending], na_position="last")
        elif sort_by == "POC_Alert_Severity":
            severity_order = ["LOW", "MEDIUM", "HIGH"]
            view["POC_Alert_Severity"] = pd.Categorical(
                view["POC_Alert_Severity"], categories=severity_order, ordered=True
            )
            view = view.sort_values("POC_Alert_Severity", ascending=ascending, na_position="last")

        else:
            view = view.sort_values(["Symbol"], ascending=[ascending], na_position="last")

        # Add Status (Buy: Yes/No) column
        view["Status"] = view.apply(
            lambda row: "Yes" if pd.notnull(row.get("Graham's Value"))
                            and pd.notnull(row.get("CMP"))
                            and row["Graham's Value"] >= row["CMP"]
                        else "No",
            axis=1
        )

        # Column selection for display
        display_cols = [
            "Symbol", "MarketCap", "CMP","POC_1", "POC_2", "POC_3",
            "POC_Diffs", "POC_Alert_Severity",
            "eps","EPS_TTM", "Growth", "Graham's Value",
            "PE", "PE Slab", "52WH", "52WL", "VWAP", "TradeVolume", "Change%", "CValuation%",
            "Public Holding %", "Promotor Holding %", "Promotor Pledge %",
            "Sector", "Status"
        ]


        view = view.reindex(columns=[c for c in display_cols if c in view.columns])

        # Display results

        # --- CSS for badges & blinking ---
        st.markdown("""
        <style>
        .poc-wrapper { display:flex; gap:12px; align-items:center; margin-bottom:8px; }
        .poc-badge { padding:8px 12px; border-radius:8px; font-weight:700; color:#0b1220; min-width:120px; text-align:center; box-shadow: 0 4px 12px rgba(0,0,0,0.06); cursor:pointer; user-select:none; }
        .poc-high { background:#ffdddd; border:1px solid #ff4d4f; color:#7a0b0b; }
        .poc-medium { background:#fff4e6; border:1px solid #ff8a00; color:#663c00; }
        .poc-low { background:#e6ffed; border:1px solid #16a34a; color:#064e2a; }

        /* blinking animation */
        @keyframes blink {
        0% { box-shadow: 0 0 0px rgba(0,0,0,0); transform: scale(1.00); }
        50% { box-shadow: 0 0 12px rgba(255,77,79,0.32); transform: scale(1.02); }
        100% { box-shadow: 0 0 0px rgba(0,0,0,0); transform: scale(1.00); }
        }
        .blink-high { animation: blink 1.0s infinite; }

        @keyframes blink-orange {
        0% { box-shadow: 0 0 0px rgba(0,0,0,0); transform: scale(1.00); }
        50% { box-shadow: 0 0 12px rgba(255,138,0,0.28); transform: scale(1.015); }
        100% { box-shadow: 0 0 0px rgba(0,0,0,0); transform: scale(1.00); }
        }
        .blink-medium { animation: blink-orange 1.2s infinite; }

        /* steady green */
        .steady-low { box-shadow: 0 4px 8px rgba(22,163,74,0.12); transition: transform .12s ease; }

        /* visual 'selected' state */
        .poc-selected { outline: 3px solid rgba(99,102,241,0.12); transform: translateY(-2px); }

        /* small helper text */
        .poc-help { font-size:12px; color:#6b7280; margin-left:8px; align-self:center; }

        /* ensure DataFrame table doesn't overflow layout */
        .st_dataframe { width:100% !important; }
        </style>
        """, unsafe_allow_html=True)

        # --- Compute counts ---
        try:
            poc_counts = view.get("POC_Alert_Severity", pd.Series(dtype=str)).fillna("LOW").astype(str)
            high_count = int((poc_counts.str.upper() == "HIGH").sum())
            med_count = int((poc_counts.str.upper() == "MEDIUM").sum())
            low_count = int((poc_counts.str.upper() == "LOW").sum())
        except Exception:
            high_count = med_count = low_count = 0

        # --- Render three inline toggles (checkbox + styled badge) ---
        # We place a tiny checkbox next to each badge; the badge reflects the checkbox state visually.
        col_h, col_m, col_l, col_info = st.columns([1,1,1,4], gap="small")

        with col_h:
            high_sel = st.checkbox("", key="poc_high_sel", value=False, help=f"Show only HIGH ({high_count})")
            # badge uses extra class when selected
            selected_cls = "poc-selected" if high_sel else ""
            blink_cls = "blink-high" if high_count > 0 else ""
            st.markdown(f'<div class="poc-badge poc-high {blink_cls} {selected_cls}">HIGH • {high_count}</div>', unsafe_allow_html=True)

        with col_m:
            med_sel = st.checkbox("", key="poc_med_sel", value=False, help=f"Show only MEDIUM ({med_count})")
            selected_cls = "poc-selected" if med_sel else ""
            blink_cls = "blink-medium" if med_count > 0 else ""
            st.markdown(f'<div class="poc-badge poc-medium {blink_cls} {selected_cls}">MEDIUM • {med_count}</div>', unsafe_allow_html=True)

        with col_l:
            low_sel = st.checkbox("", key="poc_low_sel", value=False, help=f"Show only LOW ({low_count})")
            selected_cls = "poc-selected" if low_sel else ""
            st.markdown(f'<div class="poc-badge poc-low steady-low {selected_cls}">LOW • {low_count}</div>', unsafe_allow_html=True)

        # --- Determine filter based on toggles ---
        selected = []
        if high_sel:
            selected.append("HIGH")
        if med_sel:
            selected.append("MEDIUM")
        if low_sel:
            selected.append("LOW")

        # Use the original 'view' DataFrame and filter only if any toggle selected
        if selected:
            filtered_view = view[view.get("POC_Alert_Severity", "").astype(str).str.upper().isin(selected)].copy()
        else:
            filtered_view = view.copy()

        # Recompute/display columns & Status exactly as before
        filtered_view = filtered_view.reindex(columns=[c for c in display_cols if c in filtered_view.columns])
        filtered_view["Status"] = filtered_view.apply(
            lambda row: "Yes" if pd.notnull(row.get("Graham's Value"))
                            and pd.notnull(row.get("CMP"))
                            and row["Graham's Value"] >= row["CMP"]
                        else "No",
            axis=1
        )

        # Display the normal dataframe (same style/behavior you had before)
        st.dataframe(
            filtered_view,
            use_container_width=True,
            hide_index=True,
            height=400
        )


        # Download section
        st.subheader("📥 Download Data")
        col1, col2 = st.columns(2)

        safe_sector = ("all" if chosen_sector == "All Sectors" else chosen_sector).replace(" ", "_").lower()
        timestamp = datetime.now(IST).strftime('%Y%m%d_%H%M%S')

        with col1:
            csv_bytes = view.to_csv(index=False).encode("utf-8")
            st.download_button(
                "📄 Download CSV",
                data=csv_bytes,
                file_name=f"{dataset.replace(' ','_').lower()}_{safe_sector}_{timestamp}.csv",
                mime="text/csv",
            )

        with col2:
            buf = io.BytesIO()
            with pd.ExcelWriter(buf, engine="openpyxl") as writer:
                view.to_excel(writer, sheet_name="Data", index=False)

            st.download_button(
                "📊 Download Excel",
                data=buf.getvalue(),
                file_name=f"{dataset.replace(' ','_').lower()}_{safe_sector}_{timestamp}.xlsx",
                mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            )

        st.caption("📊 **Data includes**: Market Cap, Current Price, PE Ratio, 52-week High/Low, Volume, Holdings, Screener EPS/TTM, and more")

    # ============== TAB 2: Dividends ==============
    with tabs[1]:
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

    # ============== TAB 3: AGMs ==============
    with tabs[2]:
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

    # ============== TAB 4: Rise in OI ==============
    with tabs[3]:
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

    # ========== TAB 5: Most Active Equities/Derivatives (three-column layout) ==========
    with tabs[4]:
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
        # Cached fetchers (local to this file) - unchanged
        @st.cache_data(ttl=300, show_spinner=False)
        def cached_fetch_most_active_equities(top_n: int = 10):
            try:
                client = get_nse_client()
                equities = client.most_active_equity_stocks_by_volume() or []
                equities = [s for s in equities if s][:top_n]
                return equities
            except Exception as e:
                logger.error(f"Error fetching most active equities: {e}")
                return []

        @st.cache_data(ttl=300, show_spinner=False)
        def cached_fetch_most_active_derivatives(top_n: int = 10):
            try:
                client = get_nse_client()
                derivatives = client.most_active_underlying(sort_by="totalTurnover", descending=True) or []
                derivatives = [s for s in derivatives if s][:top_n]
                return derivatives
            except Exception as e:
                logger.error(f"Error fetching most active derivatives: {e}")
                return []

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
                    cached_fetch_most_active_equities.clear()
                except Exception:
                    pass
            with st.spinner("📡 Fetching most active equities..."):
                equities_symbols = cached_fetch_most_active_equities(top_n=top_n_equities)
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
                    cached_fetch_most_active_derivatives.clear()
                except Exception:
                    pass
            with st.spinner("📡 Fetching most active derivatives..."):
                derivatives_symbols = cached_fetch_most_active_derivatives(top_n=top_n_derivatives)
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

        def highlight_symbol(val):
            try:
                sval = str(val).upper().strip()
            except Exception:
                return ""
            if sval in _high_set:
                return "background-color: #008080; animation: blinkGreen 1s infinite;"
            return ""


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
                df_eq_styled = df_eq.style.map(lambda v: highlight_symbol(v), subset=["Symbol"])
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
                df_der_styled = df_der.style.map(lambda v: highlight_symbol(v), subset=["Symbol"])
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
                df_der_not_eq_styled = df_der_not_eq.style.map(lambda v: highlight_symbol(v), subset=["Symbol"])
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

            # helper to find poc df
            def _find_poc_df():
                candidates = ["poc_df", "df_poc", "alerts_df", "df", "pocAlerts", "alerts"]
                for k in candidates:
                    if k in st.session_state and isinstance(st.session_state[k], pd.DataFrame):
                        return st.session_state[k]
                for k in candidates:
                    val = globals().get(k)
                    if isinstance(val, pd.DataFrame):
                        return val
                return None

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

                    import numpy as np
                    def _is_high_severity(val):
                        if pd.isna(val):
                            return False
                        if isinstance(val, (int, float, np.integer, np.floating)):
                            return val >= 2  # adjust threshold if your system encodes differently
                        sval = str(val).strip().lower()
                        return any(x in sval for x in ("high", "h", "3", "critical"))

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


    # ============== TAB 6: News ====================
    with tabs[5]:
        render_news_tab()

    # ============== TAB 7: Deals ====================
    with tabs[6]:
        st.subheader("💼 NSE Deals Analysis")

        # Date range selector
        col1, col2, col3 = st.columns(3)
        with col1:
            date_range = st.selectbox(
                "📅 Date Range",
                ["1D", "1W", "1M", "3M", "6M", "1Y"],
                index=2,
                help="Select the time period for deals data"
            )

        with col2:
            refresh_deals = st.button("🔄 Refresh Deals Data", type="primary")

        with col3:
            clear_cache = st.button("🗑️ Clear Cache", help="Clear NSE client cache to reload updated methods")

        # Convert date range to days
        range_mapping = {
            "1D": 1,
            "1W": 7,
            "1M": 30,
            "3M": 90,
            "6M": 180,
            "1Y": 365
        }
        days_back = range_mapping[date_range]

        # Clear cache and get fresh NSE client if refresh or clear cache is clicked
        if refresh_deals or clear_cache:
            get_nse_client.clear()
            if clear_cache:
                st.success("✅ Cache cleared! NSE client will be reloaded with updated methods.")

        # Get NSE client
        client = get_nse_client()

        if client:
            # Create three columns for the three deal types
            col_bulk, col_block, col_short = st.columns(3)

            # Bulk Deals
            with col_bulk:
                st.markdown("### 📦 Bulk Deals")
                try:
                    if refresh_deals or f"bulk_deals_{date_range}" not in st.session_state:
                        with st.spinner("Fetching bulk deals..."):
                            bulk_deals = client.get_bulk_deals(days_back=days_back)
                            st.session_state[f"bulk_deals_{date_range}"] = bulk_deals
                    else:
                        bulk_deals = st.session_state[f"bulk_deals_{date_range}"]

                    if bulk_deals is not None and not bulk_deals.empty:
                        st.metric("Total Records", len(bulk_deals))
                        st.dataframe(bulk_deals, use_container_width=True, hide_index=True, height=300)

                        # Download button
                        csv_bytes = bulk_deals.to_csv(index=False).encode("utf-8")
                        st.download_button(
                            "📥 Download Bulk Deals CSV",
                            data=csv_bytes,
                            file_name=f"bulk_deals_{date_range}_{datetime.now(IST).strftime('%Y%m%d_%H%M%S')}.csv",
                            mime="text/csv"
                        )
                    else:
                        st.info(f"No bulk deals found for {date_range} period")

                except Exception as e:
                    st.error(f"Error fetching bulk deals: {str(e)}")

            # Block Deals
            with col_block:
                st.markdown("### 🧱 Block Deals")
                try:
                    if refresh_deals or f"block_deals_{date_range}" not in st.session_state:
                        with st.spinner("Fetching block deals..."):
                            block_deals = client.get_block_deals(days_back=days_back)
                            st.session_state[f"block_deals_{date_range}"] = block_deals
                    else:
                        block_deals = st.session_state[f"block_deals_{date_range}"]

                    if block_deals is not None and not block_deals.empty:
                        st.metric("Total Records", len(block_deals))
                        st.dataframe(block_deals, use_container_width=True, hide_index=True, height=300)

                        # Download button
                        csv_bytes = block_deals.to_csv(index=False).encode("utf-8")
                        st.download_button(
                            "📥 Download Block Deals CSV",
                            data=csv_bytes,
                            file_name=f"block_deals_{date_range}_{datetime.now(IST).strftime('%Y%m%d_%H%M%S')}.csv",
                            mime="text/csv"
                        )
                    else:
                        st.info(f"No block deals found for {date_range} period")

                except Exception as e:
                    st.error(f"Error fetching block deals: {str(e)}")

            # Short Selling
            with col_short:
                st.markdown("### 📉 Short Selling")
                try:
                    if refresh_deals or f"short_selling_{date_range}" not in st.session_state:
                        with st.spinner("Fetching short selling data..."):
                            short_selling = client.get_short_selling(days_back=days_back)
                            st.session_state[f"short_selling_{date_range}"] = short_selling
                    else:
                        short_selling = st.session_state[f"short_selling_{date_range}"]

                    if short_selling is not None and not short_selling.empty:
                        st.metric("Total Records", len(short_selling))
                        st.dataframe(short_selling, use_container_width=True, hide_index=True, height=300)

                        # Download button
                        csv_bytes = short_selling.to_csv(index=False).encode("utf-8")
                        st.download_button(
                            "📥 Download Short Selling CSV",
                            data=csv_bytes,
                            file_name=f"short_selling_{date_range}_{datetime.now(IST).strftime('%Y%m%d_%H%M%S')}.csv",
                            mime="text/csv"
                        )
                    else:
                        st.info(f"No short selling data found for {date_range} period")

                except Exception as e:
                    st.error(f"Error fetching short selling data: {str(e)}")
        else:
            st.error("Unable to initialize NSE client")

        # Info section
        st.markdown("---")
        st.info("💡 **About Deals**: Bulk deals are large transactions (>0.5% of equity), Block deals are off-market transactions, and Short selling shows bearish positions.")

        # Footer
        st.markdown("---")
        st.caption("🔒 Internal Tool • 📊 Data from NSE • ⚡ Optimized for Performance")
