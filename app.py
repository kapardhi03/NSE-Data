# app.py - Optimized for deployment (updated for new data_service_v2)
import io
import os
import streamlit as st
import pandas as pd
from pandas.api.types import CategoricalDtype
from datetime import datetime
from zoneinfo import ZoneInfo
import time
import logging
from typing import Sequence, Tuple, Optional

# Configure logging for production
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

# Import your data service
from data_service_v2 import (
    load_symbol_sets,
    load_mcap_cache,
    fetch_rows,
    fetch_dividends_from_today,
    fetch_agms_from_today,
)

IST = ZoneInfo("Asia/Kolkata")

# Page configuration
st.set_page_config(
    page_title="NSE — Large Caps & Candidates",
    layout="wide",
    initial_sidebar_state="collapsed",
    menu_items={
        'About': "NSE Stock Analysis Tool - Internal Use Only"
    }
)

# Custom CSS
st.markdown("""
<style>
    .stProgress .st-bo { background-color: #00ff00; }
    .metric-container {
        background-color: #f0f2f6;
        padding: 1rem;
        border-radius: 10px;
        margin: 0.5rem 0;
    }
</style>
""", unsafe_allow_html=True)

# -----------------------
# Cached helpers / resources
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

# Use an inner cached function that takes a tuple for symbols (tuples hash reliably)
@st.cache_data(ttl=120, show_spinner=False)
def _cached_fetch_rows_impl(symbols_tuple: Tuple[str, ...],
                            mcap_cache: Optional[dict],
                            max_workers: int,
                            force_refresh: bool):
    """
    Internal cached implementation that accepts a tuple (hashable) for Streamlit caching.
    """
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
    """
    Wrapper that converts symbols -> tuple and calls the cached implementation.
    """
    if symbols is None:
        symbols = []
    # Normalize to list of strings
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

# NSE client resource (still useful for Rise-in-OI)
@st.cache_resource
def get_nse_client():
    from NseUtility import NseUtils
    return NseUtils()

@st.cache_data(ttl=300, show_spinner=False)
def cached_fetch_rise_in_oi():
    """Fetch Rise-in-OI data (symbols only, both RIP and SIP)"""
    try:
        w = get_nse_client()
        data = w.get_oi_spurts()  # returns dict of lists of strings

        if not data:
            return {"RIOIRIP": [], "RIOISIP": []}

        def dedupe(symbols):
            seen = set()
            result = []
            for sym in (symbols or []):
                if sym and sym not in seen:
                    seen.add(sym)
                    result.append(sym)
            return result

        return {
            "RIOIRIP": dedupe(data.get("RIOIRIP", [])),
            "RIOISIP": dedupe(data.get("RIOISIP", [])),
        }

    except Exception as e:
        logger.error(f"Error fetching Rise in OI: {e}")
        return {"RIOIRIP": [], "RIOISIP": []}

# -----------------------
# Session state init
# -----------------------
if 'last_refresh' not in st.session_state:
    st.session_state.last_refresh = None
if 'last_dataset' not in st.session_state:
    st.session_state.last_dataset = None

# -----------------------
# Main UI
# -----------------------
st.title("NSE — Large Caps & Candidates")
st.caption("Real-time NSE stock analysis • Optimized for team use")

# Status bar
col1, col2, col3 = st.columns([2, 1, 1])
with col2:
    if st.session_state.last_refresh:
        st.success(f"✅ Last updated: {st.session_state.last_refresh}")
with col3:
    st.info(f"🕒 {datetime.now(IST).strftime('%H:%M:%S IST')}")

# Tabs
tabs = st.tabs(["📊 Stocks", "💰 Dividends", "🏛️ AGMs", "📈 Buildup"])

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
        sort_options = ["Name", "Grahams", "Market Cap", "PE", "Change%"]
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
    elif sort_by == "Grahams":
        view = view.dropna(subset=["Graham's Value", "CMP"]).copy()
        view["Margin"] = view["CMP"] - view["Graham's Value"]
        view = view[view["Margin"] < 0]
        view = view.sort_values(["Margin"], ascending=[ascending], na_position="last")
    else:
        view = view.sort_values(["Name"], ascending=[ascending], na_position="last")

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
        "Symbol", "Name", "MarketCap", "CMP", "eps","EPS_TTM", "Growth", "Graham's Value",
        "PE", "PE Slab", "52WH", "52WL", "VWAP", "TradeVolume", "Change%",
        "Public Holding %", "Promotor Holding %", "Promotor Pledge %",
        "Sector", "Status"
    ]

    view = view.reindex(columns=[c for c in display_cols if c in view.columns])

    # Display results
    st.subheader(f"📈 Stock Data {f'— {chosen_sector}' if chosen_sector != 'All Sectors' else ''}")
    st.dataframe(
        view, 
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

# Footer
st.markdown("---")
st.caption("🔒 Internal Tool • 📊 Data from NSE • ⚡ Optimized for Performance")
