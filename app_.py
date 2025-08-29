# app_simple_min.py
import io, os
import streamlit as st
import pandas as pd
from pandas.api.types import CategoricalDtype
from datetime import datetime
from zoneinfo import ZoneInfo

# 🔽 NOTE: added corp-action helpers here
from data_service_v2 import (
    load_symbol_sets,
    load_mcap_cache,
    fetch_rows,
    fetch_dividends_from_today,
    fetch_agms_from_today,
)

IST = ZoneInfo("Asia/Kolkata")

st.set_page_config(page_title="NSE — Large Caps & Candidates", layout="wide")
st.title("NSE — Large Caps & Candidates")
st.caption("Minimal interface. Uses your existing engine & JSON symbol lists.")

# ---------------- Tabs ----------------
tabs = st.tabs([
    "Stocks",
    "Dividends (Large Caps)",
    "AGMs with Dividends (Large Caps)"
])

# ============== TAB 1: Stocks (your existing screen) ==============
with tabs[0]:
    # --- Controls ---
    c1, c2 = st.columns([1,1])
    with c1:
        dataset = st.selectbox("Dataset", ["Large Caps", "Candidates"], index=0)
    with c2:
        refresh = st.button("🔄 Refresh")

    # --- Load symbols ---
    large_syms, cand_syms = load_symbol_sets()
    symbols = large_syms if dataset == "Large Caps" else cand_syms
    st.write(f"**Symbols:** {len(symbols)}")

    # --- Fetch ---
    need_fetch = refresh or "df" not in st.session_state or st.session_state.get("last_dataset") != dataset
    if need_fetch:
        with st.spinner("Fetching..."):
            cache_path = "market_caps_large.json" if dataset == "Large Caps" else "market_caps_candidates.json"
            mcap_cache = load_mcap_cache(cache_path) if os.path.exists(cache_path) else None
            df = fetch_rows(symbols, mcap_cache=mcap_cache, max_workers=12, timeout_per=10, force_refresh=refresh)
            st.session_state["df"] = df
            st.session_state["last_dataset"] = dataset

    df = st.session_state.get("df", pd.DataFrame())

    # --- Guard empty ---
    if df.empty:
        st.warning("No rows returned yet. Click Refresh, or check network / headers.")
        st.stop()

    # --- Normalize sector & PE slab types ---
    df = df.copy()
    df["Sector"] = (
        df["Sector"]
        .astype(str)
        .str.strip()
        .replace({"None": "Unknown", "nan": "Unknown"})
    )

    slab_order = ["0-10","10-20","20-30","30-40","40-50","50-100","100+"]
    df["PE Slab"] = df["PE Slab"].astype(CategoricalDtype(slab_order, ordered=True))

    # --- Sector filter ---
    sector_counts = df["Sector"].value_counts().sort_index()
    sector_options = ["All Sectors"] + list(sector_counts.index)
    chosen_sector = st.selectbox("Sector", sector_options, index=0)

    if chosen_sector != "All Sectors":
        view = df[df["Sector"] == chosen_sector].copy()
    else:
        view = df.copy()

    # --- Sort controls ---
    sort_col = st.radio("Sort by", ["None", "Sector", "PE Slab"], horizontal=True, index=1)
    ascending = st.checkbox("Ascending", value=True, key="sort_ascending")

    if sort_col == "Sector":
        view = view.sort_values(["Sector", "Name"], ascending=[ascending, True], na_position="last")
    elif sort_col == "PE Slab":
        view = view.sort_values(["PE Slab", "Name"], ascending=[ascending, True], na_position="last")
    else:
        view = view.sort_values(["Name"], ascending=True, na_position="last")

    # --- Column order (no PEG) ---
    ordered_cols = ["Symbol", "Name", "MarketCap", "CMP", "PE", "Sector", "52WH", "52WL", "VWAP", "TradeVolume", "Change%", "Public Holding %", "Promotor Holding %", "Promotor Pledge %"]
    # Keep PE Slab at the end so you can sort it in the UI too
    show_pe_slab = True
    if show_pe_slab and "PE Slab" in view.columns:
        display_cols = ordered_cols + ["PE Slab"]
    else:
        display_cols = ordered_cols
    view = view.reindex(columns=[c for c in display_cols if c in view.columns])

    # --- Table ---
    title_suffix = "" if chosen_sector == "All Sectors" else f"— {chosen_sector}"
    st.subheader(f"Stock Data {title_suffix}")
    st.dataframe(view, use_container_width=True, hide_index=True)

    # --- Downloads (filtered/sorted view) ---
    safe_sector = ("all" if chosen_sector == "All Sectors" else chosen_sector).replace(" ", "_").lower()
    csv_bytes = view.to_csv(index=False).encode("utf-8")
    st.download_button(
        "⬇️ Download CSV",
        data=csv_bytes,
        file_name=f"{dataset.replace(' ','_').lower()}_{safe_sector}_{datetime.now(IST).strftime('%Y%m%d_%H%M%S')}.csv",
        mime="text/csv",
    )

    buf = io.BytesIO()
    with pd.ExcelWriter(buf, engine="openpyxl") as writer:
        view.to_excel(writer, sheet_name="Data", index=False)
    st.download_button(
        "⬇️ Download Excel",
        data=buf.getvalue(),
        file_name=f"{dataset.replace(' ','_').lower()}_{safe_sector}_{datetime.now(IST).strftime('%Y%m%d_%H%M%S')}.xlsx",
        mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    )

    st.caption("Columns shown: Symbol, Name, MarketCap, CMP, PE, Sector (+ PE Slab for sorting)., 52WH, 52WL, VWAP, TradeVolume(Lakhs), Change%, Public Holding %, Promotor Holding %, Promotor Pledge %")

