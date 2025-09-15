# app.py
# Streamlit UI — Left-side selector: "Data" and "Charts"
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


# -----------------------
# Header always shown
# -----------------------
st.title("NSE — Large Caps & Candidates")
st.caption("Real-time NSE stock analysis • Optimized for team use")

col1, col2, col3 = st.columns([2,1,1])


# -----------------------
# Mode: Data (original app UI preserved)
# -----------------------
if mode == "Data":

    # Tabs
    tabs = st.tabs(["📊 Stocks", "💰 Dividends", "🏛️ AGMs", "📈 Buildup", "📰 News", "🔄 MAE/MAD"])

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
            sort_options = ["Symbol", "Grahams", "Market Cap", "PE", "Change%", "CValuation%"]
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
            "Symbol", "MarketCap", "CMP", "eps","EPS_TTM", "Growth", "Graham's Value",
            "PE", "PE Slab", "52WH", "52WL", "VWAP", "TradeVolume", "Change%", "CValuation%",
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

        # ============== TAB 5: News (Compact) ==============
    
    # ============== TAB 5: News ====================
    with tabs[4]:

        import requests
        import datetime
        from datetime import datetime
        import plotly.graph_objects as go
        import pandas as pd

        st.markdown("### 📰 News")
        ALLOWED_SECTORS = [
            "Top Indian Market News",
            "Financial Services", "Banking", "Automobile", "Fast Moving Consumer Goods", "Pharma",
            "Information Technology", "Oil Gas and Consumable Fuels", "Power", "Energy"
        ]

        col_s1, col_s2, col_s3 = st.columns([3,1,2])
        with col_s1:
            chosen_sector = st.selectbox("Choose sector", ALLOWED_SECTORS, index=0)
        with col_s2:
            fetch_sector_news_btn = st.button("🔎 Fetch Sector News")
        with col_s3:
            # runtime params for provider
            # Default is empty (no filter). Only valid codes will be passed to backend.
            country_choice = st.selectbox("Country", ["", "IN", "US", "GB"], index=0, format_func=lambda x: ("No country filter" if x == "" else x))
            time_choice = st.selectbox("Time window", ["anytime", "day", "hour"], index=0)
            lang_choice = st.selectbox("Language", ["en", "hi", "es"], index=0)

        # Sources priority selector (multi-select)
        DEFAULT_SOURCES = [
            "www.bloomberg.com",
            "moneycontrol.com",
            "www.investing.com",
            "www.livemint.com",
            "www.reuters.com"
        ]
        chosen_sources = st.multiselect("Sources (priority order)", DEFAULT_SOURCES, default=DEFAULT_SOURCES)

        # session cache for sector payload
        if "last_sector_news" not in st.session_state:
            st.session_state["last_sector_news"] = {}
        if "last_sector_news_ts" not in st.session_state:
            st.session_state["last_sector_news_ts"] = {}

        # small helper: validate 2/3 letter country codes; returns None if invalid/empty
        def _normalize_country(c: Optional[str]) -> Optional[str]:
            if not c:
                return None
            s = str(c).strip()
            if len(s) in (2, 3) and s.isalpha():
                return s.upper()
            return None

        # Fetch sector news on demand
        if fetch_sector_news_btn or chosen_sector not in st.session_state["last_sector_news"]:
            with st.spinner(f"Fetching news for '{chosen_sector}'..."):
                api_host = os.environ.get("MY_API_HOST", "http://localhost:8000")
                try:
                    country_param = _normalize_country(country_choice)
                    params = {
                        "sector": chosen_sector,
                        "max_results": 10,
                        "time_published": time_choice,
                        "lang": lang_choice
                    }
                    # only include country if valid
                    if country_param:
                        params["country"] = country_param
                    if chosen_sources:
                        params["sources"] = ",".join(chosen_sources)

                    resp = requests.get(f"{api_host}/api/news/sector", params=params, timeout=30)
                    # Defensive: try to parse JSON even on non-200 for debugging
                    parsed = None
                    try:
                        parsed = resp.json()
                    except Exception:
                        parsed = None

                    if resp.status_code == 200:
                        # backend returns either { sector: payload } or payload directly
                        payload = None
                        if isinstance(parsed, dict):
                            payload = parsed.get(chosen_sector) or parsed
                        else:
                            payload = parsed

                        # Always store the payload (even if empty) for later inspection
                        st.session_state["last_sector_news"][chosen_sector] = payload
                        st.session_state["last_sector_news_ts"][chosen_sector] = datetime.now(IST)

                        # If payload is empty or contains no 'news' items, surface a helpful message
                        if not payload:
                            st.warning("Backend returned an empty payload for this sector. See debug payload below.")
                            st.json(parsed or {"raw_text": resp.text[:2000]})
                        else:
                            # If backend returned an error field, show it
                            if isinstance(payload, dict) and payload.get("error"):
                                st.error(f"Backend error: {payload.get('error')}")
                                st.json(payload)
                            else:
                                # If news list empty, show a warning but still render existing UI blocks
                                news_items = payload.get("news") or payload.get("articles") or []
                                if not news_items:
                                    st.warning("No news items returned by backend for this sector. Backend payload shown for debugging.")
                                    st.json(payload)
                                # otherwise everything will render below as normal
                    else:
                        # Non-200: show status & body for debugging
                        st.error(f"Failed to fetch: {resp.status_code}")
                        if parsed:
                            st.json(parsed)
                        else:
                            st.text(resp.text[:2000])
                        # store whatever we got
                        st.session_state["last_sector_news"][chosen_sector] = parsed or {"raw_text": resp.text}
                        st.session_state["last_sector_news_ts"][chosen_sector] = datetime.now(IST)
                        st.stop()
                except Exception as e:
                    st.error(f"Error fetching sector news: {e}")
                    st.stop()

        sector_payload = st.session_state["last_sector_news"].get(chosen_sector)
        if not sector_payload:
            st.info("No sector news available yet. Click 'Fetch Sector News'.")
        else:
            # Aggregated summary
            st.markdown("#### Summary")
            st.write(sector_payload.get("summary") or "No summary available.")

            # Sentiment object
            sentiment = sector_payload.get("sentiment", {}) or {}
            pol = sentiment.get("polarity", sentiment.get("Polarity", "neutral"))
            try:
                confidence = float(sentiment.get("confidence", sentiment.get("Confidence", 0.0) or 0.0))
            except Exception:
                confidence = 0.0
            reason = sentiment.get("reason", sentiment.get("Reason", "")) or ""
            evidence = sector_payload.get("evidence", []) or sector_payload.get("evidences", []) or []

            # Show reason + evidence
            st.markdown("##### Reason")
            if reason:
                st.write(reason)
            if evidence:
                for ev in evidence:
                    st.write(f"- {ev}")

            # --- Sentiment plotting (unchanged behaviour) ---
            # compute plotted valence exactly as before...
            val = None
            for k in ("score", "valence", "sentiment_score"):
                if k in sentiment:
                    val = sentiment[k]
                    break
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
                pol_lower = (pol or "neutral").lower()
                if pol_lower == "positive":
                    sentiment_pos = max(0.0, min(1.0, confidence))
                elif pol_lower == "negative":
                    sentiment_pos = max(0.0, min(1.0, 1.0 - confidence))
                else:
                    sentiment_pos = 0.5

            def _safe_html(s: str) -> str:
                return (str(s) or "").replace("<", "").replace(">", "").replace("\n", "<br>").strip()

            evidence_list = evidence if isinstance(evidence, (list, tuple)) else []
            ev_text = ""
            for ev in evidence_list[:3]:
                ev_text += f"- {_safe_html(ev)}<br>"

            hovertext = (
                f"<b>Plotted valence (0..1):</b> {sentiment_pos:.2f}<br>"
                f"<b>Polarity:</b> {pol.title()}<br>"
                f"<b>Confidence:</b> {confidence:.2f}<br>"
            )
            if reason:
                hovertext += f"<b>Reason:</b> {_safe_html(reason)}<br>"
            if ev_text:
                hovertext += f"<b>Evidence:</b><br>{ev_text}"

            # Plotting code kept identical to your prior implementation
            import plotly.graph_objects as go
            ruler_height_px = 120
            line_width_px = 1
            marker_size = 10
            glow_size = int(marker_size * 1.6)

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

            def _alpha_rgba(hexcol, alpha=0.25):
                hexcol = hexcol.lstrip('#')
                r, g, b = int(hexcol[0:2], 16), int(hexcol[2:4], 16), int(hexcol[4:6], 16)
                return f"rgba({r},{g},{b},{alpha})"

            mcolor = _interp_color(sentiment_pos)
            glow_color = _alpha_rgba(mcolor, 0.22)

            fig = go.Figure()
            ypos = 0.5

            fig.add_shape(
                type="line",
                x0=0, x1=1, y0=ypos, y1=ypos,
                line=dict(color="#c7cdd3", width=line_width_px),
                xref="x", yref="y"
            )

            ticks_y = ypos - 0.004
            tick_height = 0.008
            zone_defs = [
                {"x0": 0.0,  "x1": 0.33, "color": "#ef4444"},
                {"x0": 0.33, "x1": 0.66, "color": "#f97316"},
                {"x0": 0.66, "x1": 1.0,  "color": "#16a34a"},
            ]
            for z in zone_defs:
                fig.add_shape(
                    type="rect",
                    x0=z["x0"], x1=z["x1"], y0=ticks_y - tick_height, y1=ticks_y + tick_height,
                    fillcolor=z["color"], line_width=0, opacity=0.92,
                    xref="x", yref="y"
                )

            fig.add_trace(go.Scatter(
                x=[sentiment_pos], y=[ypos],
                mode="markers",
                marker=dict(size=glow_size, color=_alpha_rgba(mcolor, 0.20), opacity=0.95, line=dict(width=0)),
                hoverinfo="skip",
                showlegend=False
            ))

            fig.add_trace(go.Scatter(
                x=[sentiment_pos], y=[ypos],
                mode="markers+text",
                marker=dict(size=marker_size, symbol="diamond", color=mcolor, line=dict(width=0.5, color="rgba(0,0,0,0.18)")),
                text=[f"{sentiment_pos:.2f}"],
                textposition="top center",
                hovertemplate=hovertext,
                showlegend=False
            ))

            pol_label = "Positive" if pol == "positive" else "Negative" if pol == "negative" else "Neutral"
            fig.add_annotation(
                x=sentiment_pos, y=ypos + 0.14,
                text=f"{pol_label} • {sentiment_pos:.2f}",
                showarrow=False,
                font=dict(size=11, color="#0f172a"),
                bgcolor="#ffffff",
                bordercolor="#e6e6e6",
                borderwidth=1,
                borderpad=4,
                opacity=0.95,
                xanchor="center"
            )

            fig.update_xaxes(range=[0, 1], showticklabels=True, tickformat=".2f", title_text="Plotted valence (0 = very negative, 1 = very positive)")
            fig.update_yaxes(visible=False)
            fig.update_layout(height=ruler_height_px, margin=dict(l=6, r=6, t=6, b=6), plot_bgcolor="rgba(0,0,0,0)")

            st.plotly_chart(fig, use_container_width=True)

            # Badge + sentiment summary line
            color_label = "🟢 Positive" if pol == "positive" else "🔴 Negative" if pol == "negative" else "🟠 Neutral"
            st.markdown(f"**Sentiment:** {color_label}  — confidence {confidence:.2f}  • plotted valence {sentiment_pos:.2f}")

            # Top news list (images + titles + summary) — include article source
            st.markdown("#### Top news")
            news_items = sector_payload.get("news", []) or []

            def _find_image(n):
                for k in ("urlToImage", "image", "image_url", "cover", "thumbnail", "photo_url"):
                    if n.get(k):
                        return n.get(k)
                mm = n.get("multimedia") or n.get("media")
                if isinstance(mm, list) and mm:
                    first = mm[0]
                    if isinstance(first, dict):
                        return first.get("url") or first.get("uri")
                    if isinstance(first, str):
                        return first
                return None

            # If backend returned no news, show an informative message (payload already shown earlier)
            if not news_items:
                st.info("No news articles to display for this sector (backend returned zero items).")
            for n in news_items:
                title = n.get("title") or n.get("headline") or "Untitled"
                link = n.get("link") or n.get("url") or ""
                summary = n.get("summary") or n.get("description") or n.get("content") or ""
                src = n.get("source") or n.get("source_name") or ""
                date = n.get("date") or n.get("publishedAt") or ""
                time_str = n.get("time") or ""
                img = _find_image(n)

                col_img, col_text = st.columns([1, 5])
                with col_img:
                    if img:
                        try:
                            st.image(img, use_container_width=True)
                        except Exception:
                            st.write("")
                    else:
                        st.write("")

                with col_text:
                    if link:
                        st.markdown(f"**[{title}]({link})**")
                    else:
                        st.markdown(f"**{title}**")
                    if summary:
                        st.write(summary)
                    # show source explicitly
                    st.caption(f"{src} • {date} {time_str}")
                    st.markdown("---")

            # Download CSV
            df_news = pd.DataFrame(news_items)
            if not df_news.empty:
                csv_bytes = df_news.to_csv(index=False).encode("utf-8")
                st.download_button(
                    "Download Sector News CSV",
                    data=csv_bytes,
                    file_name=f"sector_news_{chosen_sector.replace(' ', '_')}_{datetime.now(IST).strftime('%Y%m%d_%H%M%S')}.csv",
                    mime="text/csv"
                )

        # Footer
        st.markdown("---")
        st.caption("🔒 Internal Tool • 📊 Data from NSE • ⚡ Optimized for Performance")

    # ========== TAB 6: Most Active Equities/Derivatives (three-column layout) ==========
    with tabs[5]:
        st.subheader("🔄 Most Active: Equities & Derivatives (side-by-side)")

        # Controls row (global)
        col_ctrl_left, col_ctrl_mid, col_ctrl_right = st.columns([3, 3, 3])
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
        # Cached fetchers (local to this file) - add if not already present
        @st.cache_data(ttl=300, show_spinner=False)
        def cached_fetch_most_active_equities(top_n: int = 10):
            try:
                client = get_nse_client()
                equities = client.most_active_equity_stocks_by_volume() or []
                # normalize and slice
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

        # Note: Your cached_fetch_derivatives_not_in_equities(top_n) is reused here.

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
        # Display columns side-by-side
        col_left, col_mid, col_right = st.columns([1, 1, 1], gap="large")

        # Left - Most active Equities
        with col_left:
            st.subheader("📈 MAE")
            if not equities_symbols:
                st.warning("No equities data yet. Click 'Refresh Equities'.")
            else:
                # st.metric("🔄 Found", len(equities_symbols))
                # st.metric("🎯 Requested", top_n_equities)
                if st.session_state.get("last_equities_refresh"):
                    st.metric("🕒 Last Updated", st.session_state["last_equities_refresh"].strftime("%H:%M:%S"))

                # Equities table
                df_eq = pd.DataFrame({"Symbol": equities_symbols})
                df_eq.index = range(1, len(df_eq) + 1)
                df_eq.index.name = "Rank"

                st.dataframe(
                    df_eq,
                    hide_index=False,
                    height=380,
                    width=300,
                    column_config={
                        "Symbol": st.column_config.TextColumn("Symbol")
                    }
                )
                st.caption("Top equity symbols by traded volume")
                st.code(", ".join(equities_symbols), language="text")

                # Downloads
                timestamp = datetime.now(IST).strftime('%Y%m%d_%H%M%S')
                csv_bytes = df_eq.to_csv(index=False).encode("utf-8")
                txt_bytes = "\n".join(equities_symbols).encode("utf-8")
                st.download_button("📄 Download Equities CSV", csv_bytes, file_name=f"most_active_equities_{top_n_equities}_{timestamp}.csv", mime="text/csv")
                # st.download_button("📝 Download Equities TXT", txt_bytes, file_name=f"most_active_equities_{top_n_equities}_{timestamp}.txt", mime="text/plain")

        # Middle - Most active Derivatives
        with col_mid:
            st.subheader("📉 MAD")
            if not derivatives_symbols:
                st.warning("No derivatives data yet. Click 'Refresh Derivatives'.")
            else:
                # st.metric("🔄 Found", len(derivatives_symbols))
                # st.metric("🎯 Requested", top_n_derivatives)
                if st.session_state.get("last_derivatives_refresh_mid"):
                    st.metric("🕒 Last Updated", st.session_state["last_derivatives_refresh_mid"].strftime("%H:%M:%S"))

                # Derivatives table
                df_der = pd.DataFrame({"Symbol": derivatives_symbols})
                df_der.index = range(1, len(df_der) + 1)
                df_der.index.name = "Rank"

                st.dataframe(
                    df_der,
                    hide_index=False,
                    height=380,
                    width=300,
                    column_config={
                        "Symbol": st.column_config.TextColumn("Symbol")
                    }
                )
                st.caption("Most active underlying derivatives (by turnover)")
                st.code(", ".join(derivatives_symbols), language="text")

                # Downloads
                timestamp = datetime.now(IST).strftime('%Y%m%d_%H%M%S')
                csv_bytes = df_der.to_csv(index=False).encode("utf-8")
                txt_bytes = "\n".join(derivatives_symbols).encode("utf-8")
                st.download_button("📄 Download Derivatives CSV", csv_bytes, file_name=f"most_active_derivatives_{top_n_derivatives}_{timestamp}.csv", mime="text/csv")
                # st.download_button("📝 Download Derivatives TXT", txt_bytes, file_name=f"most_active_derivatives_{top_n_derivatives}_{timestamp}.txt", mime="text/plain")

        # Right - Most active derivatives NOT in top equities
        with col_right:
            st.subheader("📊 D(-)M")
            if not deriv_not_in_eq_symbols:
                st.warning("No data yet. Click 'Refresh Derivatives (not in equities)'.")
            else:
                # st.metric("🔄 Found", len(deriv_not_in_eq_symbols))
                # st.metric("🎯 Requested", top_n_deriv_not_in_eq)
                if st.session_state.get("last_deriv_not_in_eq_refresh"):
                    st.metric("🕒 Last Updated", st.session_state["last_deriv_not_in_eq_refresh"].strftime("%H:%M:%S"))

                df_der_not_eq = pd.DataFrame({"Symbol": deriv_not_in_eq_symbols})
                df_der_not_eq.index = range(1, len(df_der_not_eq) + 1)
                df_der_not_eq.index.name = "Rank"

                st.dataframe(
                    df_der_not_eq,
                    hide_index=False,
                    height=380,
                    width=300,
                    column_config={
                        "Symbol": st.column_config.TextColumn("Symbol")
                    }
                )

                st.caption("Derivatives filtered against top equities (top 10 by volume).")
                st.code(", ".join(deriv_not_in_eq_symbols), language="text")

                # Downloads
                timestamp = datetime.now(IST).strftime('%Y%m%d_%H%M%S')
                csv_bytes = df_der_not_eq.to_csv(index=False).encode("utf-8")
                txt_bytes = "\n".join(deriv_not_in_eq_symbols).encode("utf-8")
                st.download_button("📄 Download Filtered Derivatives CSV", csv_bytes, file_name=f"derivatives_not_in_equities_{top_n_deriv_not_in_eq}_{timestamp}.csv", mime="text/csv")
                # st.download_button("📝 Download Filtered Symbols TXT", txt_bytes, file_name=f"derivatives_not_in_equities_{top_n_deriv_not_in_eq}_{timestamp}.txt", mime="text/plain")

        st.caption("🔄 **Data Source**: NSE Most Active Underlying / Most Active Equity Stocks by Volume")
        st.markdown("---")


