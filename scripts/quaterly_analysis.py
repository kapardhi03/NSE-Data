# scripts/quarterly_analysis.py
import streamlit as st
import pandas as pd
import numpy as np
import altair as alt
from datetime import datetime
from typing import Tuple

# Quarter mapping consistent with your definition:
QUARTER_MAP = {
    1: ("Q1", (4, 6)),   # Apr-Jun
    2: ("Q2", (7, 9)),   # Jul-Sep
    3: ("Q3", (10, 12)), # Oct-Dec
    4: ("Q4", (1, 3)),   # Jan-Mar
}

def _assign_quarter(dt: pd.Timestamp) -> Tuple[int, int]:
    """Return (fiscal_quarter_number, fiscal_year) where Q1 is Apr-Jun."""
    m = dt.month
    y = dt.year
    # Q4 is Jan-Mar -> belongs to previous financial year ending Mar
    if 4 <= m <= 6:
        return 1, y
    if 7 <= m <= 9:
        return 2, y
    if 10 <= m <= 12:
        return 3, y
    # Jan-Mar (1..3) -> treat as Q4 of previous year as per Apr-Mar financial year
    return 4, y - 1

def compute_quarterly_returns(price_df: pd.DataFrame) -> pd.DataFrame:
    """
    price_df: DataFrame with at least columns ['Date', 'Close'] where 'Date' is datetime.
    Returns a DataFrame indexed by (Year) rows and columns Q1..Q4 with return %.
    """
    df = price_df.copy()
    df['Date'] = pd.to_datetime(df['Date'])
    df = df.sort_values('Date').reset_index(drop=True)

    # Assign quarter and fiscal year to each row
    q_cols = df['Date'].apply(lambda d: _assign_quarter(d))
    df['QuarterNum'] = q_cols.apply(lambda t: t[0])
    df['FY'] = q_cols.apply(lambda t: t[1])  # fiscal year label (year in which Apr-Jun belongs)

    # For each fiscal year & quarter, get first and last Close in that quarter
    groups = []
    for (fy, qn), group in df.groupby(['FY', 'QuarterNum']):
        first_close = group.iloc[0]['Close']
        last_close = group.iloc[-1]['Close']
        ret_pct = ((last_close - first_close) / first_close) * 100.0 if first_close != 0 else np.nan
        groups.append({'FY': fy, 'QuarterNum': qn, 'start_date': group.iloc[0]['Date'],
                       'end_date': group.iloc[-1]['Date'], 'return_pct': ret_pct})
    qdf = pd.DataFrame(groups)
    if qdf.empty:
        return pd.DataFrame()

    # Pivot into table Year x Quarter
    qdf['QuarterLabel'] = qdf['QuarterNum'].map(lambda n: QUARTER_MAP[n][0])
    pivot = qdf.pivot(index='FY', columns='QuarterLabel', values='return_pct').sort_index()
    # Ensure Q1..Q4 order present
    for label in ['Q1', 'Q2', 'Q3', 'Q4']:
        if label not in pivot.columns:
            pivot[label] = np.nan
    pivot = pivot[['Q1', 'Q2', 'Q3', 'Q4']]
    return pivot.round(2), qdf.set_index(['FY','QuarterNum'])

def streaks_for_quarter(pivot: pd.DataFrame, qlabel: str, min_streak: int = 3) -> dict:
    """
    Identify if a particular quarter (Q1..Q4) has min_streak of consecutive positive returns.
    Returns summary: { 'streak_exists': bool, 'longest_streak': int, 'years_of_longest': [years...] }
    """
    series = pivot[qlabel].dropna()
    pos = (series > 0).astype(int).values
    longest = 0
    current = 0
    end_idx = -1
    for i,v in enumerate(pos):
        if v==1:
            current += 1
            if current > longest:
                longest = current
                end_idx = i
        else:
            current = 0
    streak_exists = longest >= min_streak
    years = []
    if streak_exists:
        start = end_idx - longest + 1
        years = list(series.index[start:end_idx+1])
    return {'streak_exists': streak_exists, 'longest_streak': longest, 'years': years}

