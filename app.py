# app.py
import io
import os
import streamlit as st
import pandas as pd
from pandas.api.types import CategoricalDtype
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo
import time
import logging
from typing import Sequence, Tuple, Optional
from scripts.quaterly_analysis import render_quarterly_ui ,compute_quarterly_returns
from pathlib import Path
from dotenv import load_dotenv
load_dotenv()

# Configure logging
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

# Import helpers from your data service (keeps existing functions)
from data_service_v2 import (
    load_symbol_sets,
    load_mcap_cache,
    fetch_rows,
    fetch_dividends_from_today,
    fetch_agms_from_today,
    load_fundamentals_cache,
    get_top_derivatives_not_in_equities,
    get_top_derivatives_not_in_equities
)

IST = ZoneInfo("Asia/Kolkata")

# ================ POC ======================
import json
from pathlib import Path

SEVERITY_CACHE_PATH = Path("cache/poc_cache.json")

def load_severity_snapshot():
    """Read HIGH/MEDIUM/LOW severity symbols from cache/poc_cache.json"""
    if SEVERITY_CACHE_PATH.exists():
        try:
            with open(SEVERITY_CACHE_PATH, "r") as f:
                return json.load(f)
        except Exception:
            return {"HIGH": {}, "MEDIUM": {}, "LOW": {}}
    return {"HIGH": {}, "MEDIUM": {}, "LOW": {}}

# ======================================

# Page config
st.set_page_config(
    page_title="NSE — Large Caps & Candidates",
    layout="wide",
    initial_sidebar_state="expanded",
    menu_items={'About': "NSE Stock Analysis Tool - Internal Use Only"}
)
st.markdown("""
    <style>
    /* Reduce sidebar width */
    section[data-testid="stSidebar"] {
        min-width: 50px;   /* default ~250px */
        max-width: 350px;   /* fix width */
    }
    </style>
""", unsafe_allow_html=True)

# Sidebar: primary selector (Data vs Charts)
mode = st.sidebar.radio("Home", ["Data", "Charts", "Analytics"], index=0)

# simple CSS
st.markdown("""
<style>
    .stProgress .st-bo { background-color: #00ff00; }
    .metric-container { background-color: #f0f2f6; padding: 1rem; border-radius: 10px; margin: 0.5rem 0; }
</style>
""", unsafe_allow_html=True)

# -----------------------
# CACHED HELPERS (same as before)
# -----------------------
@st.cache_data(ttl=300, show_spinner=False)
def cached_load_symbol_sets():
    try:
        return load_symbol_sets()
    except Exception as e:
        logger.error(f"Error loading symbol sets: {e}")
        return [], []

@st.cache_data(ttl=300, show_spinner=False)
def cached_load_mcap_cache(cache_path: str):
    try:
        if os.path.exists(cache_path):
            return load_mcap_cache(cache_path)
        return None
    except Exception as e:
        logger.error(f"Error loading market cap cache: {e}")
        return None

@st.cache_data(ttl=120, show_spinner=False)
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

@st.cache_data(ttl=600, show_spinner=False)
def cached_fetch_dividends(days_ahead: int = 90):
    try:
        return fetch_dividends_from_today(days_ahead=days_ahead)
    except Exception as e:
        logger.error(f"Error fetching dividends: {e}")
        return []

@st.cache_data(ttl=600, show_spinner=False)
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

@st.cache_data(ttl=300, show_spinner=False)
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


@st.cache_data(ttl=300, show_spinner=False)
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


# -----------------------
# Session State Init
# -----------------------
if 'last_refresh' not in st.session_state:
    st.session_state.last_refresh = None
if 'last_dataset' not in st.session_state:
    st.session_state.last_dataset = None
if 'batch_news' not in st.session_state:
    st.session_state['batch_news'] = None
if 'batch_news_last_refresh' not in st.session_state:
    st.session_state['batch_news_last_refresh'] = None
if "severity_snapshot" not in st.session_state:
    st.session_state["severity_snapshot"] = load_severity_snapshot()


# -----------------------
# Header always shown
# -----------------------
# st.title("NSE — Large Caps & Candidates")
# st.caption("Real-time NSE stock analysis • Optimized for team use")

col1, col2, col3 = st.columns([2,1,1])

