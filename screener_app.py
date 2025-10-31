# app_streamlit_screener.py
import streamlit as st
import pandas as pd
import numpy as np
from io import BytesIO

st.set_page_config(page_title="Screener.in - Simple Viewer", layout="wide")

# ---------------------------
# Helpers
# ---------------------------
@st.cache_data
def load_data_from_file(uploaded_file):
    if uploaded_file is None:
        # try default filename
        try:
            df = pd.read_csv("screener_smallcap_saved.csv", encoding="utf-8")
        except FileNotFoundError:
            st.warning("No default CSV found. Please upload one using the uploader above.")
            return pd.DataFrame()
    else:
        name = uploaded_file.name.lower()
        if name.endswith(".csv"):
            df = pd.read_csv(uploaded_file)
        elif name.endswith((".xls", ".xlsx")):
            df = pd.read_excel(uploaded_file)
        else:
            st.error("Please upload a CSV or Excel file.")
            return pd.DataFrame()
    return df

def detect_column(df, keywords):
    """Return the first column name that contains any of the keywords (case-insensitive)."""
    cols = df.columns.tolist()
    for k in keywords:
        for c in cols:
            if k.lower() in c.lower():
                return c
    return None

def to_numeric_clean(series):
    """Try to coerce a series to numeric by removing commas, percent marks, and non-numeric chars."""
    s = series.astype(str).fillna("").str.replace(",", "", regex=False)
    s = s.str.replace("%", "", regex=False).str.replace("—", "", regex=False)
    # remove non-digit leading/trailing characters (like 'Rs.' or 'Rs.Cr.')
    s = s.str.replace(r"[^\d\.\-]", "", regex=True)
    return pd.to_numeric(s, errors="coerce")

def download_df_as_csv(df):
    return df.to_csv(index=False).encode("utf-8")

def download_df_as_excel(df):
    bio = BytesIO()
    df.to_excel(bio, index=False, engine="openpyxl")
    bio.seek(0)
    return bio

# ---------------------------
# UI - file load
# ---------------------------
col1, col2 = st.columns([3, 1])
with col1:
    uploaded = st.file_uploader("Upload CSV/XLSX (optional)", type=["csv", "xls", "xlsx"])
with col2:
    st.write("")  # spacer
    if st.button("Reload default CSV"):
        uploaded = None  # will trigger reload from default CSV

df = load_data_from_file(uploaded)

if df.empty:
    st.stop()

# Make a working copy
df_original = df.copy()

# Trim whitespace from string cols
for c in df_original.select_dtypes(include="object").columns:
    df_original[c] = df_original[c].astype(str).str.strip()

# ---------------------------
# Auto-detect important columns
# ---------------------------
pe_col = detect_column(df_original, ["p/e", "pe", "p e"])
mcap_col = detect_column(df_original, ["market cap", "mar cap", "marcap", "market_cap", "rs.cr", "rs.cr.", "rscr", "rs. cr", "marketcapitalization", "marketcapitalisation"])
sector_col = detect_column(df_original, ["sector", "industry", "group"])

# Provide small helper text
st.markdown("---")
st.markdown("**Auto-detected columns:**")
st.write({
    "PE column": pe_col or "Not detected",
    "MarketCap column": mcap_col or "Not detected",
    "Sector column": sector_col or "Not detected",
})

# Allow the user to override detections
st.markdown("You can override detected columns below (useful if detection misfires).")
with st.expander("Manual column selection (optional)"):
    pe_col = st.selectbox("Select P/E column (or None)", options=[None] + list(df_original.columns), index=(0 if pe_col is None else list(df_original.columns).index(pe_col)+1))
    mcap_col = st.selectbox("Select MarketCap column (or None)", options=[None] + list(df_original.columns), index=(0 if mcap_col is None else list(df_original.columns).index(mcap_col)+1))
    sector_col = st.selectbox("Select Sector column (or None)", options=[None] + list(df_original.columns), index=(0 if sector_col is None else list(df_original.columns).index(sector_col)+1))

# ---------------------------
# Prepare numeric columns for sliders
# ---------------------------
df = df_original.copy()

if pe_col:
    try:
        df["_pe_numeric"] = to_numeric_clean(df[pe_col])
    except Exception:
        df["_pe_numeric"] = pd.to_numeric(df[pe_col], errors="coerce")
else:
    df["_pe_numeric"] = np.nan

if mcap_col:
    try:
        df["_mcap_numeric"] = to_numeric_clean(df[mcap_col])
    except Exception:
        df["_mcap_numeric"] = pd.to_numeric(df[mcap_col], errors="coerce")
else:
    df["_mcap_numeric"] = np.nan

