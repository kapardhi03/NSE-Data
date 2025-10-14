"""
Stocks Tab Component

This module contains the UI logic for the Stocks tab in the DATA mode.
It displays large caps and candidate stocks with filtering, sorting, POC severity alerts,
and download functionality.
"""

import io
import streamlit as st
import pandas as pd
from pandas.api.types import CategoricalDtype
from datetime import datetime
from zoneinfo import ZoneInfo
import time
import logging

# Configure logging
logger = logging.getLogger(__name__)

# Timezone
IST = ZoneInfo("Asia/Kolkata")


def render_stocks_tab(
    cached_load_symbol_sets,
    cached_load_mcap_cache,
    cached_fetch_rows
):
    """
    Render the Stocks tab with dataset selection, filtering, sorting, and POC severity alerts.

    Args:
        cached_load_symbol_sets: Function to load symbol sets (large caps and candidates)
        cached_load_mcap_cache: Function to load market cap cache
        cached_fetch_rows: Function to fetch stock data rows
    """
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
            st.session_state.get("last_refresh") is None or
            (datetime.now() - (st.session_state.get("last_refresh") or datetime.min)).seconds > 300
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
                st.session_state["last_refresh"] = datetime.now()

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
        sort_options = ["None", "Symbol", "POC_Alert_Severity", "CMP_to_nearest_POC", "POC_1", "Grahams", "Market Cap", "PE", "Change%", "CValuation%"]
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
    elif sort_by == "POC_Alert_Severity":
        severity_order = ["LOW", "MEDIUM", "HIGH"]
        view["POC_Alert_Severity"] = pd.Categorical(
            view["POC_Alert_Severity"], categories=severity_order, ordered=True
        )
        view = view.sort_values("POC_Alert_Severity", ascending=ascending, na_position="last")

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
        "Symbol", "MarketCap", "CMP","POC_1", "POC_2", "POC_3",
        "POC_Diffs", "POC_Alert_Severity",
        "eps","EPS_TTM", "Growth", "Graham's Value",
        "PE", "PE Slab", "52WH", "52WL", "VWAP", "TradeVolume", "Change%", "CValuation%",
        "Public Holding %", "Promotor Holding %", "Promotor Pledge %",
        "Sector", "Status"
    ]

    view = view.reindex(columns=[c for c in display_cols if c in view.columns])

    # Display results

    # --- CSS for badges & blinking ---
    st.markdown("""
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
    """, unsafe_allow_html=True)

    # --- Compute counts ---
    try:
        poc_counts = view.get("POC_Alert_Severity", pd.Series(dtype=str)).fillna("LOW").astype(str)
        high_count = int((poc_counts.str.upper() == "HIGH").sum())
        med_count = int((poc_counts.str.upper() == "MEDIUM").sum())
        low_count = int((poc_counts.str.upper() == "LOW").sum())
    except Exception:
        high_count = med_count = low_count = 0

    # --- Render three inline toggles (checkbox + styled badge) ---
    # We place a tiny checkbox next to each badge; the badge reflects the checkbox state visually.
    col_h, col_m, col_l, col_info = st.columns([1,1,1,4], gap="small")

    with col_h:
        high_sel = st.checkbox("", key="poc_high_sel", value=False, help=f"Show only HIGH ({high_count})")
        # badge uses extra class when selected
        selected_cls = "poc-selected" if high_sel else ""
        blink_cls = "blink-high" if high_count > 0 else ""
        st.markdown(f'<div class="poc-badge poc-high {blink_cls} {selected_cls}">HIGH • {high_count}</div>', unsafe_allow_html=True)

    with col_m:
        med_sel = st.checkbox("", key="poc_med_sel", value=False, help=f"Show only MEDIUM ({med_count})")
        selected_cls = "poc-selected" if med_sel else ""
        blink_cls = "blink-medium" if med_count > 0 else ""
        st.markdown(f'<div class="poc-badge poc-medium {blink_cls} {selected_cls}">MEDIUM • {med_count}</div>', unsafe_allow_html=True)

    with col_l:
        low_sel = st.checkbox("", key="poc_low_sel", value=False, help=f"Show only LOW ({low_count})")
        selected_cls = "poc-selected" if low_sel else ""
        st.markdown(f'<div class="poc-badge poc-low steady-low {selected_cls}">LOW • {low_count}</div>', unsafe_allow_html=True)

    # --- Determine filter based on toggles ---
    selected = []
    if high_sel:
        selected.append("HIGH")
    if med_sel:
        selected.append("MEDIUM")
    if low_sel:
        selected.append("LOW")

    # Use the original 'view' DataFrame and filter only if any toggle selected
    if selected:
        filtered_view = view[view.get("POC_Alert_Severity", "").astype(str).str.upper().isin(selected)].copy()
    else:
        filtered_view = view.copy()

    # Recompute/display columns & Status exactly as before
    filtered_view = filtered_view.reindex(columns=[c for c in display_cols if c in filtered_view.columns])
    filtered_view["Status"] = filtered_view.apply(
        lambda row: "Yes" if pd.notnull(row.get("Graham's Value"))
                        and pd.notnull(row.get("CMP"))
                        and row["Graham's Value"] >= row["CMP"]
                    else "No",
        axis=1
    )

    # Display the normal dataframe (same style/behavior you had before)
    st.dataframe(
        filtered_view,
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
