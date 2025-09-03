# app.py - Optimized for deployment
import io
import os
import streamlit as st
import pandas as pd
from pandas.api.types import CategoricalDtype
from datetime import datetime
from zoneinfo import ZoneInfo
import time
import logging
from data_service_v2 import get_most_active_equity_stocks_by_value, get_most_active_equity_stocks_by_volume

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

# Custom CSS for better performance and UI
st.markdown("""
<style>
    .stProgress .st-bo {
        background-color: #00ff00;
    }
    .metric-container {
        background-color: #f0f2f6;
        padding: 1rem;
        border-radius: 10px;
        margin: 0.5rem 0;
    }
    .stSelectbox > div > div > select {
        background-color: #ffffff;
    }
</style>
""", unsafe_allow_html=True)

# Cache functions for better performance
@st.cache_data(ttl=300, show_spinner=False)  # 5 minutes cache
def cached_load_symbol_sets():
    """Cache symbol sets for 5 minutes"""
    try:
        return load_symbol_sets()
    except Exception as e:
        logger.error(f"Error loading symbol sets: {e}")
        st.error("Failed to load symbol sets. Please refresh the page.")
        return [], []

@st.cache_data(ttl=300, show_spinner=False)
def cached_load_mcap_cache(cache_path: str):
    """Cache market cap data for 5 minutes"""
    try:
        if os.path.exists(cache_path):
            return load_mcap_cache(cache_path)
        return None
    except Exception as e:
        logger.error(f"Error loading market cap cache: {e}")
        return None

# In app.py, reduce cache time for live data to match our 30-second cache
@st.cache_data(ttl=30, show_spinner=False)  # Changed from 120 to 30
def cached_fetch_rows(symbols, mcap_cache=None, max_workers=8, force_refresh=False):
    return fetch_rows(symbols, mcap_cache=mcap_cache, max_workers=max_workers, 
                     timeout_per=12.0, force_refresh=force_refresh)  # Increased timeout

@st.cache_data(ttl=600, show_spinner=False)  # 10 minutes cache
def cached_fetch_dividends(days_ahead: int = 90):
    """Cache dividend data for 10 minutes"""
    try:
        return fetch_dividends_from_today(days_ahead=days_ahead)
    except Exception as e:
        logger.error(f"Error fetching dividends: {e}")
        st.error("Failed to fetch dividend data.")
        return []

@st.cache_data(ttl=600, show_spinner=False)  # 10 minutes cache
def cached_fetch_agms(days_ahead: int = 90):
    """Cache AGM data for 10 minutes"""
    try:
        return fetch_agms_from_today(days_ahead=days_ahead)
    except Exception as e:
        logger.error(f"Error fetching AGMs: {e}")
        st.error("Failed to fetch AGM data.")
        return []

# Initialize session state
if 'last_refresh' not in st.session_state:
    st.session_state.last_refresh = None
if 'last_dataset' not in st.session_state:
    st.session_state.last_dataset = None

# Main app
st.title(" NSE — Large Caps & Candidates")
st.caption("Real-time NSE stock analysis • Optimized for team use")

# Add status indicator
col1, col2, col3 = st.columns([2, 1, 1])
with col2:
    if st.session_state.last_refresh:
        st.success(f"✅ Last updated: {st.session_state.last_refresh}")
with col3:
    current_time = datetime.now(IST).strftime("%H:%M:%S IST")
    st.info(f"🕒 {current_time}")

