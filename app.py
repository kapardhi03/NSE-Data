# app.py - Modular NSE Stock Analysis Tool
import logging
import streamlit as st
from dotenv import load_dotenv

# Load environment variables
load_dotenv()

# Configure logging
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

# Import configuration
from frontend.config import (
    PAGE_TITLE,
    PAGE_LAYOUT,
    PAGE_INITIAL_SIDEBAR_STATE,
    PAGE_ABOUT,
)

# Import styles
from frontend.styles.custom_styles import apply_all_styles

# Import utilities
from frontend.utils.cache_loaders import (
    load_severity_snapshot,
    cached_load_symbol_sets,
    cached_load_mcap_cache,
    cached_fetch_rows,
    cached_fetch_dividends,
    cached_fetch_agms,
    get_nse_client,
    cached_fetch_rise_in_oi,
    cached_fetch_derivatives_not_in_equities,
)

# Import mode renderers
from frontend.modes.data_mode import render_data_mode
from frontend.modes.analytics_mode import render_analytics_mode
from frontend.modes.charts_mode import render_charts_mode
from frontend.modes.segregated_sectors_mode import render_segregated_sectors_mode

# Import quarterly analysis functions
from scripts.quaterly_analysis import render_quarterly_ui, compute_quarterly_returns

# Import fundamentals cache function
from fundamentals_cache import load_fundamentals_cache

# ============================================
# PAGE CONFIGURATION
# ============================================
st.set_page_config(
    page_title=PAGE_TITLE,
    layout=PAGE_LAYOUT,
    initial_sidebar_state=PAGE_INITIAL_SIDEBAR_STATE,
    menu_items={'About': PAGE_ABOUT}
)

# Apply base styles (sidebar + progress bars + metrics)
apply_all_styles()

# ============================================
# SESSION STATE INITIALIZATION
# ============================================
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

# ============================================
# SIDEBAR: MODE SELECTOR
# ============================================
mode = st.sidebar.radio("Home", ["Data", "Charts", "Analytics", "Segregated Sectors"], index=0)

# ============================================
# RENDER SELECTED MODE
# ============================================
if mode == "Data":
    render_data_mode(
        cached_load_symbol_sets=cached_load_symbol_sets,
        cached_load_mcap_cache=cached_load_mcap_cache,
        cached_fetch_rows=cached_fetch_rows,
        cached_fetch_dividends=cached_fetch_dividends,
        cached_fetch_agms=cached_fetch_agms,
        get_nse_client=get_nse_client,
        cached_fetch_rise_in_oi=cached_fetch_rise_in_oi,
        cached_fetch_derivatives_not_in_equities=cached_fetch_derivatives_not_in_equities,
    )

elif mode == "Analytics":
    render_analytics_mode(
        cached_load_symbol_sets=cached_load_symbol_sets,
        load_fundamentals_cache=load_fundamentals_cache,
        compute_quarterly_returns=compute_quarterly_returns,
    )

elif mode == "Charts":
    render_charts_mode(
        cached_load_symbol_sets=cached_load_symbol_sets,
        render_quarterly_ui=render_quarterly_ui,
        compute_quarterly_returns=compute_quarterly_returns,
    )

elif mode == "Segregated Sectors":
    render_segregated_sectors_mode()
