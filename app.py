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

# Cache + Resource functions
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
def cached_fetch_rows(symbols, mcap_cache=None, max_workers=3, force_refresh=False):
    try:
        return fetch_rows(symbols, mcap_cache=mcap_cache, max_workers=max_workers,
                         timeout_per=30, force_refresh=force_refresh)
    except Exception as e:
        logger.error(f"Error fetching rows: {e}")
        return pd.DataFrame()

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

# NSE client resource
@st.cache_resource
def get_nse_client():
    from NseUtility import NseUtils
    return NseUtils()

@st.cache_data(ttl=300, show_spinner=False)
def cached_fetch_rise_in_oi():
    """Fetch Rise-in-OI data (symbols only, both RIP and SIP)"""
    try:
        w = get_nse_client()
        data = w.get_oi_spurts()

        if not data:
            return {"RIOIRIP": [], "RIOISIP": []}

        def dedupe(symbols):
            seen = {}
            result = []
            for sym in symbols:
                if sym and sym not in seen:
                    seen[sym] = True
                    result.append(sym)
            return result

        return {
            "RIOIRIP": dedupe(data.get("RIOIRIP", [])),
            "RIOISIP": dedupe(data.get("RIOISIP", [])),
        }

    except Exception as e:
        logger.error(f"Error fetching Rise in OI: {e}")
        return {"RIOIRIP": [], "RIOISIP": []}

# Init session state
if 'last_refresh' not in st.session_state:
    st.session_state.last_refresh = None
if 'last_dataset' not in st.session_state:
    st.session_state.last_dataset = None

# Main app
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
tabs = st.tabs(["📊 Stocks", "💰 Dividends", "🏛️ AGMs", "📈 Long Buildup"])

# ============== TAB 1: Stocks ==============
with tabs[0]:
    col1, col2, col3 = st.columns([2, 1, 1])
    with col1:
        dataset = st.selectbox("📈 Dataset", ["Large Caps", "Candidates"], index=0)
    with col2:
        refresh = st.button("🔄 Refresh Data", type="primary")
    with col3:
        auto_refresh = st.checkbox("🔄 Auto-refresh (5min)", value=False)

    with st.spinner("🔍 Loading symbols..."):
        large_syms, cand_syms = cached_load_symbol_sets()
    symbols = large_syms if dataset == "Large Caps" else cand_syms

    col1, col2 = st.columns(2)
    with col1:
        st.metric("📊 Total Symbols", len(symbols))
    with col2:
        st.metric("🏢 Universe", dataset)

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
        progress_bar = st.progress(0)
        status_text = st.empty()
        try:
            status_text.text("📡 Loading market cap cache...")
            progress_bar.progress(20)
            cache_path = "market_caps_large.json" if dataset == "Large Caps" else "market_caps_candidates.json"
            mcap_cache = cached_load_mcap_cache(cache_path)

            status_text.text("🚀 Fetching live stock data...")
            progress_bar.progress(40)

            df = cached_fetch_rows(symbols, mcap_cache=mcap_cache, max_workers=6, force_refresh=refresh)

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

    df = st.session_state.get("df", pd.DataFrame())
    if df.empty and symbols:
        st.warning("📊 No data available yet. Click 'Refresh Data' to load stock information.")
        st.stop()
    elif df.empty:
        st.error("❌ No symbols found for the selected dataset.")
        st.stop()

    df = df.copy()
    df["Sector"] = df["Sector"].astype(str).str.strip().replace({"None": "Unknown", "nan": "Unknown"})

    slab_order = ["0-10","10-20","20-30","30-40","40-50","50-100","100+"]
    df["PE Slab"] = df["PE Slab"].astype(CategoricalDtype(slab_order, ordered=True))

    fcol1, fcol2, fcol3 = st.columns(3)
    with fcol1:
        chosen_sector = st.selectbox("Sector Filter", ["All Sectors"] + list(df["Sector"].unique()), index=0)
    with fcol2:
        chosen_slab = st.selectbox("PE Slab Filter", ["All PE Slabs"] + slab_order, index=0)
    with fcol3:
        sort_by = st.selectbox("📊 Sort By", ["Name", "Grahams", "Market Cap", "PE", "Change%"], index=0)

    view = df.copy()
    if chosen_sector != "All Sectors":
        view = view[view["Sector"] == chosen_sector].copy()
    if chosen_slab != "All PE Slabs":
        view = view[view["PE Slab"] == chosen_slab].copy()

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

    view["Status"] = view.apply(
        lambda row: "Yes" if pd.notnull(row.get("Graham's Value"))
                        and pd.notnull(row.get("CMP"))
                        and row["Graham's Value"] >= row["CMP"]
                    else "No",
        axis=1
    )

    display_cols = [
        "Symbol", "Name", "MarketCap", "CMP", "eps", "TTM", "Graham's Value", "PE", "PE Slab",
        "52WH", "52WL", "VWAP", "TradeVolume", "Change%",
        "Public Holding %", "Promotor Holding %", "Promotor Pledge %", "Sector", "Status"
    ]
    view = view.reindex(columns=[c for c in display_cols if c in view.columns])

    st.subheader(f"📈 Stock Data {f'— {chosen_sector}' if chosen_sector != 'All Sectors' else ''}")
    st.dataframe(view, width="stretch", hide_index=True, height=400)

    st.subheader("📥 Download Data")
    col1, col2 = st.columns(2)
    safe_sector = ("all" if chosen_sector == "All Sectors" else chosen_sector).replace(" ", "_").lower()
    timestamp = datetime.now(IST).strftime('%Y%m%d_%H%M%S')
    with col1:
        st.download_button("📄 Download CSV",
            data=view.to_csv(index=False).encode("utf-8"),
            file_name=f"{dataset.replace(' ','_').lower()}_{safe_sector}_{timestamp}.csv",
            mime="text/csv",
        )
    with col2:
        buf = io.BytesIO()
        with pd.ExcelWriter(buf, engine="openpyxl") as writer:
            view.to_excel(writer, sheet_name="Data", index=False)
        st.download_button("📊 Download Excel",
            data=buf.getvalue(),
            file_name=f"{dataset.replace(' ','_').lower()}_{safe_sector}_{timestamp}.xlsx",
            mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        )

    st.caption("📊 **Data includes**: Market Cap, CMP, PE, 52W High/Low, Volume, Holdings, Graham's Value")

