"""
Charts Mode Module

This module handles the CHARTS mode of the NSE Stock Analysis application.
It provides candlestick chart visualization with KPI metrics, price tables,
and quarterly analysis for selected stocks.
"""

import os
import io
import socket
import requests
import plotly.graph_objects as go
import pandas as pd
import streamlit as st
from datetime import datetime, timedelta
import numpy as np
import logging

# Logger
logger = logging.getLogger(__name__)


def _safe_html(s: str) -> str:
    """Sanitize HTML strings for safe display."""
    return (str(s) or "").replace("<", "").replace(">", "").replace("\n", "<br>").strip()


def small_sparkline(series, height=36):
    """Create a small sparkline chart for KPI visualization."""
    fig = go.Figure()
    if len(series) > 0:
        fig.add_trace(go.Scatter(x=list(range(len(series))), y=series, mode='lines', line=dict(width=1)))
        fig.update_yaxes(visible=False, fixedrange=True)
        fig.update_xaxes(visible=False, fixedrange=True)
    fig.update_layout(margin=dict(l=0,r=0,t=0,b=0), height=height, paper_bgcolor='rgba(0,0,0,0)', plot_bgcolor='rgba(0,0,0,0)')
    return fig


def render_charts_mode(cached_load_symbol_sets, render_quarterly_ui, compute_quarterly_returns):
    """
    Render the CHARTS mode with candlestick visualization.

    This function provides:
    - Dataset and symbol selection
    - Date range inputs for chart data
    - Candlestick chart rendering with volume overlay
    - KPI metrics (end price, high, low, average volume)
    - Price table with CSV/Excel download options
    - Quarterly analysis in expandable section

    Args:
        cached_load_symbol_sets: Function to load symbol sets
        render_quarterly_ui: Function to render quarterly analysis UI
        compute_quarterly_returns: Function to compute quarterly returns
    """

    st.set_page_config(page_title="Charts", layout="wide", initial_sidebar_state="auto")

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
