"""
Custom CSS styles for the NSE Stock Analysis application.

This module contains all CSS styling functions extracted from the main application.
Each function returns a CSS block wrapped in <style> tags that can be passed to st.markdown().
"""

import streamlit as st


def get_sidebar_styles() -> str:
    """
    Returns CSS for customizing the sidebar width.

    Sets minimum width to 50px and maximum width to 350px (default is ~250px).

    Returns:
        str: CSS string wrapped in <style> tags for sidebar customization.
    """
    return """
    <style>
    /* Reduce sidebar width */
    section[data-testid="stSidebar"] {
        min-width: 50px;   /* default ~250px */
        max-width: 350px;   /* fix width */
    }
    </style>
"""


def get_base_styles() -> str:
    """
    Returns base CSS styles for progress bars and metric containers.

    Includes:
    - Progress bar styling with green background
    - Metric container styling with light background, padding, and border radius

    Returns:
        str: CSS string wrapped in <style> tags for base component styling.
    """
    return """
<style>
    .stProgress .st-bo { background-color: #00ff00; }
    .metric-container { background-color: #f0f2f6; padding: 1rem; border-radius: 10px; margin: 0.5rem 0; }
</style>
"""


def get_poc_badge_styles() -> str:
    """
    Returns CSS for POC (Point of Control) alert severity badges with animations.

    Includes:
    - POC wrapper and badge base styles
    - Three severity levels: HIGH (red), MEDIUM (orange), LOW (green)
    - Blinking animations for HIGH and MEDIUM severity
    - Steady shadow effect for LOW severity
    - Selected state styling
    - Helper text styling
    - DataFrame table overflow prevention

    Returns:
        str: CSS string wrapped in <style> tags for POC badge styling and animations.
    """
    return """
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
        """


def get_blink_green_styles() -> str:
    """
    Returns CSS for green blinking animation.

    Used for highlighting specific symbols or elements with a teal/green background.
    The animation cycles through teal color states.

    Returns:
        str: CSS string wrapped in <style> tags for green blinking animation.
    """
    return """
        <style>
        @keyframes blinkGreen {
        0% { background-color: #008080; }
        50% { background-color: #008080; }
        100% { background-color: #008080; }
        }
        </style>
        """


def get_analytics_styles() -> str:
    """
    Returns CSS for Analytics mode compact view styling.

    Includes:
    - Compact header with flexbox layout
    - Title and subtitle styling
    - Card component styling with subtle background and border
    - News row layout with thumbnail sizing
    - Small muted text styling for secondary information

    Returns:
        str: CSS string wrapped in <style> tags for analytics compact view.
    """
    return """
    <style>
    .compact-header{display:flex;align-items:center;justify-content:space-between;margin-bottom:8px}
    .compact-title{font-size:18px;font-weight:700;margin:0}
    .compact-sub{font-size:12px;color:#9aa6b2;margin:0}
    .card { padding:10px;border-radius:10px;background:rgba(255,255,255,0.01);border:1px solid rgba(255,255,255,0.02); }
    .news-row{display:flex;gap:10px;align-items:flex-start;padding:8px 0;border-bottom:1px solid rgba(255,255,255,0.02)}
    .news-thumb{width:80px;height:56px;border-radius:6px;background:#0b1220;object-fit:cover}
    .small-muted{font-size:12px;color:#94a3b8}
    </style>
    """


def get_charts_styles() -> str:
    """
    Returns CSS for Charts mode compact view styling.

    Includes:
    - Compact header with flexbox layout and gap
    - Title and muted text styling
    - Compact card styling with subtle background
    - Tiny CTA (call-to-action) button styling
    - Table styling for DataFrames with reduced font sizes and padding

    Returns:
        str: CSS string wrapped in <style> tags for charts compact view.
    """
    return """
    <style>
      .compact-header { display:flex;align-items:center;gap:12px;margin-bottom:6px }
      .compact-title { font-weight:700; font-size:16px; margin:0; }
      .small-muted { font-size:12px; color:#9aa6b2; margin:0; }
      .compact-card { padding:8px; border-radius:8px; background:rgba(255,255,255,0.01); border:1px solid rgba(255,255,255,0.02) }
      .tiny-cta { padding:6px 10px; border-radius:8px; font-weight:700 }
      table.dataframe thead th { font-size:12px }
      table.dataframe tbody td { font-size:12px; padding:6px }
    </style>
    """


def apply_all_styles() -> None:
    """
    Applies all base styles to the Streamlit application.

    This convenience function applies:
    - Sidebar styles
    - Base component styles (progress bars, metrics)

    Call this function at the beginning of your Streamlit app to apply
    the foundational styling. Other specific styles (POC badges, analytics, charts)
    should be applied conditionally based on the active mode.

    Usage:
        apply_all_styles()
    """
    st.markdown(get_sidebar_styles(), unsafe_allow_html=True)
    st.markdown(get_base_styles(), unsafe_allow_html=True)
