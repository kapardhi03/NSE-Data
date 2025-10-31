"""
News Tab Module

This module handles the NEWS tab functionality including:
- Sector news fetching
- Sentiment analysis visualization
- News article display with images
- Download capabilities
"""

import os
import streamlit as st
import pandas as pd
import requests
import plotly.graph_objects as go
from datetime import datetime
from zoneinfo import ZoneInfo
from typing import Optional
import logging

# Logger
logger = logging.getLogger(__name__)

# Timezone
IST = ZoneInfo("Asia/Kolkata")

# Allowed sectors for news
ALLOWED_SECTORS = [
    "Top Indian Market News",
    "Financial Services", "Banking", "Automobile", "Fast Moving Consumer Goods", "Pharma",
    "Information Technology", "Oil Gas and Consumable Fuels", "Power", "Energy"
]

# Default news sources
DEFAULT_SOURCES = [
    "www.bloomberg.com",
    "moneycontrol.com",
    "www.investing.com",
    "www.livemint.com",
    "www.reuters.com"
]


def _normalize_country(c: Optional[str]) -> Optional[str]:
    """
    Validate 2/3 letter country codes; returns None if invalid/empty.

    Args:
        c: Country code string

    Returns:
        Uppercase country code or None if invalid
    """
    if not c:
        return None
    s = str(c).strip()
    if len(s) in (2, 3) and s.isalpha():
        return s.upper()
    return None


def _safe_html(s: str) -> str:
    """
    Sanitize string for HTML display.

    Args:
        s: String to sanitize

    Returns:
        Sanitized string
    """
    return (str(s) or "").replace("<", "").replace(">", "").replace("\n", "<br>").strip()


def _interp_color(t: float) -> str:
    """
    Interpolate color based on sentiment value.

    Args:
        t: Sentiment value between 0 and 1

    Returns:
        Hex color string
    """
    def lerp(a, b, u):
        return int(a + (b - a) * u)

    r1, g1, b1 = (0xef, 0x44, 0x44)  # Red
    r2, g2, b2 = (0xf9, 0x73, 0x16)  # Orange
    r3, g3, b3 = (0x16, 0xa3, 0x4a)  # Green

    if t <= 0.5:
        u = t / 0.5
        r = lerp(r1, r2, u)
        g = lerp(g1, g2, u)
        b = lerp(b1, b2, u)
    else:
        u = (t - 0.5) / 0.5
        r = lerp(r2, r3, u)
        g = lerp(g2, g3, u)
        b = lerp(b2, b3, u)

    return f"#{r:02x}{g:02x}{b:02x}"


def _alpha_rgba(hexcol, alpha=0.25):
    """
    Convert hex color to rgba with alpha.

    Args:
        hexcol: Hex color string
        alpha: Alpha transparency value

    Returns:
        RGBA color string
    """
    hexcol = hexcol.lstrip('#')
    r, g, b = int(hexcol[0:2], 16), int(hexcol[2:4], 16), int(hexcol[4:6], 16)
    return f"rgba({r},{g},{b},{alpha})"


def _find_image(n):
    """
    Find image URL in news article data.

    Args:
        n: News article dictionary

    Returns:
        Image URL or None
    """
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


def render_sentiment_plot(sentiment: dict, sector_payload: dict):
    """
    Render sentiment analysis visualization.

    Args:
        sentiment: Sentiment data dictionary
        sector_payload: Complete sector data payload
    """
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

    # Compute plotted valence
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

    # Build hover text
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

    # Create sentiment visualization
    ruler_height_px = 120
    line_width_px = 1
    marker_size = 10
    glow_size = int(marker_size * 1.6)

    mcolor = _interp_color(sentiment_pos)
    glow_color = _alpha_rgba(mcolor, 0.22)

    fig = go.Figure()
    ypos = 0.5

    # Horizontal line
    fig.add_shape(
        type="line",
        x0=0, x1=1, y0=ypos, y1=ypos,
        line=dict(color="#c7cdd3", width=line_width_px),
        xref="x", yref="y"
    )

    # Zone indicators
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

    # Glow effect
    fig.add_trace(go.Scatter(
        x=[sentiment_pos], y=[ypos],
        mode="markers",
        marker=dict(size=glow_size, color=_alpha_rgba(mcolor, 0.20), opacity=0.95, line=dict(width=0)),
        hoverinfo="skip",
        showlegend=False
    ))

    # Marker
    fig.add_trace(go.Scatter(
        x=[sentiment_pos], y=[ypos],
        mode="markers+text",
        marker=dict(size=marker_size, symbol="diamond", color=mcolor, line=dict(width=0.5, color="rgba(0,0,0,0.18)")),
        text=[f"{sentiment_pos:.2f}"],
        textposition="top center",
        hovertemplate=hovertext,
        showlegend=False
    ))

    # Label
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

    fig.update_xaxes(range=[0, 1], showticklabels=True, tickformat=".2f",
                     title_text="Plotted valence (0 = very negative, 1 = very positive)")
    fig.update_yaxes(visible=False)
    fig.update_layout(height=ruler_height_px, margin=dict(l=6, r=6, t=6, b=6), plot_bgcolor="rgba(0,0,0,0)")

    st.plotly_chart(fig, use_container_width=True)

    # Badge + sentiment summary line
    color_label = "🟢 Positive" if pol == "positive" else "🔴 Negative" if pol == "negative" else "🟠 Neutral"
    st.markdown(f"**Sentiment:** {color_label}  — confidence {confidence:.2f}  • plotted valence {sentiment_pos:.2f}")


