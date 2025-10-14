"""
Analytics Mode Module

This module handles the ANALYTICS mode of the NSE Stock Analysis application.
It provides compact, toggleable views for sentiment analysis, news, quarterly analysis,
and fundamentals for selected stocks.
"""

import os
import requests
import streamlit as st
import pandas as pd
import plotly.graph_objects as go
from datetime import datetime
import numpy as np
import logging

# Logger
logger = logging.getLogger(__name__)


def _safe_html(s: str) -> str:
    """Sanitize HTML strings for safe display."""
    return (str(s) or "").replace("<", "").replace(">", "").replace("\n", "<br>").strip()


def _interp_color(t: float) -> str:
    """Interpolate color based on sentiment value (0-1)."""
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
    """Convert hex color to rgba with alpha channel."""
    hexcol = hexcol.lstrip('#')
    r, g, b = int(hexcol[0:2], 16), int(hexcol[2:4], 16), int(hexcol[4:6], 16)
    return f"rgba({r},{g},{b},{alpha})"


def _sparkline(series, height=36):
    """Create a compact sparkline chart."""
    fig = go.Figure()
    if len(series) > 0:
        fig.add_trace(go.Scatter(x=list(range(len(series))), y=series, mode='lines', line=dict(width=1)))
        fig.update_xaxes(visible=False); fig.update_yaxes(visible=False)
    fig.update_layout(margin=dict(l=0,r=0,t=0,b=0), height=height, paper_bgcolor='rgba(0,0,0,0)', plot_bgcolor='rgba(0,0,0,0)')
    return fig


def render_analytics_mode(cached_load_symbol_sets, load_fundamentals_cache, compute_quarterly_returns):
    """
    Render the ANALYTICS mode with compact, toggleable views.

    This function provides:
    - Symbol selector and refresh controls
    - Toggle checkboxes for sentiment, news, quarterly analysis, and fundamentals
    - Sentiment display with visual ruler
    - News display with images and summaries
    - Quarterly analysis with KPI sparklines
    - Fundamentals display in compact grid

    Args:
        cached_load_symbol_sets: Function to load symbol sets
        load_fundamentals_cache: Function to load fundamentals cache
        compute_quarterly_returns: Function to compute quarterly returns
    """

    st.set_page_config(page_title="Stock Analytics", layout="wide")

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
                api_host = os.environ.get("MY_API_HOST", "http://localhost:8000")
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