# -----------------------
# Mode: Analytics
# -----------------------
elif mode == "Analytics":
    import requests

    st.header("📊 Stock Analytics — Detailed View")
    api_host = os.environ.get("MY_API_HOST", "http://localhost:8000")

    # Symbol selector
    large_syms, _ = cached_load_symbol_sets()
    symbol = st.selectbox("Choose Symbol", large_syms)

    # Fetch news
    if st.session_state['batch_news'] and symbol in st.session_state['batch_news']:
        news_obj = st.session_state['batch_news'][symbol]
    else:
        if st.button("🔄 Refresh Symbol News") or f"{symbol}_news" not in st.session_state:
            resp = requests.get(f"{api_host}/api/news/symbol/{symbol}?model=gpt-4o-mini", timeout=120)
            st.session_state[f"{symbol}_news"] = resp.json()
        news_obj = st.session_state[f"{symbol}_news"].get(symbol, {})

    # ================= Custom CSS ==================
    st.markdown("""
    <style>
    .badge { padding:6px 14px; border-radius:999px; font-weight:700; display:inline-block; margin:10px 0; }
    .badge-positive { background:#16a34a; color:white; }
    .badge-negative { background:#dc2626; color:white; }
    .badge-neutral { background:#f97316; color:white; }
    .news-card {
        background:rgba(31,41,55,0.8); border-radius:10px; padding:12px;
        box-shadow:0px 2px 6px rgba(0,0,0,0.4);
        margin-bottom:12px; height:100%;
    }
    .news-title { font-weight:700; color:#e5e7eb; font-size:15px; margin-bottom:6px; }
    .news-summary { font-size:13px; color:#d1d5db; margin-bottom:8px; }
    .news-meta { font-size:11px; color:#9ca3af; }
    </style>
    """, unsafe_allow_html=True)

    # ================= Sentiment ==================
    # st.subheader("🧠 Sentiment Analysis")

    # pull objects from the news payload
    sentiment = news_obj.get("sentiment", {}) or {}
    polarity = sentiment.get("polarity", sentiment.get("Polarity", "neutral"))
    confidence = 0.0
    try:
        confidence = float(sentiment.get("confidence", sentiment.get("Confidence", 0.0) or 0.0))
    except Exception:
        confidence = 0.0
    
    reason = sentiment.get("reason", sentiment.get("Reason", "")) or ""
    evidence = news_obj.get("evidence", []) or sentiment.get("evidence", []) or []
    # -----------------------------
    # Compute plotted valence (0..1) — prefer explicit model score/valence
    # -----------------------------
    val = None
    for k in ("score", "valence", "sentiment_score"):
        if k in sentiment:
            val = sentiment[k]
            break
    try:
        val = float(val) if val is not None else None
    except Exception:
        val = None

    if val is not None:
        # if model returned a signed valence (-1..1), map to 0..1
        if -1.0 <= val <= 1.0:
            sentiment_pos = max(0.0, min(1.0, (val + 1.0) / 2.0))
        else:
            sentiment_pos = max(0.0, min(1.0, val))
    else:
        # fallback: use polarity + confidence
        pl = (polarity or "neutral").lower()
        if pl == "positive":
            sentiment_pos = max(0.0, min(1.0, confidence))
        elif pl == "negative":
            sentiment_pos = max(0.0, min(1.0, 1.0 - confidence))
        else:
            sentiment_pos = 0.5

    # sanitize small HTML strings for hover
    def _safe_html(s: str) -> str:
        return (str(s) or "").replace("<", "").replace(">", "").replace("\n", "<br>").strip()

    evidence_list = evidence if isinstance(evidence, (list, tuple)) else []
    ev_text = ""
    for ev in evidence_list[:3]:
        ev_text += f"- {_safe_html(ev)}<br>"

    hovertext = (
        f"<b>Plotted valence (0..1):</b> {sentiment_pos:.2f}<br>"
        f"<b>Polarity:</b> {polarity.title()}<br>"
        f"<b>Confidence:</b> {confidence:.2f}<br>"
    )
    if reason:
        hovertext += f"<b>Reason:</b> {_safe_html(reason)}<br>"
    if ev_text:
        hovertext += f"<b>Evidence:</b><br>{ev_text}"

    # -----------------------------
    # Render single thin line + diamond marker (plots valence, not confidence)
    # -----------------------------
    import plotly.graph_objects as go

    # visual tuning (compact)
    ruler_height_px = 120
    line_width_px = 1
    marker_size = 10
    glow_size = int(marker_size * 1.6)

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

    def _alpha_rgba(hexcol, alpha=0.25):
        hexcol = hexcol.lstrip('#')
        r, g, b = int(hexcol[0:2], 16), int(hexcol[2:4], 16), int(hexcol[4:6], 16)
        return f"rgba({r},{g},{b},{alpha})"

    mcolor = _interp_color(sentiment_pos)
    glow_color = _alpha_rgba(mcolor, 0.22)

    fig = go.Figure()
    ypos = 0.5

    # thin neutral guide line
    fig.add_shape(
        type="line",
        x0=0, x1=1, y0=ypos, y1=ypos,
        line=dict(color="#c7cdd3", width=line_width_px),
        xref="x", yref="y"
    )

    # small colored ticks under the line for context
    ticks_y = ypos - 0.004
    tick_height = 0.008
    zone_defs = [
        {"x0": 0.0,  "x1": 0.33, "color": "#ef4444"},
        {"x0": 0.33, "x1": 0.66, "color": "#f97316"},
        {"x0": 0.66, "x1": 1.0,  "color": "#16a34a"},
    ]
    for z in zone_defs:
        fig.add_shape(
            type="rect",
            x0=z["x0"], x1=z["x1"], y0=ticks_y - tick_height, y1=ticks_y + tick_height,
            fillcolor=z["color"], line_width=0, opacity=0.9,
            xref="x", yref="y"
        )

    # glow behind marker
    fig.add_trace(go.Scatter(
        x=[sentiment_pos], y=[ypos],
        mode="markers",
        marker=dict(size=glow_size, color=glow_color, opacity=0.9, line=dict(width=0)),
        hoverinfo="skip",
        showlegend=False
    ))

    # diamond marker (hover shows reason)
    fig.add_trace(go.Scatter(
        x=[sentiment_pos], y=[ypos],
        mode="markers+text",
        marker=dict(size=marker_size, symbol="diamond", color=mcolor, line=dict(width=0.5, color="rgba(0,0,0,0.18)")),
        text=[f"{sentiment_pos:.2f}"],
        textposition="top center",
        hovertemplate=hovertext,
        showlegend=False
    ))

    # annotation above marker
    pol_label = "Positive" if polarity == "positive" else "Negative" if polarity == "negative" else "Neutral"
    fig.add_annotation(
        x=sentiment_pos, y=ypos + 0.14,
        text=f"{pol_label} • {confidence:.2f}",
        showarrow=False,
        font=dict(size=11, color="#0f172a"),
        bgcolor="#ffffff",
        bordercolor="#e6e6e6",
        borderwidth=1,
        borderpad=4,
        opacity=0.95,
        xanchor="center"
    )

    fig.update_xaxes(range=[0, 1], showticklabels=True, tickformat=".2f", title_text="Plotted valence (0 = very negative, 1 = very positive)")
    fig.update_yaxes(visible=False)
    fig.update_layout(height=ruler_height_px, margin=dict(l=6, r=6, t=6, b=6), plot_bgcolor="rgba(0,0,0,0)")

    st.plotly_chart(fig, use_container_width=True)
    # badge (keeps your previous visual)
    # badge_class = "badge-positive" if polarity == "positive" else "badge-negative" if polarity == "negative" else "badge-neutral"
    # st.markdown(f"<span class='badge {badge_class}'>{polarity.title()} ({confidence:.2f})</span>", unsafe_allow_html=True)

    # --- Aggregated summary (if present) ---
    summary_text = news_obj.get("summary") or ""
    if summary_text:
        st.markdown("#### Summary")
        st.write(summary_text)

    # --- Reason + Evidence (text) ---
    

    st.markdown("##### Reason")
    if reason:
        st.write(reason)
    if evidence:
        for ev in evidence:
            st.write(f"- {ev}")

    # ================= end Sentiment block ==================


    # ================= News ==================
    st.subheader("📰 Latest News")
    news_items = news_obj.get("news", [])
    for i in range(0, len(news_items), 2):
        row = st.columns(2)
        for j in range(2):
            if i + j < len(news_items):
                n = news_items[i + j]
                row[j].markdown(f"""
                <div class="news-card">
                  <div class="news-title">{n['title']}</div>
                  <div class="news-summary">{n['summary']}</div>
                  <a href="{n['link']}" target="_blank" style="color:#38bdf8;font-size:12px">Read more</a><br>
                  <span class="news-meta">{n['date']} {n['time']}</span>
                </div>
                """, unsafe_allow_html=True)

    # ================= Quarterly Performance + Mini KPIs ==================
    st.subheader("📑 Quarterly Analysis")
    try:
        import numpy as np
        hist_url = f"{api_host}/api/ohlc/{symbol}?start=2020-01-01&end={datetime.now().strftime('%Y-%m-%d')}&interval=1d"
        resp = requests.get(hist_url, timeout=30)
        if resp.status_code == 200:
            payload = resp.json()
            pdf = pd.DataFrame({
                "Date": pd.to_datetime(payload["timestamps"]),
                "Close": payload.get("close", [])
            })
            pivot, _ = compute_quarterly_returns(pdf)
            if not pivot.empty:
                max_year = pivot.index.max()
                min_year = max_year - 2
                pivot_view = pivot.loc[(pivot.index >= min_year) & (pivot.index <= max_year)]
                st.caption(f"Showing last 3 fiscal years: {min_year} - {max_year}")

                left, right = st.columns([2,3])

                # ---- Left: Quarterly Table ----
                with left:
                    styled_df = pivot_view.copy().astype(float)
                    def style_func(v):
                        if pd.isna(v): return ''
                        color = '#15803d' if v > 0 else '#b91c1c'
                        return f'background:{color};color:white;text-align:center;font-size:13px;'
                    sty = styled_df.style.format("{:.2f}%").applymap(lambda v: style_func(v))
                    st.write(sty.to_html(), unsafe_allow_html=True)

                # ---- Right: Mini KPIs (side by side) ----
                with right:
                    cols = st.columns(4)
                    for idx, q in enumerate(['Q1','Q2','Q3','Q4']):
                        arr = pivot_view[q].dropna().astype(float).values if q in pivot_view.columns else []
                        avg = float(np.nanmean(arr)) if len(arr) else np.nan
                        color = "#16a34a" if not pd.isna(avg) and avg > 0 else "#dc2626"
                        cols[idx].markdown(
                            f"<div style='background:rgba(255,255,255,0.05);padding:6px;border-radius:6px;text-align:center'>"
                            f"<div style='font-size:11px;color:#9ca3af'>{q}</div>"
                            f"<div style='font-size:15px;font-weight:700;color:{color}'>{'%.2f%%'%avg if not pd.isna(avg) else '—'}</div>"
                            f"</div>",
                            unsafe_allow_html=True
                        )
            else:
                st.info("No quarterly data available.")
        else:
            st.warning("No price data available for quarterly analysis.")
    except Exception as e:
        st.error(f"Quarterly analysis failed: {e}")

    st.markdown("<div style='height:20px'></div>", unsafe_allow_html=True)

    # ================= Fundamentals (minimal) ==================
    fundamentals = load_fundamentals_cache().get(symbol, {})
    if fundamentals:
        st.subheader("Fundamentals")
        cols = st.columns(min(len(fundamentals), 6))  # max 6 per row
        for idx, (k, v) in enumerate(fundamentals.items()):
            cols[idx % 6].markdown(
                f"<div style='font-size:11px;color:#9ca3af'>{k}</div>"
                f"<div style='font-size:13px;font-weight:600;color:#e5e7eb'>{v}</div>",
                unsafe_allow_html=True
            )