def render_news_articles(news_items: list):
    """
    Render news articles with images and details.

    Args:
        news_items: List of news article dictionaries
    """
    st.markdown("#### Top news")

    if not news_items:
        st.info("No news articles to display for this sector (backend returned zero items).")
        return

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
            # Show source explicitly
            st.caption(f"{src} • {date} {time_str}")
            st.markdown("---")


def render_news_tab():
    """
    Render the complete News tab with sector selection, fetching, and display.
    """
    st.markdown("### 📰 News")

    # Initialize session state
    if "last_sector_news" not in st.session_state:
        st.session_state["last_sector_news"] = {}
    if "last_sector_news_ts" not in st.session_state:
        st.session_state["last_sector_news_ts"] = {}

    # Controls
    col_s1, col_s2, col_s3 = st.columns([3, 1, 2])

    with col_s1:
        chosen_sector = st.selectbox("Choose sector", ALLOWED_SECTORS, index=0)

    with col_s2:
        fetch_sector_news_btn = st.button("🔎 Fetch Sector News")

    with col_s3:
        country_choice = st.selectbox(
            "Country",
            ["", "IN", "US", "GB"],
            index=0,
            format_func=lambda x: ("No country filter" if x == "" else x)
        )
        time_choice = st.selectbox("Time window", ["anytime", "day", "hour"], index=0)
        lang_choice = st.selectbox("Language", ["en", "hi", "es"], index=0)

    # Sources priority selector (multi-select)
    chosen_sources = st.multiselect("Sources (priority order)", DEFAULT_SOURCES, default=DEFAULT_SOURCES)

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
                # Only include country if valid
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
                    # Backend returns either { sector: payload } or payload directly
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
                else:
                    # Non-200: show status & body for debugging
                    st.error(f"Failed to fetch: {resp.status_code}")
                    if parsed:
                        st.json(parsed)
                    else:
                        st.text(resp.text[:2000])
                    # Store whatever we got
                    st.session_state["last_sector_news"][chosen_sector] = parsed or {"raw_text": resp.text}
                    st.session_state["last_sector_news_ts"][chosen_sector] = datetime.now(IST)
                    st.stop()
            except Exception as e:
                st.error(f"Error fetching sector news: {e}")
                logger.error(f"Error fetching sector news: {e}")
                st.stop()

    # Display sector news
    sector_payload = st.session_state["last_sector_news"].get(chosen_sector)
    if not sector_payload:
        st.info("No sector news available yet. Click 'Fetch Sector News'.")
    else:
        # Aggregated summary
        st.markdown("#### Summary")
        st.write(sector_payload.get("summary") or "No summary available.")

        # Sentiment object
        sentiment = sector_payload.get("sentiment", {}) or {}

        # Render sentiment plot
        render_sentiment_plot(sentiment, sector_payload)

        # Render news articles
        news_items = sector_payload.get("news", []) or []
        render_news_articles(news_items)

        # Download CSV
        df_news = pd.DataFrame(news_items)
        if not df_news.empty:
            csv_bytes = df_news.to_csv(index=False).encode("utf-8")
            st.download_button(
                "📥 Download Sector News CSV",
                data=csv_bytes,
                file_name=f"sector_news_{chosen_sector.replace(' ', '_')}_{datetime.now(IST).strftime('%Y%m%d_%H%M%S')}.csv",
                mime="text/csv"
            )