def dependency_summary(qdf_indexed):
    """
    Simple dependency check:
    For each (FY, QuarterNum) compute avg prev-quarter return and next-quarter return
    conditioned on whether the current quarter was positive.
    qdf_indexed is the long form DataFrame produced in compute_quarterly_returns (with index (FY, QuarterNum))
    """
    df = qdf_indexed.copy().reset_index()
    df = df.sort_values(['FY','QuarterNum'])
    # create a linear time ordering index to find prev/next
    df['time_index'] = range(len(df))
    # merge previous and next returns
    prev = df[['time_index','return_pct']].rename(columns={'time_index':'time_index_next','return_pct':'next_return_pct'})
    prev['time_index'] = prev['time_index_next'] - 1
    merged = pd.merge(df, prev[['time_index','next_return_pct']], on='time_index', how='left')

    prev2 = df[['time_index','return_pct']].rename(columns={'time_index':'time_index_prev','return_pct':'prev_return_pct'})
    prev2['time_index'] = prev2['time_index_prev'] + 1
    merged = pd.merge(merged, prev2[['time_index','prev_return_pct']], on='time_index', how='left')

    # Group by whether current quarter was positive
    pos = merged[merged['return_pct'] > 0]
    neg = merged[merged['return_pct'] <= 0]
    summary = {
        'when_current_positive': {
            'count': len(pos),
            'avg_prev_return': float(pos['prev_return_pct'].mean()),
            'avg_next_return': float(pos['next_return_pct'].mean())
        },
        'when_current_nonpos': {
            'count': len(neg),
            'avg_prev_return': float(neg['prev_return_pct'].mean()),
            'avg_next_return': float(neg['next_return_pct'].mean())
        }
    }
    return summary

# --- Rendering function for Streamlit ---
# --- Replace render_quarterly_ui with this improved UI version ---
import streamlit as st
import pandas as pd
import numpy as np
import altair as alt
from io import StringIO

def _format_pct(x):
    if pd.isna(x):
        return "—"
    return f"{x:.2f}%"

def _kpi_color(val):
    if pd.isna(val):
        return "#888888"
    return "#16a34a" if val > 0 else "#dc2626"

def _make_mini_sparkline(values):
    # returns a small altair chart for inline rendering
    df = pd.DataFrame({"i": list(range(len(values))), "v": values})
    if df.empty:
        return None
    chart = alt.Chart(df).mark_line().encode(
        x=alt.X('i:Q', axis=None),
        y=alt.Y('v:Q', axis=None)
    ).properties(width=80, height=30)
    return chart