# ============== TAB 2: Dividends ==============
with tabs[1]:
    st.subheader("💰 Dividends — Large Caps")
    days_ahead = st.slider("📅 Days ahead", 7, 120, 90, step=7)
    st.caption(f"📊 Corporate actions from {datetime.now(IST).strftime('%d-%m-%Y')} to next {days_ahead} days")
    with st.spinner("📡 Fetching dividend data..."):
        large_syms, _ = cached_load_symbol_sets()
        large_set = set(large_syms)
        divs = cached_fetch_dividends(days_ahead=days_ahead)
    divs_large = [r for r in (divs or []) if isinstance(r, dict) and r.get("symbol") in large_set]
    df_div = pd.DataFrame(divs_large)
    if not df_div.empty:
        if "exDate" in df_div.columns:
            df_div["exDate_dt"] = pd.to_datetime(df_div["exDate"], errors="coerce", dayfirst=True)
            df_div = df_div.sort_values(["exDate_dt", "symbol"], na_position="last").drop(columns=["exDate_dt"])
        st.dataframe(df_div, width="stretch", hide_index=True, height=400)
        st.download_button("📥 Download Dividend Data (CSV)",
            data=df_div.to_csv(index=False).encode("utf-8"),
            file_name=f"dividends_large_{datetime.now(IST).strftime('%Y%m%d_%H%M%S')}.csv",
            mime="text/csv",
        )
    else:
        st.info("📊 No dividend events found.")

# ============== TAB 3: AGMs ==============
with tabs[2]:
    st.subheader("🏛️ AGMs — Large Caps WITH Dividends")
    days_ahead = st.slider("📅 Days ahead", 7, 120, 90, step=7, key="agm_days")
    st.caption(f"📊 AGMs from companies with dividends in next {days_ahead} days")
    with st.spinner("📡 Fetching AGM + dividend data..."):
        large_syms, _ = cached_load_symbol_sets()
        large_set = set(large_syms)
        divs = cached_fetch_dividends(days_ahead=days_ahead)
        agms = cached_fetch_agms(days_ahead=days_ahead)
    div_syms = {r.get("symbol") for r in (divs or []) if isinstance(r, dict) and r.get("symbol") in large_set}
    agm_filtered = [r for r in (agms or []) if isinstance(r, dict) and r.get("symbol") in div_syms]
    df_agm = pd.DataFrame(agm_filtered)
    if not df_agm.empty:
        if "exDate" in df_agm.columns:
            df_agm["exDate_dt"] = pd.to_datetime(df_agm["exDate"], errors="coerce", dayfirst=True)
            df_agm = df_agm.sort_values(["exDate_dt", "symbol"], na_position="last").drop(columns=["exDate_dt"])
        st.dataframe(df_agm, width="stretch", hide_index=True, height=400)
        st.download_button("📥 Download AGM Data (CSV)",
            data=df_agm.to_csv(index=False).encode("utf-8"),
            file_name=f"agms_with_dividends_large_{datetime.now(IST).strftime('%Y%m%d_%H%M%S')}.csv",
            mime="text/csv",
        )
    else:
        st.info("📊 No AGMs with dividends found.")

# ============== TAB 4: Rise in OI ==============
with tabs[3]:
    st.subheader("📈 Rise in OI Analysis")
    refresh_oi = st.button("🔄 Refresh OI Data", type="primary", key="refresh_oi")
    need_fetch_oi = refresh_oi or "df_rip" not in st.session_state or "df_sip" not in st.session_state
    if need_fetch_oi:
        if refresh_oi: cached_fetch_rise_in_oi.clear()
        with st.spinner("📡 Fetching Rise in OI data..."):
            oi_data = cached_fetch_rise_in_oi()
            df_rip = pd.DataFrame(oi_data.get("RIOIRIP", []))
            df_sip = pd.DataFrame(oi_data.get("RIOISIP", []))
            st.session_state["df_rip"], st.session_state["df_sip"] = df_rip, df_sip
    else:
        df_rip, df_sip = st.session_state.get("df_rip", pd.DataFrame()), st.session_state.get("df_sip", pd.DataFrame())
    col_rip, col_sip = st.columns(2)
    with col_rip:
        st.markdown("### 📊 Rise in OI with Price")
        st.dataframe(df_rip, width="stretch", hide_index=True) if not df_rip.empty else st.info("📊 None.")
    with col_sip:
        st.markdown("### 📉 Rise in OI with Slide")
        st.dataframe(df_sip, width="stretch", hide_index=True) if not df_sip.empty else st.info("📉 None.")

st.markdown("---")
st.caption("🔒 Internal Tool • 📊 Data from NSE • ⚡ Optimized for Performance")