# -----------------------
# Mode: Data (original app UI preserved)
# -----------------------
if mode == "Data":

    # Tabs
    tabs = st.tabs(["📊 Stocks", "💰 Dividends", "🏛️ AGMs", "📈 Buildup", "🔄 MAE/MAD", "📰 News"])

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
        # display_cols = [
        #     "Symbol", "MarketCap", "CMP", "eps","EPS_TTM", "Growth", "Graham's Value",
        #     "PE", "PE Slab", "52WH", "52WL", "VWAP", "TradeVolume", "Change%", "CValuation%",
        #     "Public Holding %", "Promotor Holding %", "Promotor Pledge %",
        #     "Sector", "Status"
        # ]
        display_cols = [
            "Symbol", "MarketCap", "CMP", "CMP_to_nearest_POC", "POC_1", "POC_2", "POC_3",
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

        # with col_info:
            # st.markdown('<div class="poc-help">POC Alert Severity — click the small checkbox next to a badge to filter the table by that severity. Toggle multiple to show multiple severities.</div>', unsafe_allow_html=True)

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

        # ============== TAB 5: News (Compact) ==============
    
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
        # with col_ctrl_poc:
            
        #     try:
        #         st.session_state["poc_df"] = pd.read_csv(uploaded_poc)
        #         st.success(f"Loaded POC CSV ({len(st.session_state['poc_df'])} rows).")
        #     except Exception as e:
        #         st.error(f"Failed to load POC CSV: {e}")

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

        # Note: cached_fetch_derivatives_not_in_equities(top_n) must exist elsewhere as before.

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
            
        sev = st.session_state["severity_snapshot"]

        def highlight_symbol(val):
            if val in sev.get("HIGH", {}):
                return "background-color: #008080; animation: blinkGreen 1s infinite;"
            return ""

        # inject blinkGreen CSS
        st.markdown("""
        <style>
        @keyframes blinkGreen {
        0% { background-color: ##008080; }
        50% { background-color: ##008080; }
        100% { background-color: ##008080; }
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
                # st.dataframe(df_eq, hide_index=False, height=260, width=300, column_config={"Symbol": st.column_config.TextColumn("Symbol")})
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
                # st.dataframe(df_der, hide_index=False, height=260, width=300, column_config={"Symbol": st.column_config.TextColumn("Symbol")})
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

                # st.dataframe(df_der_not_eq, hide_index=False, height=260, width=300, column_config={"Symbol": st.column_config.TextColumn("Symbol")})
                st.caption("Derivatives filtered against top equities (top 10 by volume).")
                st.code(", ".join(deriv_not_in_eq_symbols), language="text")

                try:
                    timestamp = datetime.now(IST).strftime("%Y%m%d_%H%M%S")
                except Exception:
                    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
                csv_bytes = df_der_not_eq.to_csv(index=False).encode("utf-8")
                st.download_button("📄 Download Filtered Derivatives CSV", csv_bytes, file_name=f"derivatives_not_in_equities_{top_n_deriv_not_in_eq}_{timestamp}.csv", mime="text/csv")

        st.caption("🔄 **Data Source**: NSE Most Active Underlying / Most Active Equity Stocks by Volume")
        st.markdown("---")

        # ---------- Fourth column: D(-)M ^ POC (THIS IS IN-COLUMN) ----------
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

            # quick metric for how many deriv-not-in-eq exist
            # total_deriv_not_in_eq = len(deriv_not_in_eq_symbols) if deriv_not_in_eq_symbols else 0
            # st.metric("Deriv (not in eq)", total_deriv_not_in_eq)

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

                    # compact display (expander inside column)
                    # with st.expander(f"Show {len(filtered)} filtered item(s)" if not filtered.empty else "No matching high-severity items"):
                    if filtered.empty:
                        st.info("No 'Derivatives (not in equities)' symbols were found with High POC severity.")
                    else:
                        # choose columns to display (symbol, severity, plus up to 4 extras)
                        display_cols = [sym_col, sev_col] + [
                            c for c in poc_work.columns
                            if c not in (sym_col, sev_col, "_symbol_upper_for_match", "_is_high")
                        ]
                        display_cols = ["Symbol", "CMP"]

                        df_show = filtered[display_cols].reset_index(drop=True)

                        # set 1-based Rank index to match other tables
                        df_show.index = range(1, len(df_show) + 1)
                        df_show.index.name = "Rank"
                        df_show_styled = df_show.style.map(lambda v: highlight_symbol(v), subset=["Symbol"])
                        st.dataframe(df_show_styled, hide_index=False, height=260, width=300)

                        # show table with same compact height and style
                        # st.dataframe(df_show, hide_index=False, height=260, width=300)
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

            # small spacer
            st.markdown(" ")


    # ============== TAB 6: News ====================
    with tabs[5]:
        import requests
        import datetime
        from datetime import datetime
        import plotly.graph_objects as go
        import pandas as pd

        # st.markdown("### 📰 News")
        # ALLOWED_SECTORS = [
        #     "Top Indian Market News",
        #     "Financial Services", "Banking", "Automobile", "Fast Moving Consumer Goods", "Pharma",
        #     "Information Technology", "Oil Gas and Consumable Fuels", "Power", "Energy"
        # ]

        # col_s1, col_s2, col_s3 = st.columns([3,1,2])
        # with col_s1:
        #     chosen_sector = st.selectbox("Choose sector", ALLOWED_SECTORS, index=0)
        # with col_s2:
        #     fetch_sector_news_btn = st.button("🔎 Fetch Sector News")
        # with col_s3:
        #     # runtime params for provider
        #     # Default is empty (no filter). Only valid codes will be passed to backend.
        #     country_choice = st.selectbox("Country", ["", "IN", "US", "GB"], index=0, format_func=lambda x: ("No country filter" if x == "" else x))
        #     time_choice = st.selectbox("Time window", ["anytime", "day", "hour"], index=0)
        #     lang_choice = st.selectbox("Language", ["en", "hi", "es"], index=0)

        # # Sources priority selector (multi-select)
        # DEFAULT_SOURCES = [
        #     "www.bloomberg.com",
        #     "moneycontrol.com",
        #     "www.investing.com",
        #     "www.livemint.com",
        #     "www.reuters.com"
        # ]
        # chosen_sources = st.multiselect("Sources (priority order)", DEFAULT_SOURCES, default=DEFAULT_SOURCES)

        # # session cache for sector payload
        # if "last_sector_news" not in st.session_state:
        #     st.session_state["last_sector_news"] = {}
        # if "last_sector_news_ts" not in st.session_state:
        #     st.session_state["last_sector_news_ts"] = {}

        # # small helper: validate 2/3 letter country codes; returns None if invalid/empty
        # def _normalize_country(c: Optional[str]) -> Optional[str]:
        #     if not c:
        #         return None
        #     s = str(c).strip()
        #     if len(s) in (2, 3) and s.isalpha():
        #         return s.upper()
        #     return None

        # # Fetch sector news on demand
        # if fetch_sector_news_btn or chosen_sector not in st.session_state["last_sector_news"]:
        #     with st.spinner(f"Fetching news for '{chosen_sector}'..."):
        #         api_host = os.environ.get("MY_API_HOST", "http://localhost:8000")
        #         try:
        #             country_param = _normalize_country(country_choice)
        #             params = {
        #                 "sector": chosen_sector,
        #                 "max_results": 10,
        #                 "time_published": time_choice,
        #                 "lang": lang_choice
        #             }
        #             # only include country if valid
        #             if country_param:
        #                 params["country"] = country_param
        #             if chosen_sources:
        #                 params["sources"] = ",".join(chosen_sources)

        #             resp = requests.get(f"{api_host}/api/news/sector", params=params, timeout=30)
        #             # Defensive: try to parse JSON even on non-200 for debugging
        #             parsed = None
        #             try:
        #                 parsed = resp.json()
        #             except Exception:
        #                 parsed = None

        #             if resp.status_code == 200:
        #                 # backend returns either { sector: payload } or payload directly
        #                 payload = None
        #                 if isinstance(parsed, dict):
        #                     payload = parsed.get(chosen_sector) or parsed
        #                 else:
        #                     payload = parsed

        #                 # Always store the payload (even if empty) for later inspection
        #                 st.session_state["last_sector_news"][chosen_sector] = payload
        #                 st.session_state["last_sector_news_ts"][chosen_sector] = datetime.now(IST)

        #                 # If payload is empty or contains no 'news' items, surface a helpful message
        #                 if not payload:
        #                     st.warning("Backend returned an empty payload for this sector. See debug payload below.")
        #                     st.json(parsed or {"raw_text": resp.text[:2000]})
        #                 else:
        #                     # If backend returned an error field, show it
        #                     if isinstance(payload, dict) and payload.get("error"):
        #                         st.error(f"Backend error: {payload.get('error')}")
        #                         st.json(payload)
        #                     else:
        #                         # If news list empty, show a warning but still render existing UI blocks
        #                         news_items = payload.get("news") or payload.get("articles") or []
        #                         if not news_items:
        #                             st.warning("No news items returned by backend for this sector. Backend payload shown for debugging.")
        #                             st.json(payload)
        #                         # otherwise everything will render below as normal
        #             else:
        #                 # Non-200: show status & body for debugging
        #                 st.error(f"Failed to fetch: {resp.status_code}")
        #                 if parsed:
        #                     st.json(parsed)
        #                 else:
        #                     st.text(resp.text[:2000])
        #                 # store whatever we got
        #                 st.session_state["last_sector_news"][chosen_sector] = parsed or {"raw_text": resp.text}
        #                 st.session_state["last_sector_news_ts"][chosen_sector] = datetime.now(IST)
        #                 st.stop()
        #         except Exception as e:
        #             st.error(f"Error fetching sector news: {e}")
        #             st.stop()

        # sector_payload = st.session_state["last_sector_news"].get(chosen_sector)
        # if not sector_payload:
        #     st.info("No sector news available yet. Click 'Fetch Sector News'.")
        # else:
        #     # Aggregated summary
        #     st.markdown("#### Summary")
        #     st.write(sector_payload.get("summary") or "No summary available.")

        #     # Sentiment object
        #     sentiment = sector_payload.get("sentiment", {}) or {}
        #     pol = sentiment.get("polarity", sentiment.get("Polarity", "neutral"))
        #     try:
        #         confidence = float(sentiment.get("confidence", sentiment.get("Confidence", 0.0) or 0.0))
        #     except Exception:
        #         confidence = 0.0
        #     reason = sentiment.get("reason", sentiment.get("Reason", "")) or ""
        #     evidence = sector_payload.get("evidence", []) or sector_payload.get("evidences", []) or []

        #     # Show reason + evidence
        #     st.markdown("##### Reason")
        #     if reason:
        #         st.write(reason)
        #     if evidence:
        #         for ev in evidence:
        #             st.write(f"- {ev}")

        #     # --- Sentiment plotting (unchanged behaviour) ---
        #     # compute plotted valence exactly as before...
        #     val = None
        #     for k in ("score", "valence", "sentiment_score"):
        #         if k in sentiment:
        #             val = sentiment[k]
        #             break
        #     try:
        #         val = float(val) if val is not None else None
        #     except Exception:
        #         val = None

        #     if val is not None:
        #         if -1.0 <= val <= 1.0:
        #             sentiment_pos = max(0.0, min(1.0, (val + 1.0) / 2.0))
        #         else:
        #             sentiment_pos = max(0.0, min(1.0, val))
        #     else:
        #         pol_lower = (pol or "neutral").lower()
        #         if pol_lower == "positive":
        #             sentiment_pos = max(0.0, min(1.0, confidence))
        #         elif pol_lower == "negative":
        #             sentiment_pos = max(0.0, min(1.0, 1.0 - confidence))
        #         else:
        #             sentiment_pos = 0.5

        #     def _safe_html(s: str) -> str:
        #         return (str(s) or "").replace("<", "").replace(">", "").replace("\n", "<br>").strip()

        #     evidence_list = evidence if isinstance(evidence, (list, tuple)) else []
        #     ev_text = ""
        #     for ev in evidence_list[:3]:
        #         ev_text += f"- {_safe_html(ev)}<br>"

        #     hovertext = (
        #         f"<b>Plotted valence (0..1):</b> {sentiment_pos:.2f}<br>"
        #         f"<b>Polarity:</b> {pol.title()}<br>"
        #         f"<b>Confidence:</b> {confidence:.2f}<br>"
        #     )
        #     if reason:
        #         hovertext += f"<b>Reason:</b> {_safe_html(reason)}<br>"
        #     if ev_text:
        #         hovertext += f"<b>Evidence:</b><br>{ev_text}"

        #     # Plotting code kept identical to your prior implementation
        #     import plotly.graph_objects as go
        #     ruler_height_px = 120
        #     line_width_px = 1
        #     marker_size = 10
        #     glow_size = int(marker_size * 1.6)

        #     def _interp_color(t: float) -> str:
        #         def lerp(a, b, u): return int(a + (b - a) * u)
        #         r1,g1,b1 = (0xef,0x44,0x44)
        #         r2,g2,b2 = (0xf9,0x73,0x16)
        #         r3,g3,b3 = (0x16,0xa3,0x4a)
        #         if t <= 0.5:
        #             u = t / 0.5
        #             r = lerp(r1, r2, u); g = lerp(g1, g2, u); b = lerp(b1, b2, u)
        #         else:
        #             u = (t - 0.5) / 0.5
        #             r = lerp(r2, r3, u); g = lerp(g2, g3, u); b = lerp(b2, b3, u)
        #         return f"#{r:02x}{g:02x}{b:02x}"

        #     def _alpha_rgba(hexcol, alpha=0.25):
        #         hexcol = hexcol.lstrip('#')
        #         r, g, b = int(hexcol[0:2], 16), int(hexcol[2:4], 16), int(hexcol[4:6], 16)
        #         return f"rgba({r},{g},{b},{alpha})"

        #     mcolor = _interp_color(sentiment_pos)
        #     glow_color = _alpha_rgba(mcolor, 0.22)

        #     fig = go.Figure()
        #     ypos = 0.5

        #     fig.add_shape(
        #         type="line",
        #         x0=0, x1=1, y0=ypos, y1=ypos,
        #         line=dict(color="#c7cdd3", width=line_width_px),
        #         xref="x", yref="y"
        #     )

        #     ticks_y = ypos - 0.004
        #     tick_height = 0.008
        #     zone_defs = [
        #         {"x0": 0.0,  "x1": 0.33, "color": "#ef4444"},
        #         {"x0": 0.33, "x1": 0.66, "color": "#f97316"},
        #         {"x0": 0.66, "x1": 1.0,  "color": "#16a34a"},
        #     ]
        #     for z in zone_defs:
        #         fig.add_shape(
        #             type="rect",
        #             x0=z["x0"], x1=z["x1"], y0=ticks_y - tick_height, y1=ticks_y + tick_height,
        #             fillcolor=z["color"], line_width=0, opacity=0.92,
        #             xref="x", yref="y"
        #         )

        #     fig.add_trace(go.Scatter(
        #         x=[sentiment_pos], y=[ypos],
        #         mode="markers",
        #         marker=dict(size=glow_size, color=_alpha_rgba(mcolor, 0.20), opacity=0.95, line=dict(width=0)),
        #         hoverinfo="skip",
        #         showlegend=False
        #     ))

        #     fig.add_trace(go.Scatter(
        #         x=[sentiment_pos], y=[ypos],
        #         mode="markers+text",
        #         marker=dict(size=marker_size, symbol="diamond", color=mcolor, line=dict(width=0.5, color="rgba(0,0,0,0.18)")),
        #         text=[f"{sentiment_pos:.2f}"],
        #         textposition="top center",
        #         hovertemplate=hovertext,
        #         showlegend=False
        #     ))

        #     pol_label = "Positive" if pol == "positive" else "Negative" if pol == "negative" else "Neutral"
        #     fig.add_annotation(
        #         x=sentiment_pos, y=ypos + 0.14,
        #         text=f"{pol_label} • {sentiment_pos:.2f}",
        #         showarrow=False,
        #         font=dict(size=11, color="#0f172a"),
        #         bgcolor="#ffffff",
        #         bordercolor="#e6e6e6",
        #         borderwidth=1,
        #         borderpad=4,
        #         opacity=0.95,
        #         xanchor="center"
        #     )

        #     fig.update_xaxes(range=[0, 1], showticklabels=True, tickformat=".2f", title_text="Plotted valence (0 = very negative, 1 = very positive)")
        #     fig.update_yaxes(visible=False)
        #     fig.update_layout(height=ruler_height_px, margin=dict(l=6, r=6, t=6, b=6), plot_bgcolor="rgba(0,0,0,0)")

        #     st.plotly_chart(fig, use_container_width=True)

        #     # Badge + sentiment summary line
        #     color_label = "🟢 Positive" if pol == "positive" else "🔴 Negative" if pol == "negative" else "🟠 Neutral"
        #     st.markdown(f"**Sentiment:** {color_label}  — confidence {confidence:.2f}  • plotted valence {sentiment_pos:.2f}")

        #     # Top news list (images + titles + summary) — include article source
        #     st.markdown("#### Top news")
        #     news_items = sector_payload.get("news", []) or []

        #     def _find_image(n):
        #         for k in ("urlToImage", "image", "image_url", "cover", "thumbnail", "photo_url"):
        #             if n.get(k):
        #                 return n.get(k)
        #         mm = n.get("multimedia") or n.get("media")
        #         if isinstance(mm, list) and mm:
        #             first = mm[0]
        #             if isinstance(first, dict):
        #                 return first.get("url") or first.get("uri")
        #             if isinstance(first, str):
        #                 return first
        #         return None

        #     # If backend returned no news, show an informative message (payload already shown earlier)
        #     if not news_items:
        #         st.info("No news articles to display for this sector (backend returned zero items).")
        #     for n in news_items:
        #         title = n.get("title") or n.get("headline") or "Untitled"
        #         link = n.get("link") or n.get("url") or ""
        #         summary = n.get("summary") or n.get("description") or n.get("content") or ""
        #         src = n.get("source") or n.get("source_name") or ""
        #         date = n.get("date") or n.get("publishedAt") or ""
        #         time_str = n.get("time") or ""
        #         img = _find_image(n)

        #         col_img, col_text = st.columns([1, 5])
        #         with col_img:
        #             if img:
        #                 try:
        #                     st.image(img, use_container_width=True)
        #                 except Exception:
        #                     st.write("")
        #             else:
        #                 st.write("")

        #         with col_text:
        #             if link:
        #                 st.markdown(f"**[{title}]({link})**")
        #             else:
        #                 st.markdown(f"**{title}**")
        #             if summary:
        #                 st.write(summary)
        #             # show source explicitly
        #             st.caption(f"{src} • {date} {time_str}")
        #             st.markdown("---")

        #     # Download CSV
        #     df_news = pd.DataFrame(news_items)
        #     if not df_news.empty:
        #         csv_bytes = df_news.to_csv(index=False).encode("utf-8")
        #         st.download_button(
        #             "Download Sector News CSV",
        #             data=csv_bytes,
        #             file_name=f"sector_news_{chosen_sector.replace(' ', '_')}_{datetime.now(IST).strftime('%Y%m%d_%H%M%S')}.csv",
        #             mime="text/csv"
                # )

        # Footer
        st.markdown("---")
        st.caption("🔒 Internal Tool • 📊 Data from NSE • ⚡ Optimized for Performance")

# -----------------------
# Mode: Analytics (compact, toggleable view) -- REPLACE THIS BLOCK
# -----------------------
elif mode == "Analytics":
    import os
    import requests
    import streamlit as st
    import pandas as pd
    import plotly.graph_objects as go
    from datetime import datetime
    import numpy as np

    st.set_page_config(page_title="Stock Analytics", layout="wide")

    # ----------- Helpers -----------
    def _safe_html(s: str) -> str:
        return (str(s) or "").replace("<", "").replace(">", "").replace("\n", "<br>").strip()

    def _interp_color(t: float) -> str:
        def lerp(a, b, u): return int(a + (b - a) * u)
        r1,g1,b1 = (0xef,0x44,0x44)
        r2,g2,b2 = (0xf9,0x73,0x16)
        r3,g3,b3 = (0x16,0xa3,0x4a)
        if t <= 0.5:
            u = t / 0.5
            r = lerp(r1, r2, u); g = lerp(g1, g2, u); b = lerp(b1, b2, u)
        else:
            u = (t - 0.5) / 0.5
            r = lerp(r2, r3, u); g = lerp(g2, g3, u); b = lerp(b2, b3, u)
        return f"#{r:02x}{g:02x}{b:02x}"

    def _alpha_rgba(hexcol, alpha=0.22):
        hexcol = hexcol.lstrip('#')
        r, g, b = int(hexcol[0:2], 16), int(hexcol[2:4], 16), int(hexcol[4:6], 16)
        return f"rgba({r},{g},{b},{alpha})"

    # compact sparkline (used in KPIs)
    def _sparkline(series, height=36):
        fig = go.Figure()
        if len(series) > 0:
            fig.add_trace(go.Scatter(x=list(range(len(series))), y=series, mode='lines', line=dict(width=1)))
            fig.update_xaxes(visible=False); fig.update_yaxes(visible=False)
        fig.update_layout(margin=dict(l=0,r=0,t=0,b=0), height=height, paper_bgcolor='rgba(0,0,0,0)', plot_bgcolor='rgba(0,0,0,0)')
        return fig

    # ---------- Minimal CSS for compactness ----------
    st.markdown("""
    <style>
    .compact-header{display:flex;align-items:center;justify-content:space-between;margin-bottom:8px}
    .compact-title{font-size:18px;font-weight:700;margin:0}
    .compact-sub{font-size:12px;color:#9aa6b2;margin:0}
    .card { padding:10px;border-radius:10px;background:rgba(255,255,255,0.01);border:1px solid rgba(255,255,255,0.02); }
    .news-row{display:flex;gap:10px;align-items:flex-start;padding:8px 0;border-bottom:1px solid rgba(255,255,255,0.02)}
    .news-thumb{width:80px;height:56px;border-radius:6px;background:#0b1220;object-fit:cover}
    .small-muted{font-size:12px;color:#94a3b8}
    </style>
    """, unsafe_allow_html=True)

    # ---------- Header + controls ----------
    api_host = os.environ.get("MY_API_HOST", "http://localhost:8000")
    st.markdown('<div class="compact-header"><div><h3 class="compact-title">Stock Analytics</h3><div class="compact-sub">Sentiment · News · Quarterly · Fundamentals</div></div>', unsafe_allow_html=True)
    # right side of header: symbol selector + refresh + view toggles
    col_h1, col_h2 = st.columns([3,1], gap="small")
    
    with col_h1:
        large_syms, _ = cached_load_symbol_sets()
        symbol = st.selectbox("Symbol", large_syms, key="analytics_symbol_compact")
    
    with col_h2:
        refresh = st.button("Refresh", key="analytics_refresh_compact")
        st.markdown(f"<div class='small-muted' style='text-align:right'>Updated: {datetime.utcnow().strftime('%Y-%m-%d %H:%M UTC')}</div>", unsafe_allow_html=True)

    # Remove cached news on refresh
    if refresh and f"{symbol}_news" in st.session_state:
        st.session_state.pop(f"{symbol}_news", None)

    # top-level toggles for what to show (default: show sentiment + news)
    t1, t2, t3, t4 = st.columns(4)
    show_sent = t1.checkbox("Sentiment", value=True, key="toggle_sentiment")
    show_news = t2.checkbox("News", value=True, key="toggle_news")
    show_quarter = t3.checkbox("Quarterly", value=False, key="toggle_quarter")
    show_fund = t4.checkbox("Fundamentals", value=False, key="toggle_fund")

    # ---------- Load news/sentiment object (cached) ----------
    news_obj = {}
    if st.session_state.get('batch_news') and symbol in st.session_state['batch_news']:
        news_obj = st.session_state['batch_news'][symbol]
    
    else:
        if f"{symbol}_news" not in st.session_state:
            try:
                resp = requests.get(f"{api_host}/api/news/symbol/{symbol}?model=gpt-4o-mini", timeout=30)
                st.session_state[f"{symbol}_news"] = resp.json()
            except Exception:
                st.session_state[f"{symbol}_news"] = {}
        news_obj = st.session_state[f"{symbol}_news"].get(symbol, {})

    # ---------- SENTIMENT (compact) ----------
    if show_sent:
        sentiment = news_obj.get("sentiment", {}) or {}
        polarity = (sentiment.get("polarity") or sentiment.get("Polarity") or "neutral").lower()
        try:
            confidence = float(sentiment.get("confidence", sentiment.get("Confidence", 0.0) or 0.0))
        except Exception:
            confidence = 0.0
        # compute valence fallback logic (preserve original mapping)
        val = None
        for k in ("score", "valence", "sentiment_score"):
            if k in sentiment:
                val = sentiment[k]; break
        try:
            val = float(val) if val is not None else None
        except Exception:
            val = None
        if val is not None:
            if -1.0 <= val <= 1.0:
                sentiment_pos = max(0.0, min(1.0, (val + 1.0) / 2.0))
            else:
                sentiment_pos = max(0.0, min(1.0, val))
        else:
            if polarity == 'positive': sentiment_pos = max(0.0, min(1.0, confidence))
            elif polarity == 'negative': sentiment_pos = max(0.0, min(1.0, 1.0 - confidence))
            else: sentiment_pos = 0.5

        mcolor = _interp_color(sentiment_pos)
        glow = _alpha_rgba(mcolor, 0.18)

        left_col, right_col = st.columns([2,3], gap="small")
        with left_col:
            st.markdown('<div class="card">', unsafe_allow_html=True)
            st.markdown(f"<div style='display:flex;justify-content:space-between;align-items:center'><div style='font-weight:700'>Sentiment</div><div class='small-muted'>Polarity: {polarity.title()}</div></div>", unsafe_allow_html=True)
            # compact numeric + bar
            st.markdown(f"""
                <div style='display:flex;gap:10px;align-items:center;margin-top:8px'>
                  <div style='min-width:72px;text-align:center;padding:6px;border-radius:8px;background:rgba(255,255,255,0.01)'>
                    <div style='font-weight:700;color:{mcolor};font-size:16px'>{sentiment_pos:.2f}</div>
                    <div class='small-muted' style='font-size:11px'>valence</div>
                  </div>
                  <div style='flex:1'>
                    <div style='height:8px;background:rgba(255,255,255,0.04);border-radius:6px;overflow:hidden'>
                      <div style='width:{sentiment_pos*100}%;height:100%;background:{mcolor};box-shadow:0 4px 14px {glow};'></div>
                    </div>
                    <div class='small-muted' style='margin-top:6px'>Confidence: {confidence:.2f}</div>
                  </div>
                </div>
            """, unsafe_allow_html=True)

            reason = sentiment.get('reason', sentiment.get('Reason', '')) or ''
            evidence = news_obj.get('evidence', []) or sentiment.get('evidence', []) or []
            if reason:
                st.markdown("<div style='margin-top:8px'><div class='small-muted'>Reason</div></div>", unsafe_allow_html=True)
                st.write(reason)
            if evidence:
                st.markdown("<div style='margin-top:6px' class='small-muted'>Evidence</div>", unsafe_allow_html=True)
                for ev in evidence[:3]:
                    st.markdown(f"- {_safe_html(ev)}")
            st.markdown('</div>', unsafe_allow_html=True)

        with right_col:
            # small badge + short summary
            st.markdown('<div class="card">', unsafe_allow_html=True)
            summary_text = news_obj.get("summary") or ""
            if summary_text:
                st.markdown("<div style='display:flex;justify-content:space-between;align-items:center'><div style='font-weight:700'>Summary</div><div class='small-muted'>AI summary</div></div>", unsafe_allow_html=True)
                # show only first 300 chars, allow expansion
                short = (summary_text[:320] + '…') if len(summary_text) > 320 else summary_text
                st.write(short)
                if len(summary_text) > 320:
                    if st.button("Show full summary", key=f"show_full_summary_{symbol}"):
                        st.write(summary_text)
            else:
                st.markdown("<div style='font-weight:700'>Summary</div><div class='small-muted'>No summary available</div>", unsafe_allow_html=True)
            st.markdown('</div>', unsafe_allow_html=True)

    # ---------- NEWS (compact list in an expander) ----------
    if show_news:
        news_items = news_obj.get('news', []) or []
        # Limit the number of items to 4 to reduce scroll
        visible_count = min(4, len(news_items))
        with st.expander(f"Latest News ({len(news_items)}) — show {visible_count}", expanded=False):
            if not news_items:
                st.info("No news available.")
            else:
                for n in news_items[:visible_count]:
                    thumb = n.get('image') or ''
                    st.markdown("<div class='news-row'>", unsafe_allow_html=True)
                    cols = st.columns([1,4])
                    with cols[0]:
                        if thumb:
                            st.image(thumb, width=80)
                        else:
                            st.markdown('<div class="news-thumb"></div>', unsafe_allow_html=True)
                    with cols[1]:
                        st.markdown(f"<div style='font-weight:700'>{_safe_html(n.get('title',''))}</div>", unsafe_allow_html=True)
                        st.markdown(f"<div class='small-muted' style='margin-top:6px'>{_safe_html(n.get('summary',''))}</div>", unsafe_allow_html=True)
                        st.markdown(f"<div style='margin-top:6px'><a href='{n.get('link','#')}' target='_blank'>Read more →</a> <span class='small-muted' style='margin-left:8px'>{n.get('date','')} {n.get('time','')}</span></div>", unsafe_allow_html=True)
                    st.markdown("</div>", unsafe_allow_html=True)

    # ---------- QUARTERLY (toggled; ----------
    if show_quarter:
        with st.expander("Quarterly Analysis", expanded=False):
            try:
                # reuse your historical fetch (smaller request than full UI)
                hist_url = f"{api_host}/api/ohlc/{symbol}?start=2020-01-01&end={datetime.now().strftime('%Y-%m-%d')}&interval=1d"
                resp = requests.get(hist_url, timeout=30)
                if resp.status_code == 200:
                    payload = resp.json()
                    pdf = pd.DataFrame({
                        "Date": pd.to_datetime(payload.get("timestamps", [])),
                        "Close": payload.get("close", [])
                    })
                    pivot, _ = compute_quarterly_returns(pdf)
                    if not pivot.empty:
                        max_year = pivot.index.max()
                        min_year = max_year - 2
                        pivot_view = pivot.loc[(pivot.index >= min_year) & (pivot.index <= max_year)]
                        # KPI row (compact)
                        kcols = st.columns(4)
                        for idx, q in enumerate(['Q1','Q2','Q3','Q4']):
                            arr = pivot_view[q].dropna().astype(float).values if q in pivot_view.columns else []
                            avg = float(np.nanmean(arr)) if len(arr) else None
                            value = f"{avg:.2f}%" if avg is not None else '—'
                            kcols[idx].markdown(f"<div style='text-align:center'><div style='font-size:12px;color:#94a3b8'>{q}</div><div style='font-weight:800'>{value}</div></div>", unsafe_allow_html=True)
                            if len(arr):
                                kcols[idx].plotly_chart(_sparkline(arr, height=36), use_container_width=True)
                        # compact table
                        st.markdown(pivot_view.fillna('—').to_html(classes='table', index=True), unsafe_allow_html=True)
                    else:
                        st.info("No quarterly data available.")
                else:
                    st.warning("Price data unavailable for quarterly analysis.")
            except Exception as e:
                st.error(f"Quarterly analysis failed: {e}")

    # ---------- FUNDAMENTALS (toggled) ----------
    if show_fund:
        with st.expander("Fundamentals", expanded=False):
            fundamentals = load_fundamentals_cache().get(symbol, {})
            if fundamentals:
                cols = st.columns(min(len(fundamentals), 6))
                for idx, (k, v) in enumerate(fundamentals.items()):
                    cols[idx % 6].markdown(
                        f"<div style='font-size:11px;color:#94a3b8'>{k}</div>"
                        f"<div style='font-size:13px;font-weight:600;color:#e6eef8'>{v}</div>",
                        unsafe_allow_html=True
                    )
            else:
                st.info("No fundamentals cached for this symbol.")

    # small spacer
    st.markdown("<div style='height:12px'></div>", unsafe_allow_html=True)

# -----------------------
# Mode: Charts
# -----------------------
else:
    import os
    import io
    import socket
    import requests
    import plotly.graph_objects as go
    import pandas as pd
    import streamlit as st
    from datetime import datetime, timedelta
    import numpy as np

    st.set_page_config(page_title="Charts", layout="wide", initial_sidebar_state="auto")

    # ---------- Helpers ----------
    def _safe_html(s: str) -> str:
        return (str(s) or "").replace("<", "").replace(">", "").replace("\n", "<br>").strip()

    def small_sparkline(series, height=36):
        fig = go.Figure()
        if len(series) > 0:
            fig.add_trace(go.Scatter(x=list(range(len(series))), y=series, mode='lines', line=dict(width=1)))
            fig.update_yaxes(visible=False, fixedrange=True)
            fig.update_xaxes(visible=False, fixedrange=True)
        fig.update_layout(margin=dict(l=0,r=0,t=0,b=0), height=height, paper_bgcolor='rgba(0,0,0,0)', plot_bgcolor='rgba(0,0,0,0)')
        return fig

    # minimal CSS to keep things tidy but compact
    st.markdown("""
    <style>
      .compact-header { display:flex;align-items:center;gap:12px;margin-bottom:6px }
      .compact-title { font-weight:700; font-size:16px; margin:0; }
      .small-muted { font-size:12px; color:#9aa6b2; margin:0; }
      .compact-card { padding:8px; border-radius:8px; background:rgba(255,255,255,0.01); border:1px solid rgba(255,255,255,0.02) }
      .tiny-cta { padding:6px 10px; border-radius:8px; font-weight:700 }
      table.dataframe thead th { font-size:12px }
      table.dataframe tbody td { font-size:12px; padding:6px }
    </style>
    """, unsafe_allow_html=True)

    # ---------- Header (compact) ----------
    st.markdown('<div class="compact-header"><div><h3 class="compact-title">Charts</h3><div class="small-muted">Candlestick (server-filtered) · compact view</div></div></div>', unsafe_allow_html=True)

    # ---------- Load symbols & API host ----------
    large_syms, cand_syms = cached_load_symbol_sets()
    # raw_hosts = os.environ.get("MY_API_HOSTS", "")
    # api_hosts = [h.strip() for h in raw_hosts.split(",") if h.strip()]
    # # default to the requested local server if no MY_API_HOSTS present and MY_API_HOST not set
    # api_host_default = os.environ.get("MY_API_HOST", "http://192.168.68.112:8501/")
    # api_host = st.sidebar.selectbox("API Host", api_hosts) if api_hosts else api_host_default
    api_host = os.environ.get("MY_API_HOST", "http://localhost:8000")

    # ---------- Session defaults: start fixed at 2022-01-01, end = today ----------
    if "chart_start" not in st.session_state:
        st.session_state["chart_start"] = datetime(2022, 1, 1).date()
    if "chart_end" not in st.session_state:
        st.session_state["chart_end"] = datetime.now().date()
    if "chart_dataset" not in st.session_state:
        st.session_state["chart_dataset"] = "Large Caps"
    if "chart_symbol" not in st.session_state:
        st.session_state["chart_symbol"] = (large_syms[0] if large_syms else "")

    # ---------- Controls: compact single-row ----------
    c1, c2, c3, c4 = st.columns([3, 2, 1, 1], gap="small")
    with c1:
        st.session_state["chart_dataset"] = st.selectbox(
            "Dataset", ["Large Caps", "Candidates"],
            index=0 if st.session_state["chart_dataset"] == "Large Caps" else 1,
            key="chart_dataset_widget_compact"
        )
        st.session_state["chart_dataset"] = st.session_state.get("chart_dataset_widget_compact", st.session_state["chart_dataset"])
        symbols = large_syms if st.session_state["chart_dataset"] == "Large Caps" else cand_syms
        if not symbols:
            st.warning("No symbols available.")
            st.stop()
        st.session_state["chart_symbol"] = st.selectbox("Symbol", options=symbols, index=0, key="chart_symbol_widget_compact")
        st.session_state["chart_symbol"] = st.session_state.get("chart_symbol_widget_compact", st.session_state["chart_symbol"])
        load = st.button("Load", key="load_chart_compact")

    with c2:
        # compact date inputs; default start = 2022-01-01, end = today
        start_date = st.date_input("", value=st.session_state["chart_start"], key="chart_start_compact", label_visibility="collapsed")
        end_date = st.date_input("", value=st.session_state["chart_end"], key="chart_end_compact", label_visibility="collapsed")
        # mirror into canonical keys for backwards compatibility
        st.session_state["chart_start"] = st.session_state.get("chart_start_compact", st.session_state["chart_start"])
        st.session_state["chart_end"] = st.session_state.get("chart_end_compact", st.session_state["chart_end"])

    # ---------- Load and render (compact) ----------
    if load:
        # normalize start/end into datetimes
        s = st.session_state.get("chart_start")
        e = st.session_state.get("chart_end")
        if isinstance(s, datetime):
            start_dt = s
        else:
            start_dt = datetime.combine(s, datetime.min.time())
        if isinstance(e, datetime):
            end_dt = e
        else:
            end_dt = datetime.combine(e, datetime.min.time())

        if start_dt > end_dt:
            st.error("Start date must be on or before End date.")
        else:
            sym = st.session_state["chart_symbol"]
            interval = st.session_state.get("chart_interval", "1d")
            url = f"{api_host}/api/ohlc/{sym}?start={start_dt.strftime('%Y-%m-%d')}&end={end_dt.strftime('%Y-%m-%d')}&interval={interval}"

            try:
                resp = requests.get(url, timeout=30)
            except requests.exceptions.Timeout:
                st.error("Request timed out. Try again.")
                resp = None
            except Exception as e:
                st.error(f"Failed to call API: {e}")
                resp = None

            if resp is None:
                pass
            elif resp.status_code != 200:
                st.error(f"API error {resp.status_code}: {resp.text}")
            else:
                payload = resp.json()
                timestamps = payload.get("timestamps", [])
                if not timestamps:
                    st.warning("No data for this date range.")
                else:
                    pdf = pd.DataFrame({
                        "timestamp": pd.to_datetime(payload["timestamps"]),
                        "open": payload.get("open", []),
                        "high": payload.get("high", []),
                        "low": payload.get("low", []),
                        "close": payload.get("close", []),
                        "volume": payload.get("volume", [None] * len(timestamps))
                    }).sort_values("timestamp").reset_index(drop=True)

                    # compact candlestick
                    fig = go.Figure()
                    fig.add_trace(go.Candlestick(
                        x=pdf["timestamp"], open=pdf["open"], high=pdf["high"],
                        low=pdf["low"], close=pdf["close"], name=sym,
                        increasing=dict(line=dict(color="#16a34a")),
                        decreasing=dict(line=dict(color="#ef4444"))
                    ))
                    # compact volume overlay if present
                    if pdf["volume"].notna().any():
                        fig.add_trace(go.Bar(x=pdf["timestamp"], y=pdf["volume"], yaxis="y2", name="Volume", opacity=0.25))
                        fig.update_layout(yaxis2=dict(overlaying='y', side='right', showgrid=False, position=1))
                    # reduced height to save vertical space
                    fig.update_layout(xaxis_rangeslider_visible=False,
                                      title=f"{sym} • {start_dt.strftime('%Y-%m-%d')}",
                                      height=400, margin=dict(t=30,b=10,l=10,r=10),
                                      paper_bgcolor='rgba(0,0,0,0)', plot_bgcolor='rgba(0,0,0,0)')
                    st.plotly_chart(fig, use_container_width=True)

                    # compact KPI row (single line)
                    first_price = pdf.iloc[0]["open"]
                    last_price = pdf.iloc[-1]["close"]
                    high_price = float(pdf["high"].max())
                    low_price = float(pdf["low"].min())
                    pct_change = (last_price - first_price) / first_price * 100 if first_price != 0 else 0.0
                    avg_vol = int(pdf["volume"].dropna().mean()) if pdf["volume"].dropna().shape[0] else None

                    k1, k2, k3, k4 = st.columns([1,1,1,1], gap="small")
                    k1.metric("End", f"{last_price:.2f}", delta=f"{pct_change:.2f}%")
                    k2.metric("High", f"{high_price:.2f}")
                    k3.metric("Low", f"{low_price:.2f}")
                    k4.metric("Avg Vol", f"{avg_vol:,}" if avg_vol is not None else "—")

                    # Price table inside an expander to keep page short
                    with st.expander("Price table (selected range)", expanded=False):
                        display_pdf = pdf.copy()
                        try:
                            if pd.api.types.is_datetime64tz_dtype(display_pdf["timestamp"].dtype):
                                display_pdf["timestamp"] = display_pdf["timestamp"].dt.tz_convert("UTC").dt.tz_localize(None)
                            else:
                                display_pdf["timestamp"] = display_pdf["timestamp"].dt.tz_localize(None)
                        except Exception:
                            display_pdf["timestamp"] = display_pdf["timestamp"].astype(str)
                        display_pdf["timestamp"] = pd.to_datetime(display_pdf["timestamp"])
                        display_pdf["timestamp"] = display_pdf["timestamp"].dt.strftime("%Y-%m-%d %H:%M:%S")
                        # show smaller table height to reduce scrolling
                        st.dataframe(display_pdf, use_container_width=True, height=220)

                        # compact downloads
                        csv_bytes = pdf.to_csv(index=False).encode("utf-8")
                        export_pdf = pdf.copy()
                        try:
                            if pd.api.types.is_datetime64tz_dtype(export_pdf["timestamp"].dtype):
                                export_pdf["timestamp"] = export_pdf["timestamp"].dt.tz_convert("UTC").dt.tz_localize(None)
                            else:
                                export_pdf["timestamp"] = export_pdf["timestamp"].dt.tz_localize(None)
                        except Exception:
                            export_pdf["timestamp"] = export_pdf["timestamp"].astype(str)
                        excel_buf = io.BytesIO()
                        with pd.ExcelWriter(excel_buf, engine="openpyxl", datetime_format="yyyy-mm-dd HH:MM:SS") as writer:
                            export_pdf.to_excel(writer, index=False, sheet_name="prices")
                        excel_bytes = excel_buf.getvalue()

                        dl1, dl2 = st.columns([1,1], gap="small")
                        with dl1:
                            st.download_button("CSV", data=csv_bytes,
                                               file_name=f"{sym}_{start_dt.strftime('%Y%m%d')}.csv",
                                               mime="text/csv", key="dl_csv_compact")
                        with dl2:
                            st.download_button("Excel", data=excel_bytes,
                                               file_name=f"{sym}_{start_dt.strftime('%Y%m%d')}.xlsx",
                                               mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", key="dl_xlsx_compact")

                    # Quarterly analysis inside collapsed area to avoid extra scroll
                    with st.expander("Quarterly Analysis ", expanded=False):
                        # request extra historical data if needed for quarterly
                        try:
                            from dateutil.relativedelta import relativedelta
                            hist_start_dt = start_dt - relativedelta(years=2, months=3)
                        except Exception:
                            hist_start_dt = start_dt - timedelta(days=int(365 * 2.25))
                        hist_start_str = hist_start_dt.strftime("%Y-%m-%d")
                        # decide if we need extra fetch
                        need_extra_fetch = True
                        try:
                            pdf_min_ts = pd.to_datetime(pdf["timestamp"].min())
                            if pdf_min_ts <= pd.to_datetime(hist_start_str):
                                need_extra_fetch = False
                        except Exception:
                            need_extra_fetch = True

                        if need_extra_fetch:
                            hist_url = f"{api_host}/api/ohlc/{sym}?start={hist_start_str}&end={end_dt.strftime('%Y-%m-%d')}&interval=1d"
                            try:
                                hist_resp = requests.get(hist_url, timeout=30)
                                if hist_resp.status_code == 200:
                                    hist_payload = hist_resp.json()
                                    h_timestamps = hist_payload.get("timestamps", [])
                                    if h_timestamps:
                                        hist_pdf = pd.DataFrame({
                                            "timestamp": pd.to_datetime(hist_payload["timestamps"]),
                                            "close": hist_payload.get("close", [])
                                        }).sort_values("timestamp").reset_index(drop=True)
                                        quarter_input_df = hist_pdf.rename(columns={'timestamp': 'Date', 'close': 'Close'})
                                    else:
                                        quarter_input_df = pdf[['timestamp', 'close']].rename(columns={'timestamp': 'Date', 'close': 'Close'})
                                else:
                                    quarter_input_df = pdf[['timestamp', 'close']].rename(columns={'timestamp': 'Date', 'close': 'Close'})
                            except Exception:
                                quarter_input_df = pdf[['timestamp', 'close']].rename(columns={'timestamp': 'Date', 'close': 'Close'})
                        else:
                            quarter_input_df = pdf[['timestamp', 'close']].rename(columns={'timestamp': 'Date', 'close': 'Close'})

                        # attempt to use render_quarterly_ui, fallback to quick tiles
                        try:
                            render_quarterly_ui(sym, quarter_input_df, container=None)
                        except Exception:
                            try:
                                pivot, _ = compute_quarterly_returns(quarter_input_df.rename(columns={'Date':'Date','Close':'Close'}))
                                if not pivot.empty:
                                    quarters = ['Q1','Q2','Q3','Q4']
                                    qcols = st.columns(4, gap="small")
                                    for i, q in enumerate(quarters):
                                        arr = pivot[q].dropna().astype(float).values if q in pivot.columns else []
                                        avg = float(np.nanmean(arr)) if len(arr) else None
                                        qcols[i].markdown(f"**{q}**")
                                        qcols[i].markdown(f"{(f'{avg:.2f}%') if avg is not None else '—'}")
                                        if len(arr):
                                            fig_sp = small_sparkline(arr, height=36)
                                            qcols[i].plotly_chart(fig_sp, use_container_width=True)
                                else:
                                    st.info("Not enough data for quarterly analysis.")
                            except Exception as e:
                                st.error(f"Quarterly analysis failed: {e}")
