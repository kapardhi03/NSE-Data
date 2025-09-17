# app_analytics_ui.py
import streamlit as st
import pandas as pd
import numpy as np
import plotly.graph_objects as go
import plotly.express as px

# --- Replace these with your real backend functions ---
def get_large_cap_list():
    # Example structure: [{"ticker": "AAPL", "name": "Apple Inc.", "mcap": "2.7T"}, ...]
    return [{"ticker":"AAPL","name":"Apple Inc.","mcap":"2.7T"},
            {"ticker":"MSFT","name":"Microsoft Corp.","mcap":"2.5T"},
            {"ticker":"GOOGL","name":"Alphabet Inc.","mcap":"1.8T"}]

def get_sentiment_df(ticker):
    # dummy time series
    dates = pd.date_range(end=pd.Timestamp.today(), periods=90)
    vals = np.clip(np.cumsum(np.random.randn(len(dates))*0.2), -1, 1)
    return pd.DataFrame({"date": dates, "sentiment": vals})

def get_news_items(ticker):
    return [
        {"headline":"Company posts better-than-expected revenue", "summary":"Revenue beat driven by services.", "source":"NewsWire"},
        {"headline":"New product line announcement", "summary":"Company announced a new AI chip.", "source":"TechDaily"},
        {"headline":"Analyst upgrades stock", "summary":"Price target raised to $X.", "source":"MarketWatch"},
    ]

def get_quarterly_financials(ticker):
    # return DataFrame with quarter, revenue, profit, growth%
    q = ["2023 Q4","2024 Q1","2024 Q2","2024 Q3","2024 Q4","2025 Q1"]
    revenue = [100,110,125,130,150,165]
    profit = [12,14,16,18,20,22]
    growth = [5,8,14,4,15,10]
    return pd.DataFrame({"quarter": q, "revenue": revenue, "profit": profit, "growth": growth})

def get_fundamentals(ticker):
    return {
        "P/E": {"value":"23.4","delta":"+1.2"},
        "EPS": {"value":"6.45","delta":"+0.15"},
        "ROE": {"value":"18.2%","delta":"-0.3%"},
        "Market Cap": {"value":"2.7T","delta":"+3%"},
        "Dividend Yield": {"value":"0.6%","delta":"0%"},
        "Beta": {"value":"1.07","delta":"-0.01"}
    }
# --- End placeholders ---

# ---------- Page config and CSS ----------
st.set_page_config(page_title="Analytics — Stocks", layout="wide", initial_sidebar_state="collapsed")

# Minimal CSS: cards, shadows, rounded corners, consistent fonts
st.markdown("""
<style>
/* font & background */
html, body, [class*="css"]  {
    font-family: Inter, system-ui, -apple-system, "Segoe UI", Roboto, "Helvetica Neue", Arial;
    background: #F6F7FB;
}

/* Card */
.card {
    background-color: #fff;
    border-radius: 12px;
    padding: 18px;
    box-shadow: 0 6px 18px rgba(11,19,32,0.06);
}

/* small muted text */
.muted { color: #5B6770; font-size:13px; }

/* clickable headline */
.news-headline { font-weight:600; font-size:14px; margin-bottom:4px; }

/* metrics layout */
.metric-title { color:#5B6770; font-size:13px; }
.metric-value { font-weight:700; font-size:18px; }

/* make Plotly backgrounds match card */
.plotly-graph-div .main-svg { background: transparent !important; }
</style>
""", unsafe_allow_html=True)

# ---------- Header ----------
st.markdown("<div style='display:flex;align-items:center;gap:18px;margin-bottom:8px'>"
            "<h1 style='margin:0;padding:0;font-size:22px'>Analytics</h1>"
            "<div style='color:#5B6770;font-size:13px'>— Stock deep-dive & signal dashboard</div>"
            "</div>", unsafe_allow_html=True)

# ---------- Stock selector (searchable) ----------
stock_list = get_large_cap_list()
options = [f"{s['ticker']} — {s['name']}" for s in stock_list]
col0, col1 = st.columns([3,1])
with col0:
    selected = st.selectbox("Select stock", options=options, index=0, help="Type to search large-cap universe")

with col1:
    st.button("Refresh", help="Refresh data for the selected stock")

ticker = selected.split(" — ")[0]

# ---------- Top area: Sentiment + News ----------
top_left, top_right = st.columns([2,1], gap="large")

with top_left:
    st.markdown("<div class='card'>", unsafe_allow_html=True)
    st.markdown(f"<div style='display:flex;justify-content:space-between;align-items:center;margin-bottom:6px'>"
                f"<div style='font-weight:700'>Sentiment Trend — {ticker}</div>"
                f"<div style='color:#5B6770;font-size:13px'>Last 90 days</div></div>", unsafe_allow_html=True)
    # sentiment chart
    df_sent = get_sentiment_df(ticker)
    fig = go.Figure()
    fig.add_trace(go.Scatter(x=df_sent['date'], y=df_sent['sentiment'],
                             mode='lines', line=dict(color='#0F62FE', width=2),
                             fill='tozeroy', fillcolor='rgba(15,98,254,0.08)',
                             hovertemplate="%{x|%b %d, %Y}<br>Sentiment: %{y:.2f}<extra></extra>"))
    fig.update_layout(margin=dict(t=6,b=6,l=24,r=6), xaxis=dict(showgrid=False), yaxis=dict(title="Sentiment", zeroline=True))
    st.plotly_chart(fig, use_container_width=True, config={"displayModeBar": False})
    st.markdown("</div>", unsafe_allow_html=True)