# Tabs
tabs = st.tabs(["📊 Stocks", "💰 Dividends", "🏛️ AGMs", "📈 Volume Leaders", "💸 Value Leaders"])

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
            (datetime.now() - st.session_state.last_refresh).seconds > 300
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
            
            if not df.empty:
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
    
    if df.empty and symbols:
        st.warning("📊 No data available yet. Click 'Refresh Data' to load stock information.")
        st.stop()
    elif df.empty:
        st.error("❌ No symbols found for the selected dataset.")
        st.stop()

    # Process dataframe
    df = df.copy()
    df["Sector"] = (
        df["Sector"]
        .astype(str)
        .str.strip()
        .replace({"None": "Unknown", "nan": "Unknown"})
    )

    # PE Slab ordering
    slab_order = ["0-10","10-20","20-30","30-40","40-50","50-100","100+"]
    df["PE Slab"] = df["PE Slab"].astype(CategoricalDtype(slab_order, ordered=True))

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
        sort_options = ["Name", "Market Cap", "PE", "Change%"]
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
    else:
        view = view.sort_values(["Name"], ascending=[ascending], na_position="last")

    # Column selection for display
    display_cols = [
        "Symbol", "Name", "MarketCap", "CMP", "PE", "PE Slab",
        "52WH", "52WL", "VWAP", "TradeVolume", "Change%",
        "Public Holding %", "Promotor Holding %", "Promotor Pledge %", "Sector"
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

    st.caption("📊 **Data includes**: Market Cap, Current Price, PE Ratio, 52-week High/Low, Volume, Holdings, and more")

# ============== TAB 2: Dividends ==============
with tabs[1]:
    st.subheader("💰 Dividends — Large Caps")
    
    days_ahead = st.slider("📅 Days ahead", min_value=7, max_value=120, value=90, step=7)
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
        st.code(", ".join(sym_set), language="text")
        
        # Table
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
    
    days_ahead = st.slider("📅 Days ahead", min_value=7, max_value=120, value=90, step=7, key="agm_days")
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
        
        # Table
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
# Fixed section - replace the tabs definition and usage in your app.py

# Tabs - CORRECTED: Add the new tabs to the definition
tabs = st.tabs(["📊 Stocks", "💰 Dividends", "🏛️ AGMs", "📈 Volume Leaders", "💸 Value Leaders"])

# ============== TAB 1: Stocks ==============
with tabs[0]:
    # ... (keep all your existing stocks tab code unchanged) ...
    pass

# ============== TAB 2: Dividends ==============
with tabs[1]:
    # ... (keep all your existing dividends tab code unchanged) ...
    pass

# ============== TAB 3: AGMs ==============
with tabs[2]:
    # ... (keep all your existing AGMs tab code unchanged) ...
    pass

# ============== TAB 4: Most Active by Volume - CORRECTED ==============
with tabs[3]:  # Most Active by Volume - FIXED: proper indentation and tab index
    st.subheader("📈 Most Active Equity Stocks by Volume")
    st.caption("Top equity stocks by trading volume in the current session")
    
    col1, col2 = st.columns([1, 3])
    with col1:
        if st.button("🔄 Refresh Volume Data", type="primary"):
            with st.spinner("📡 Fetching volume leaders..."):
                try:
                    df_vol = get_most_active_equity_stocks_by_volume()
                    if not df_vol.empty:
                        st.session_state['volume_data'] = df_vol
                        st.session_state['volume_last_refresh'] = datetime.now()
                        st.success(f"✅ Loaded {len(df_vol)} stocks")
                    else:
                        st.error("❌ No volume data received")
                except Exception as e:
                    st.error(f"❌ Failed to fetch volume data: {str(e)}")
                    logger.error(f"Volume data fetch error: {e}")

    # Display cached data if available
    if 'volume_data' in st.session_state:
        df_vol = st.session_state['volume_data']
        
        # Show last refresh time
        if 'volume_last_refresh' in st.session_state:
            st.caption(f"📅 Last updated: {st.session_state['volume_last_refresh'].strftime('%H:%M:%S IST')}")
        
        # Display the data
        st.dataframe(df_vol, use_container_width=True, hide_index=True, height=400)
        
        # Download option
        if not df_vol.empty:
            csv_bytes = df_vol.to_csv(index=False).encode("utf-8")
            st.download_button(
                "📥 Download Volume Leaders CSV",
                data=csv_bytes,
                file_name=f"most_active_volume_{datetime.now(IST).strftime('%Y%m%d_%H%M%S')}.csv",
                mime="text/csv"
            )
    else:
        st.info("📊 Click 'Refresh Volume Data' to load the most active stocks by volume")

# ============== TAB 5: Most Active by Value - CORRECTED ==============  
with tabs[4]:  # Most Active by Value - FIXED: proper indentation and tab index
    st.subheader("💸 Most Active Equity Stocks by Value")
    st.caption("Top equity stocks by trading value (turnover) in the current session")
    
    col1, col2 = st.columns([1, 3])
    with col1:
        if st.button("🔄 Refresh Value Data", type="primary"):
            with st.spinner("📡 Fetching value leaders..."):
                try:
                    df_val = get_most_active_equity_stocks_by_value()
                    if not df_val.empty:
                        st.session_state['value_data'] = df_val
                        st.session_state['value_last_refresh'] = datetime.now()
                        st.success(f"✅ Loaded {len(df_val)} stocks")
                    else:
                        st.error("❌ No value data received")
                except Exception as e:
                    st.error(f"❌ Failed to fetch value data: {str(e)}")
                    logger.error(f"Value data fetch error: {e}")

    # Display cached data if available
    if 'value_data' in st.session_state:
        df_val = st.session_state['value_data']
        
        # Show last refresh time
        if 'value_last_refresh' in st.session_state:
            st.caption(f"📅 Last updated: {st.session_state['value_last_refresh'].strftime('%H:%M:%S IST')}")
        
        # Display the data
        st.dataframe(df_val, use_container_width=True, hide_index=True, height=400)
        
        # Download option
        if not df_val.empty:
            csv_bytes = df_val.to_csv(index=False).encode("utf-8")
            st.download_button(
                "📥 Download Value Leaders CSV", 
                data=csv_bytes,
                file_name=f"most_active_value_{datetime.now(IST).strftime('%Y%m%d_%H%M%S')}.csv",
                mime="text/csv"
            )
    else:
        st.info("📊 Click 'Refresh Value Data' to load the most active stocks by value")

# Footer (keep your existing footer)
st.markdown("---")
st.caption("🔒 Internal Tool • 📊 Data from NSE • ⚡ Optimized for Performance")