# Good defaults for sliders: compute min/max ignoring NaN
pe_min = float(np.nanmin(df["_pe_numeric"])) if df["_pe_numeric"].notna().any() else 0.0
pe_max = float(np.nanmax(df["_pe_numeric"])) if df["_pe_numeric"].notna().any() else 100.0
mcap_min = float(np.nanmin(df["_mcap_numeric"])) if df["_mcap_numeric"].notna().any() else 0.0
mcap_max = float(np.nanmax(df["_mcap_numeric"])) if df["_mcap_numeric"].notna().any() else 1_000_000.0

# ---------------------------
# Filters UI
# ---------------------------
st.markdown("---")
st.header("Filters")

col_a, col_b, col_c = st.columns(3)

with col_a:
    st.subheader("PE range")
    if df["_pe_numeric"].notna().any():
        pe_range = st.slider("P/E (min - max)", min_value=float(np.floor(pe_min)), max_value=float(np.ceil(pe_max)), value=(max(0.0, float(np.floor(pe_min))), float(np.ceil(pe_max))))
    else:
        st.info("P/E numeric data not available (choose column manually above).")
        pe_range = (0.0, float(pe_max))

with col_b:
    st.subheader("Market Cap range")
    if df["_mcap_numeric"].notna().any():
        # Let user choose units: show numbers in Rs.Cr. if mcap seems in crores
        # We will show raw numeric slider (units are same as detected column numeric)
        mcap_range = st.slider("Market Cap (min - max)", min_value=float(np.floor(mcap_min)), max_value=float(np.ceil(mcap_max)), value=(float(np.floor(mcap_min)), float(np.ceil(mcap_max))))
    else:
        st.info("MarketCap numeric data not available (choose column manually above).")
        mcap_range = (0.0, float(mcap_max))

with col_c:
    st.subheader("Sectors / Industry")
    if sector_col:
        sector_choices = sorted(df[sector_col].dropna().unique().astype(str).tolist())
        selected_sectors = st.multiselect("Pick sectors (empty = all)", options=sector_choices, default=[])
    else:
        selected_sectors = []
        st.info("Sector column not detected — you can search textually below.")

st.markdown("Quick text filter (applies substring search across all fields):")
text_query = st.text_input("Search (substring across all columns)", value="")

# ---------------------------
# Apply filters
# ---------------------------
filtered = df.copy()

# PE filter
if df["_pe_numeric"].notna().any():
    low_pe, high_pe = pe_range
    filtered = filtered[(filtered["_pe_numeric"].isna()) | ((filtered["_pe_numeric"] >= low_pe) & (filtered["_pe_numeric"] <= high_pe))]

# Market cap filter
if df["_mcap_numeric"].notna().any():
    low_m, high_m = mcap_range
    filtered = filtered[(filtered["_mcap_numeric"].isna()) | ((filtered["_mcap_numeric"] >= low_m) & (filtered["_mcap_numeric"] <= high_m))]

# Sector filter
if sector_col and selected_sectors:
    filtered = filtered[filtered[sector_col].astype(str).isin(selected_sectors)]

# Text query across all visible fields
if text_query:
    mask = None
    q = text_query.strip().lower()
    for c in filtered.columns:
        # skip helper internal columns
        if c.startswith("_"):
            continue
        # convert column to string safely
        col_vals = filtered[c].astype(str).str.lower()
        match = col_vals.str.contains(q, na=False)
        mask = match if mask is None else (mask | match)
    if mask is not None:
        filtered = filtered[mask]

# ---------------------------
# Visible columns and sorting
# ---------------------------
st.markdown("---")
st.header("View & Export")

all_cols = [c for c in filtered.columns if not c.startswith("_")]
cols_to_show = st.multiselect("Columns to display", options=all_cols, default=all_cols[:min(10, len(all_cols))])

sort_col = st.selectbox("Sort by column (or None)", options=[None] + all_cols, index=0)
sort_asc = st.radio("Sort order", options=["Ascending", "Descending"], index=0) == "Ascending"

display_df = filtered[cols_to_show] if cols_to_show else filtered[all_cols]
if sort_col:
    try:
        display_df = display_df.sort_values(by=sort_col, ascending=sort_asc, na_position="last")
    except Exception:
        # fallback if non-sortable
        pass

st.write(f"Rows: {len(display_df)}")
st.dataframe(display_df, use_container_width=True)

# Download buttons
colx1, colx2 = st.columns(2)
with colx1:
    csv_bytes = download_df_as_csv(display_df)
    st.download_button("Download CSV", data=csv_bytes, file_name="screener_filtered.csv", mime="text/csv")
with colx2:
    excel_bio = download_df_as_excel(display_df)
    st.download_button("Download Excel", data=excel_bio, file_name="screener_filtered.xlsx", mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")

st.markdown("---")
st.caption("Note: PE and MarketCap detection is heuristic — verify columns in the 'Manual column selection' expander if results look off.")