with top_right:
    st.markdown("<div class='card'>", unsafe_allow_html=True)
    st.markdown("<div style='display:flex;justify-content:space-between;align-items:center;margin-bottom:8px'>"
                "<div style='font-weight:700'>Top News</div>"
                "<div style='color:#5B6770;font-size:12px'>Latest</div></div>", unsafe_allow_html=True)
    news = get_news_items(ticker)
    # height-limited inner scroll
    st.markdown("<div style='max-height:380px;overflow:auto;padding-right:6px'>", unsafe_allow_html=True)
    for n in news:
        st.markdown(f"<div style='margin-bottom:12px;'>"
                    f"<div class='news-headline'>{n['headline']}</div>"
                    f"<div class='muted'>{n['summary']}</div>"
                    f"<div style='font-size:12px;color:#8A94A6;margin-top:4px'>{n['source']}</div>"
                    f"</div>", unsafe_allow_html=True)
    st.markdown("</div>", unsafe_allow_html=True)
    st.markdown("</div>", unsafe_allow_html=True)

# ---------- Middle: Quarterly analysis (tabs) ----------
st.markdown("<div style='margin-top:14px'/>", unsafe_allow_html=True)
fin = get_quarterly_financials(ticker)

tab1, tab2, tab3 = st.tabs(["Revenue", "Profit", "Growth"])
with tab1:
    st.markdown("<div class='card'>", unsafe_allow_html=True)
    st.markdown("<div style='font-weight:700;margin-bottom:8px'>Quarterly Revenue</div>", unsafe_allow_html=True)
    fig_r = go.Figure()
    fig_r.add_trace(go.Bar(x=fin['quarter'], y=fin['revenue'], name='Revenue', marker_color='#0F62FE'))
    fig_r.add_trace(go.Scatter(x=fin['quarter'], y=fin['revenue'].pct_change().fillna(0)*100,
                               name='QoQ %', yaxis='y2', mode='lines+markers', marker=dict(color='#00A36C')))
    fig_r.update_layout(margin=dict(t=6,b=18), yaxis=dict(title='Revenue'), yaxis2=dict(title='QoQ %', overlaying='y', side='right'))
    st.plotly_chart(fig_r, use_container_width=True, config={"displayModeBar": False})
    st.markdown("</div>", unsafe_allow_html=True)

with tab2:
    st.markdown("<div class='card'>", unsafe_allow_html=True)
    st.markdown("<div style='font-weight:700;margin-bottom:8px'>Quarterly Profit</div>", unsafe_allow_html=True)
    fig_p = go.Figure()
    fig_p.add_trace(go.Bar(x=fin['quarter'], y=fin['profit'], name='Profit', marker_color='#0F62FE'))
    fig_p.add_trace(go.Line(x=fin['quarter'], y=(fin['profit'].pct_change().fillna(0)*100), name='YoY %', yaxis='y2', marker=dict(color='#FF6B6B')))
    fig_p.update_layout(margin=dict(t=6,b=18), yaxis=dict(title='Profit'), yaxis2=dict(title='%', overlaying='y', side='right'))
    st.plotly_chart(fig_p, use_container_width=True, config={"displayModeBar": False})
    st.markdown("</div>", unsafe_allow_html=True)

with tab3:
    st.markdown("<div class='card'>", unsafe_allow_html=True)
    st.markdown("<div style='font-weight:700;margin-bottom:8px'>Growth Metrics</div>", unsafe_allow_html=True)
    fig_g = px.line(fin, x='quarter', y='growth', markers=True)
    fig_g.update_traces(line=dict(color='#0F62FE'), marker=dict(size=6))
    fig_g.update_layout(margin=dict(t=6,b=18), yaxis=dict(title='Growth %'))
    st.plotly_chart(fig_g, use_container_width=True, config={"displayModeBar": False})
    st.markdown("</div>", unsafe_allow_html=True)

# ---------- Bottom: Fundamentals overview card grid ----------
st.markdown("<div style='margin-top:14px'/>", unsafe_allow_html=True)
fund = get_fundamentals(ticker)
# responsive two/three columns
cols = st.columns(3, gap="large")
i = 0
items = list(fund.items())
for idx, (k,v) in enumerate(items):
    col = cols[idx % 3]
    with col:
        st.markdown("<div class='card'>", unsafe_allow_html=True)
        st.markdown(f"<div class='metric-title'>{k}</div>")
        st.markdown(f"<div class='metric-value' style='margin-top:6px'>{v['value']} <span style='color:#5B6770;font-size:13px;margin-left:8px'>{v['delta']}</span></div>")
        # placeholder sparkline (small)
        spark = np.cumsum(np.random.randn(8))
        fig_s = go.Figure(data=go.Scatter(y=spark, mode='lines', line=dict(width=2, color='#0F62FE')))
        fig_s.update_layout(height=60, margin=dict(t=4,b=4,l=0,r=0), xaxis=dict(visible=False), yaxis=dict(visible=False))
        st.plotly_chart(fig_s, use_container_width=True, config={"displayModeBar": False})
        st.markdown("</div>", unsafe_allow_html=True)

# ---------- Footer small tips ----------
st.markdown("<div style='margin-top:10px;color:#8A94A6;font-size:13px'>"
            "Tip: Use the search box to quickly find any large-cap ticker. Charts are interactive — hover to inspect values."
            "</div>", unsafe_allow_html=True)