# ============== TAB 2: Dividends (Large Caps, from today) ==============
with tabs[1]:
    st.subheader("Dividends — Large Caps")
    large_syms, _ = load_symbol_sets()
    large_set = set(large_syms)

    days_ahead = st.slider("Days ahead", min_value=7, max_value=120, value=90, step=7, key="div_days")
    st.caption(f"Showing corporate actions from **{datetime.now(IST).strftime('%d-%m-%Y')}** to next **{days_ahead}** days (Asia/Kolkata).")

    with st.spinner("Fetching dividends..."):
        divs = fetch_dividends_from_today(days_ahead=days_ahead)  # list[dict]

    # Filter to large caps
    divs_large = [r for r in (divs or []) if isinstance(r, dict) and r.get("symbol") in large_set]

    # Show unique symbols quickly
    sym_set = sorted({r.get("symbol") for r in divs_large if r.get("symbol")})
    st.write(f"Unique symbols with dividends: **{len(sym_set)}**")
    st.code(", ".join(sym_set) or "—")

    # Table
    df_div = pd.DataFrame(divs_large)
    if not df_div.empty:
        # sort by exDate if present
        if "exDate" in df_div.columns:
            df_div["exDate_dt"] = pd.to_datetime(df_div["exDate"], errors="coerce", dayfirst=True)
            df_div = df_div.sort_values(["exDate_dt", "symbol"], na_position="last")
            df_div = df_div.drop(columns=["exDate_dt"])
        st.dataframe(df_div, use_container_width=True, hide_index=True)

        # Downloads
        csv_bytes = df_div.to_csv(index=False).encode("utf-8")
        st.download_button(
            "⬇️ Download CSV (Dividends — Large Caps)",
            data=csv_bytes,
            file_name=f"dividends_large_{datetime.now(IST).strftime('%Y%m%d_%H%M%S')}.csv",
            mime="text/csv",
        )
    else:
        st.info("No dividend rows for the selected horizon (or API returned empty).")

# ============== TAB 3: AGMs with Dividends (Large Caps, from today) ==============
with tabs[2]:
    st.subheader("AGMs — Large Caps WITH Dividends")
    large_syms, _ = load_symbol_sets()
    large_set = set(large_syms)

    days_ahead = st.slider("Days ahead", min_value=7, max_value=120, value=90, step=7, key="agm_days")
    st.caption(f"Using **Dividends** and **AGMs** from **{datetime.now(IST).strftime('%d-%m-%Y')}** to next **{days_ahead}** days (Asia/Kolkata).")

    with st.spinner("Fetching dividends & AGMs..."):
        divs = fetch_dividends_from_today(days_ahead=days_ahead)  # list[dict]
        agms = fetch_agms_from_today(days_ahead=days_ahead)       # list[dict]

    div_syms = {r.get("symbol") for r in (divs or []) if isinstance(r, dict) and r.get("symbol") in large_set}
    agm_filtered = [r for r in (agms or []) if isinstance(r, dict) and r.get("symbol") in div_syms]

    # Show unique symbols
    sym_set = sorted({r.get("symbol") for r in agm_filtered if r.get("symbol")})
    st.write(f"Unique symbols with BOTH Dividend & AGM: **{len(sym_set)}**")
    st.code(", ".join(sym_set) or "—")

    # Table
    df_agm = pd.DataFrame(agm_filtered)
    if not df_agm.empty:
        if "exDate" in df_agm.columns:
            df_agm["exDate_dt"] = pd.to_datetime(df_agm["exDate"], errors="coerce", dayfirst=True)
            df_agm = df_agm.sort_values(["exDate_dt", "symbol"], na_position="last")
            df_agm = df_agm.drop(columns=["exDate_dt"])
        st.dataframe(df_agm, use_container_width=True, hide_index=True)

        # Downloads
        csv_bytes = df_agm.to_csv(index=False).encode("utf-8")
        st.download_button(
            "⬇️ Download CSV (AGMs with Dividends — Large Caps)",
            data=csv_bytes,
            file_name=f"agms_with_dividends_large_{datetime.now(IST).strftime('%Y%m%d_%H%M%S')}.csv",
            mime="text/csv",
        )
    else:
        st.info("No AGM rows that also have dividends for the selected horizon (or API returned empty).")