def render_quarterly_ui(symbol: str, price_df: pd.DataFrame, container=None):
    """
    Enhanced Quarterly Analysis UI (visually improved, uses full right-side card layout).
    - symbol: ticker string
    - price_df: DataFrame with columns ['Date', 'Close'] where Date is datetime-like
    - container: optional Streamlit container (st or a column)
    """
    if container is None:
        container = st

    # Minimal CSS for card layout
    CSS = """
    <style>
    .q-card { background-color: rgba(255,255,255,0.02); border-radius:10px; padding:10px; margin-bottom:8px; }
    .kpi { display:flex; align-items:center; justify-content:space-between; padding:8px; border-radius:8px; }
    .kpi-title { font-size:12px; color:#cbd5e1; }
    .kpi-value { font-weight:700; font-size:16px; }
    .small-muted { color:#94a3b8; font-size:12px; }
    .table-wrap { overflow:auto; }
    </style>
    """

    container.markdown(CSS, unsafe_allow_html=True)

    # Compute pivot and long form
    pivot, long_qdf = compute_quarterly_returns(price_df)
    if isinstance(pivot, tuple):
        # earlier code sometimes returns (pivot, qdf). safe-check
        pivot = pivot

    if pivot.empty:
        container.info("Not enough data to compute quarterly returns.")
        return

    # Determine last 2 fiscal years to show
    max_year = pivot.index.max()
    min_year = max_year - 2  # last 2 years
    pivot_view = pivot.loc[(pivot.index >= min_year) & (pivot.index <= max_year)]
    if pivot_view.shape[0] == 0:
        container.info("No quarterly data in the last 2 years.")
        return

    # Top headline
    container.markdown(f"### Quarterly Analysis  **{symbol}**")
    container.markdown(f"<div class='small-muted'>Showing last 3 fiscal years: {min_year} - {max_year}</div>", unsafe_allow_html=True)

    # KPI row: show aggregated quarter averages across the 2 years and a mini sparkline per quarter
    kpis = []
    for q in ['Q1', 'Q2', 'Q3', 'Q4']:
        arr = pivot_view[q].dropna().astype(float).values if q in pivot_view.columns else np.array([])
        avg = float(np.nanmean(arr)) if arr.size else np.nan
        kpis.append((q, avg, arr))

    k1, k2 = container.columns([1.6, 1])  # main area + side summary

    # Left: main area card
    with k1:
        container.markdown("<div class='q-card'>", unsafe_allow_html=True)
        # KPI mini-cards row
        cols = container.columns(4)
        for idx, (qlabel, avg, arr) in enumerate(kpis):
            col = cols[idx]
            bg = _kpi_color(avg)
            with col:
                # colored small card using HTML
                html = f"""
                <div style='background:rgba(255,255,255,0.01); padding:8px; border-radius:8px; text-align:center'>
                  <div style='font-size:12px; color:#94a3b8'>{qlabel}</div>
                  <div style='font-size:18px; font-weight:700; color:{bg}; margin-top:4px'>{_format_pct(avg)}</div>
                  <div style='margin-top:6px'>{'' if len(arr)==0 else ''}</div>
                </div>
                """
                col.write(html, unsafe_allow_html=True)
        container.markdown("</div>", unsafe_allow_html=True)

        # Bottom main area: Heatmap + line chart side-by-side
        container.markdown("<div class='q-card' style='display:flex; gap:8px'>", unsafe_allow_html=True)
        left_sub, right_sub = container.columns([1.2, 1])

        # Prepare heatmap data (year x quarter cells)
        heat_df = pivot_view.reset_index().melt(id_vars='FY', value_vars=['Q1','Q2','Q3','Q4'],
                                               var_name='Quarter', value_name='ReturnPct').dropna()
        # Heatmap (Altair)
        if not heat_df.empty:
            heat = alt.Chart(heat_df).mark_rect().encode(
                x=alt.X('Quarter:N', sort=['Q1','Q2','Q3','Q4'], title='Quarter'),
                y=alt.Y('FY:O', sort=pivot_view.index.tolist(), title='Year'),
                color=alt.Color('ReturnPct:Q', scale=alt.Scale(scheme='greenblue'), title='Return %'),
                tooltip=['FY','Quarter','ReturnPct']
            ).properties(width=220, height=160)
            with left_sub:
                container.markdown("**Quarterly heatmap**")
                container.altair_chart(heat, use_container_width=True)
        else:
            with left_sub:
                container.info("No data for heatmap")

        # Line chart: chronological quarterly returns
        ts = pivot_view.reset_index().melt(id_vars='FY', value_vars=['Q1','Q2','Q3','Q4'],
                                          var_name='Quarter', value_name='ReturnPct').dropna()
        if not ts.empty:
            # build ordered label
            ts['QuarterNum'] = ts['Quarter'].map({'Q1':1,'Q2':2,'Q3':3,'Q4':4})
            ts['label'] = ts.apply(lambda r: f"{int(r['FY'])}Q{int(r['QuarterNum'])}", axis=1)
            ts = ts.sort_values(['FY','QuarterNum'])
            line = alt.Chart(ts).mark_line(point=True).encode(
                x=alt.X('label:N', sort=list(ts['label']), title='Quarter'),
                y=alt.Y('ReturnPct:Q', title='Return %'),
                tooltip=['label','ReturnPct']
            ).properties(width=260, height=160)
            with right_sub:
                container.markdown("**Quarterly returns — time series**")
                container.altair_chart(line, use_container_width=True)
        else:
            with right_sub:
                container.info("No data for time series")

        container.markdown("</div>", unsafe_allow_html=True)

    # Below: full styled table (one small card)
    container.markdown("<div class='q-card'>", unsafe_allow_html=True)
    container.markdown("**Detailed quarterly table (last 2 years)**")
    # Use pandas Styler to color cells (then render as HTML)
        # Use pandas Styler to color cells (then render as HTML) — use .to_html() which is widely supported
    styled_df = pivot_view.copy().astype(float)
    def style_func(v):
        if pd.isna(v):
            return ''
        color = '#c6f6d5' if v > 0 else ('#fed7d7' if v < 0 else '#f3f4f6')
        return f'background: {color}; color: #000; text-align: right; padding:4px;'

    try:
        sty = styled_df.style.format("{:.2f}%").applymap(lambda v: style_func(v))
        # to_html() works across pandas versions for Styler
        html = sty.to_html()
    except Exception:
        # fallback: simple DataFrame HTML (no cell coloring) if Styler fails
        html = styled_df.fillna('').to_html(classes="dataframe", float_format="%.2f%%")

    container.write(html, unsafe_allow_html=True)
    container.markdown("</div>", unsafe_allow_html=True)
