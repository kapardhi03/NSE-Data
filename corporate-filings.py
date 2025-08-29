# file: largecap_corporate_actions_next_month.py
from datetime import datetime, timedelta
import pandas as pd
import requests

# ---- YOUR INPUT -------------------------------------------------------
LARGECAP = [
    "RELIANCE","TCS","HDFCBANK","ICICIBANK","INFY","ITC","LICI","BHARTIARTL",
    "SBIN","LT","HINDUNILVR","BAJFINANCE","AXISBANK","SUNPHARMA","ADANIENT",
    # ... add all your large caps
]
# Window: equivalent to “Next 1 Month” on NSE
START = datetime.now().strftime("%d-%m-%Y")
END   = (datetime.now() + timedelta(days=31)).strftime("%d-%m-%Y")
# ----------------------------------------------------------------------

BASE = "https://www.nseindia.com"
API  = BASE + "/api/corporates-corporateActions"

HEADERS = {
    "user-agent": "Mozilla/5.0",
    "accept": "application/json, text/plain, */*",
    "referer": BASE + "/companies-listing/corporate-filings-actions",
}

def warm_session():
    s = requests.Session()
    # Hit a regular page first to receive cookies; then APIs will work
    s.get(BASE, headers=HEADERS, timeout=15)
    s.get(HEADERS["referer"], headers=HEADERS, timeout=15)
    return s

def fetch_actions(session, subject, start=START, end=END):
    params = {
        "index": "equities",
        "from_date": start,
        "to_date": end,
        "subject": subject,  # "Dividend" or "AGM"
    }
    r = session.get(API, headers=HEADERS, params=params, timeout=25)
    r.raise_for_status()
    j = r.json()
    # NSE usually returns {"data": [...]} but be defensive
    data = j["data"] if isinstance(j, dict) and "data" in j else j
    df = pd.DataFrame(data)
    if df.empty:
        return df
    # Normalize columns we care about
    keep_cols = [c for c in [
        "symbol","companyName","series","subject","purpose",
        "exDate","recordDate","bcStartDate","bcEndDate","meetingDate"
    ] if c in df.columns]
    return df[keep_cols].copy()

def earliest_date_rowwise(df, candidates):
    # Parse date cols and compute the earliest non-null per row
    for c in candidates:
        if c in df.columns:
            df[c] = pd.to_datetime(df[c], errors="coerce", format="%d-%b-%Y")
    ex = [c for c in candidates if c in df.columns]
    if not ex:
        df["_min_date"] = pd.NaT
    else:
        df["_min_date"] = df[ex].min(axis=1, skipna=True)
    return df

def summarize_per_symbol(df, label, date_candidates):
    if df.empty: 
        return pd.DataFrame(columns=["symbol", f"{label}_next_month", f"{label}_date"])
    df = earliest_date_rowwise(df, date_candidates)
    df = (
        df.sort_values(["symbol","_min_date"])
          .dropna(subset=["_min_date"])
          .groupby("symbol", as_index=False)
          .first()
    )
    out = pd.DataFrame({
        "symbol": df["symbol"].str.upper(),
        f"{label}_next_month": "Yes",
        f"{label}_date": df["_min_date"].dt.strftime("%d-%b-%Y")
    })
    return out

def run(symbols):
    syms = [s.upper() for s in symbols]
    s = warm_session()

    # Fetch
    div_raw = fetch_actions(s, "Dividend")
    agm_raw = fetch_actions(s, "AGM")

    # Filter to EQ + your large caps
    if not div_raw.empty:
        div_raw["symbol"] = div_raw["symbol"].str.upper()
        if "series" in div_raw.columns:
            div_raw = div_raw[div_raw["series"].str.upper().eq("EQ")]
        div_raw = div_raw[div_raw["symbol"].isin(syms)]

    if not agm_raw.empty:
        agm_raw["symbol"] = agm_raw["symbol"].str.upper()
        if "series" in agm_raw.columns:
            agm_raw = agm_raw[agm_raw["series"].str.upper().eq("EQ")]
        agm_raw = agm_raw[agm_raw["symbol"].isin(syms)]

    # Build per-symbol summaries
    div_sum = summarize_per_symbol(
        div_raw,
        label="dividend",
        date_candidates=["exDate","recordDate","bcStartDate","bcEndDate"]
    )
    agm_sum = summarize_per_symbol(
        agm_raw,
        label="agm",
        date_candidates=["meetingDate","exDate","recordDate","bcStartDate","bcEndDate"]
    )

    # Final table
    base = pd.DataFrame({"symbol": syms})
    out = (base.merge(div_sum, on="symbol", how="left")
                .merge(agm_sum, on="symbol", how="left")
                .assign(
                    dividend_next_month=lambda d: d["dividend_next_month"].fillna("No"),
                    agm_next_month=lambda d: d["agm_next_month"].fillna("No")
                )
                .rename(columns={"symbol":"SYMBOL"}))

    # Optional: map companyName if available from either pull
    names_src = pd.concat([div_raw[["symbol","companyName"]] if "companyName" in div_raw else pd.DataFrame(columns=["symbol","companyName"]),
                           agm_raw[["symbol","companyName"]] if "companyName" in agm_raw else pd.DataFrame(columns=["symbol","companyName"])],
                           ignore_index=True).dropna().drop_duplicates()
    if not names_src.empty:
        out = out.merge(names_src.rename(columns={"symbol":"SYMBOL"}), on="SYMBOL", how="left")
        out = out.rename(columns={"companyName":"COMPANY"})

    return out.sort_values("SYMBOL").reset_index(drop=True)

if __name__ == "__main__":
    df = run(LARGECAP)
    print(df.to_string(index=False))
