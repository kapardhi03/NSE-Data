# app_simple_min.py
import io, os
import streamlit as st
import pandas as pd
from pandas.api.types import CategoricalDtype
from datetime import datetime
from data_service_v2 import load_symbol_sets, load_mcap_cache, fetch_rows

st.set_page_config(page_title="NSE — Large Caps & Candidates", layout="wide")
st.title("NSE — Large Caps & Candidates")
st.caption("Minimal interface. Uses your existing engine & JSON symbol lists.")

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
        df = fetch_rows(symbols, mcap_cache=mcap_cache, max_workers=12, timeout_per=10)
        st.session_state["df"] = df
        st.session_state["last_dataset"] = dataset

df = st.session_state.get("df", pd.DataFrame())

# --- Diagnostics: ensure full coverage of requested symbols ---
requested_symbols = symbols
present_symbols = set(df["Symbol"].tolist()) if not df.empty and "Symbol" in df.columns else set()
missing_symbols = [s for s in requested_symbols if s not in present_symbols]
if missing_symbols:
    with st.expander(f"⚠️ Missing rows: {len(missing_symbols)} — click to view list"):
        st.write(missing_symbols)
    include_missing = st.checkbox("Include missing as blank rows (also affects downloads)", value=False, key="include_missing_blanks_app_")
    if include_missing:
        import pandas as _pd
        blanks = _pd.DataFrame({
            "Symbol": missing_symbols,
            "Name": missing_symbols,
            "MarketCap": _pd.Series([None]*len(missing_symbols)),
            "CMP": _pd.Series([None]*len(missing_symbols)),
            "PE": _pd.Series([None]*len(missing_symbols)),
            "Sector": _pd.Series(["Unknown"]*len(missing_symbols)),
            "PE Slab": _pd.Series([None]*len(missing_symbols)),
        })
        df = _pd.concat([df, blanks], ignore_index=True)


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
chosen_sector = st.selectbox("Sector", sector_options, index=0, key="sector_select")

if chosen_sector != "All Sectors":
    view = df[df["Sector"] == chosen_sector].copy()
else:
    view = df.copy()

# --- Sort controls ---
sort_col = st.radio("Sort by", ["None", "Sector", "PE Slab"], horizontal=True, index=1, key="sort_by_radio")
ascending = st.checkbox("Ascending", value=True, key="sort_ascending")

if sort_col == "Sector":
    view = view.sort_values(["Sector", "Name"], ascending=[ascending, True], na_position="last")
elif sort_col == "PE Slab":
    view = view.sort_values(["PE Slab", "Name"], ascending=[ascending, True], na_position="last")
else:
    view = view.sort_values(["Name"], ascending=True, na_position="last")

# --- Column order (no PEG) ---
ordered_cols = ["Symbol", "Name", "MarketCap", "CMP", "PE", "Sector"]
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
    file_name=f"{dataset.replace(' ','_').lower()}_{safe_sector}_{datetime.now().strftime('%Y%m%d_%H%M%S')}.csv",
    mime="text/csv",
)

buf = io.BytesIO()
with pd.ExcelWriter(buf, engine="openpyxl") as writer:
    view.to_excel(writer, sheet_name="Data", index=False)
st.download_button(
    "⬇️ Download Excel",
    data=buf.getvalue(),
    file_name=f"{dataset.replace(' ','_').lower()}_{safe_sector}_{datetime.now().strftime('%Y%m%d_%H%M%S')}.xlsx",
    mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
)

st.caption("Columns shown: Symbol, Name, MarketCap, CMP, PE, Sector (+ PE Slab for sorting).")