# -----------------------
# Mode: Charts (dedicated page) -- REPLACE THIS BLOCK
# -----------------------
else:
    st.header("📈 Charts")
    st.caption("Select symbol + date-range. Chart and price table will show ONLY the selected date range (server-side filtered).")
    def get_local_ip():
        try:
            s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            s.connect(("8.8.8.8", 80))
            ip = s.getsockname()[0]
            s.close()
            return ip
        except Exception:
            return "127.0.0.1"
    # load symbols
    large_syms, cand_syms = cached_load_symbol_sets()
    raw_hosts = os.environ.get("MY_API_HOSTS", "")
    api_hosts = [h.strip() for h in raw_hosts.split(",") if h.strip()]
    api_host = st.sidebar.selectbox("Select API Host", api_hosts) if api_hosts else "http://localhost:8000"
    # st.write(api_hosts)

    import requests
    import plotly.graph_objects as go
    import socket


    # ensure session_state keys exist BEFORE creating widgets (avoids StreamlitAPIException)
    if "chart_start" not in st.session_state:
        st.session_state["chart_start"] = (datetime.now().date() - timedelta(days=90))
    if "chart_end" not in st.session_state:
        st.session_state["chart_end"] = datetime.now().date()
    if "chart_dataset" not in st.session_state:
        st.session_state["chart_dataset"] = "Large Caps"
    if "chart_symbol" not in st.session_state:
        # default safe symbol if available
        st.session_state["chart_symbol"] = (large_syms[0] if large_syms else "")

    # callbacks to update session_state safely
    def set_quick_30():
        st.session_state["chart_start"] = datetime.now().date() - timedelta(days=30)
        st.session_state["chart_end"] = datetime.now().date()

    def set_quick_90():
        st.session_state["chart_start"] = datetime.now().date() - timedelta(days=90)
        st.session_state["chart_end"] = datetime.now().date()

    def set_quick_1y():
        st.session_state["chart_start"] = datetime.now().date() - timedelta(days=365)
        st.session_state["chart_end"] = datetime.now().date()

    # Controls row
    st.markdown("### Chart Controls")
    ctr1, ctr2, ctr3, ctr4 = st.columns([3,3,2,2])

    with ctr1:
        st.session_state["chart_dataset"] = st.selectbox(
            "Dataset", ["Large Caps", "Candidates"],
            index=0 if st.session_state["chart_dataset"] == "Large Caps" else 1,
            key="chart_dataset_widget"  # widget has its own key; we mirror into session_state below
        )
        # Mirror widget to session_state (safe)
        # (streamlit automatically stores widget value in st.session_state under the widget key;
        # we read the widget value from st.session_state["chart_dataset_widget"] and set our app key.)
        st.session_state["chart_dataset"] = st.session_state.get("chart_dataset_widget", st.session_state["chart_dataset"])
        symbols = large_syms if st.session_state["chart_dataset"] == "Large Caps" else cand_syms
        if not symbols:
            st.warning("No symbols available for this dataset.")
            st.stop()

        # symbol selectbox; key distinct so we can read it
        st.session_state["chart_symbol"] = st.selectbox("Symbol", options=symbols, index=0, key="chart_symbol_widget")
        st.session_state["chart_symbol"] = st.session_state.get("chart_symbol_widget", st.session_state["chart_symbol"])

    with ctr2:
        # date widgets bound to session_state keys (they will update session_state automatically)
        start_date = st.date_input("Start date", value=st.session_state["chart_start"], key="chart_start")
        end_date = st.date_input("End date", value=st.session_state["chart_end"], key="chart_end")
        # user can edit these; values are in st.session_state["chart_start"] and ["chart_end"]

    # with ctr3:
    #     interval = st.selectbox("Interval", ["1d", "1w", "1mo"], index=0, key="chart_interval")

    # with ctr4:
    #     st.button("Quick 30d", on_click=set_quick_30, key="quick30")
    #     st.button("Quick 90d", on_click=set_quick_90, key="quick90")
    #     st.button("Quick 1y", on_click=set_quick_1y, key="quick1y")

    # Action row
    a1, a2 = st.columns([1,4])
    with a1:
        load = st.button("Load Chart", key="load_chart")
    with a2:
        refresh_api = st.button("Refresh API Cache", key="refresh_api")  # optional placeholder

    if refresh_api:
        st.info("API refresh requested (no client cache implemented).")

    # Use the authoritative values from session_state when loading
    if load:
        # validate dates (session_state stores date objects)
        start = st.session_state.get("chart_start")
        end = st.session_state.get("chart_end")
        if not isinstance(start, (datetime, )):
            start = st.session_state["chart_start"]
        if not isinstance(end, (datetime, )):
            end = st.session_state["chart_end"]

        if start > end:
            st.error("Start date must be on or before End date.")
        else:
            try:
                sym = st.session_state["chart_symbol"]
                interval = st.session_state.get("chart_interval", "1d")
                # Build API URL using ISO date strings (YYYY-MM-DD)
                url = f"{api_host}/api/ohlc/{sym}?start={start.strftime('%Y-%m-%d')}&end={end.strftime('%Y-%m-%d')}&interval={interval}"
                resp = requests.get(url, timeout=30)
                if resp.status_code != 200:
                    st.error(f"API error {resp.status_code}: {resp.text}")
                else:
                    payload = resp.json()
                    timestamps = payload.get("timestamps", [])
                    if not timestamps:
                        st.warning("No data returned for this date range.")
                    else:
                        # Build dataframe from returned payload (server already filtered)
                        pdf = pd.DataFrame({
                            "timestamp": pd.to_datetime(payload["timestamps"]),
                            "open": payload.get("open", []),
                            "high": payload.get("high", []),
                            "low": payload.get("low", []),
                            "close": payload.get("close", []),
                            "volume": payload.get("volume", [None] * len(timestamps))
                        }).sort_values("timestamp")

                        # LAYOUT: left = main chart + metrics + table + downloads, right = quarterly analysis (top-right)
                        left_col, right_col = st.columns([3, 1])

                        # --- LEFT: candlestick + metrics + price table + downloads ---
                        with left_col:
                            fig = go.Figure(data=[go.Candlestick(
                                x=pdf["timestamp"], open=pdf["open"], high=pdf["high"],
                                low=pdf["low"], close=pdf["close"], name=sym
                            )])
                            if pdf["volume"].notna().any():
                                fig.add_trace(go.Bar(x=pdf["timestamp"], y=pdf["volume"], yaxis="y2", name="Volume", opacity=0.3))
                                fig.update_layout(yaxis2=dict(overlaying='y', side='right', showgrid=False, position=1))
                            fig.update_layout(xaxis_rangeslider_visible=False,
                                            title=f"{sym} — {start.strftime('%Y-%m-%d')} to {end.strftime('%Y-%m-%d')}",
                                            height=600)
                            st.plotly_chart(fig, use_container_width=True)

                            # summary metrics
                            first_price = pdf.iloc[0]["open"]
                            last_price = pdf.iloc[-1]["close"]
                            high_price = float(pdf["high"].max())
                            low_price = float(pdf["low"].min())
                            avg_vol = int(pdf["volume"].dropna().mean()) if pdf["volume"].dropna().shape[0] else None

                            s1, s2, s3, s4 = st.columns(4)
                            s1.metric("Start Price", f"{first_price:.2f}")
                            s2.metric("End Price", f"{last_price:.2f}")
                            s3.metric("High", f"{high_price:.2f}")
                            s4.metric("Low", f"{low_price:.2f}")
                            if avg_vol is not None:
                                st.caption(f"Avg Volume (range): {avg_vol:,}")

                            # Price table (timestamps formatted)
                            st.markdown("### Price table — selected date range")
                            display_pdf = pdf.copy()
                            # Drop tz info for display/export safety
                            try:
                                if pd.api.types.is_datetime64tz_dtype(display_pdf["timestamp"].dtype):
                                    display_pdf["timestamp"] = display_pdf["timestamp"].dt.tz_convert("UTC").dt.tz_localize(None)
                                else:
                                    display_pdf["timestamp"] = display_pdf["timestamp"].dt.tz_localize(None)
                            except Exception:
                                display_pdf["timestamp"] = display_pdf["timestamp"].astype(str)

                            display_pdf["timestamp"] = display_pdf["timestamp"].dt.strftime("%Y-%m-%d %H:%M:%S")
                            st.dataframe(display_pdf, use_container_width=True, height=300)

                            # prepare CSV and Excel (Excel needs tz-naive datetimes)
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

                            dl1, dl2 = st.columns([1,1])
                            with dl1:
                                st.download_button("Download CSV (selected range)", data=csv_bytes,
                                                file_name=f"{sym}_{start.strftime('%Y%m%d')}_{end.strftime('%Y%m%d')}.csv",
                                                mime="text/csv")
                            with dl2:
                                st.download_button("Download Excel (selected range)", data=excel_bytes,
                                                file_name=f"{sym}_{start.strftime('%Y%m%d')}_{end.strftime('%Y%m%d')}.xlsx",
                                                mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")

                        # --- RIGHT: Quarterly analysis (top-right space) ---
                        with right_col:
                            # Ensure we have at least 2 years of history for quarterly analysis.
                            # We request a bit more (2 years + 3 months buffer) to ensure full quarters are covered.
                            try:
                                from dateutil.relativedelta import relativedelta
                            except Exception:
                                # dateutil may not be in requirements; fallback to 2 years via timedelta days
                                relativedelta = None

                            # Compute history start date for quarter panel
                            try:
                                end_dt = pd.to_datetime(end)
                                if relativedelta:
                                    hist_start_dt = (end_dt - relativedelta(years=2, months=3))  # 2y + 3mo buffer
                                else:
                                    hist_start_dt = end_dt - pd.Timedelta(days=int(365 * 2.25))
                                hist_start_str = hist_start_dt.strftime("%Y-%m-%d")
                            except Exception:
                                # fallback: use selected start
                                hist_start_str = start.strftime("%Y-%m-%d")

                            # If the already fetched pdf spans enough history, reuse it, otherwise fetch extra history for quarterly panel
                            need_extra_fetch = True
                            try:
                                pdf_min_ts = pd.to_datetime(pdf["timestamp"].min())
                                if pdf_min_ts <= pd.to_datetime(hist_start_str):
                                    need_extra_fetch = False
                            except Exception:
                                need_extra_fetch = True

                            if need_extra_fetch:
                                hist_url = f"{api_host}/api/ohlc/{sym}?start={hist_start_str}&end={end.strftime('%Y-%m-%d')}&interval=1d"
                                try:
                                    hist_resp = requests.get(hist_url, timeout=30)
                                    if hist_resp.status_code == 200:
                                        hist_payload = hist_resp.json()
                                        h_timestamps = hist_payload.get("timestamps", [])
                                        if h_timestamps:
                                            hist_pdf = pd.DataFrame({
                                                "timestamp": pd.to_datetime(hist_payload["timestamps"]),
                                                "open": hist_payload.get("open", []),
                                                "high": hist_payload.get("high", []),
                                                "low": hist_payload.get("low", []),
                                                "close": hist_payload.get("close", []),
                                                "volume": hist_payload.get("volume", [None] * len(h_timestamps))
                                            }).sort_values("timestamp").reset_index(drop=True)
                                            price_df_for_quarterly = hist_pdf[['timestamp', 'close']].rename(columns={'timestamp': 'Date', 'close': 'Close'}).reset_index(drop=True)
                                        else:
                                            # fallback to using pdf (selected range) if history fetch fails
                                            price_df_for_quarterly = pdf[['timestamp', 'close']].rename(columns={'timestamp': 'Date', 'close': 'Close'}).reset_index(drop=True)
                                    else:
                                        price_df_for_quarterly = pdf[['timestamp', 'close']].rename(columns={'timestamp': 'Date', 'close': 'Close'}).reset_index(drop=True)
                                except Exception:
                                    price_df_for_quarterly = pdf[['timestamp', 'close']].rename(columns={'timestamp': 'Date', 'close': 'Close'}).reset_index(drop=True)
                            else:
                                price_df_for_quarterly = pdf[['timestamp', 'close']].rename(columns={'timestamp': 'Date', 'close': 'Close'}).reset_index(drop=True)

                            # Call the render function and render into right_col explicitly
                            try:
                                render_quarterly_ui(sym, price_df_for_quarterly, container=right_col)
                            except Exception as e:
                                right_col.error(f"Quarterly analysis failed: {e}")

            except requests.exceptions.Timeout:
                st.error("Request timed out. Try again.")
            except Exception as e:
                st.error(f"Failed to load chart: {e}")
