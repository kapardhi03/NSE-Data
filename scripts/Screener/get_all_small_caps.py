#!/usr/bin/env python3
"""
Fetch Screener.in raw screen results using cookies saved from Playwright.

Prereqs:
  pip install requests pandas openpyxl beautifulsoup4

Usage:
  python fetch_screener_with_saved_cookies.py
"""

import json
import time
from io import StringIO
from urllib.parse import urlparse, parse_qs, urlencode, urlunparse

import requests
import pandas as pd

# --- CONFIG ---
RAW_URL = "https://www.screener.in/screen/raw/?sort=&order=&source_id=&query=Market+capitalization+%3C%3D+500"
COOKIES_JSON_PATH = "screener_cookies.json"  # file written by your Playwright run
SAVE_CSV = "screener_smallcap_saved.csv"
SAVE_XLSX = "screener_smallcap_saved.xlsx"
SLEEP_BETWEEN_PAGES = 1.5
MAX_PAGES = 200
# ---------------

DEFAULT_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/120.0 Safari/537.36"
    ),
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Referer": "https://www.screener.in/",
}

def add_or_replace_query_param(url, key, value):
    p = urlparse(url)
    qs = parse_qs(p.query, keep_blank_values=True)
    qs[key] = [str(value)]
    new_query = urlencode(qs, doseq=True)
    return urlunparse((p.scheme, p.netloc, p.path, p.params, new_query, p.fragment))

def load_playwright_cookies_to_session(session, json_path):
    """
    Loads a Playwright cookies JSON (list of cookie dicts) into requests.Session.
    Playwright cookies are typically a list of dicts with fields including 'name' and 'value'.
    """
    with open(json_path, "r", encoding="utf-8") as fh:
        cookies = json.load(fh)

    # Build a simple name->value mapping first
    cookie_dict = {}
    for c in cookies:
        name = c.get("name")
        value = c.get("value", "")
        if name:
            cookie_dict[name] = value

    # update session cookies
    session.cookies.update(cookie_dict)

    # Also set a Cookie header fallback (some sites check header)
    cookie_header = "; ".join(f"{k}={v}" for k, v in cookie_dict.items())
    session.headers.update({"Cookie": cookie_header})
    return session

def fetch_screener_raw_with_cookies(raw_url, cookies_json, save_csv=None, save_xlsx=None,
                                    sleep_between_pages=1.5, max_pages=200):
    sess = requests.Session()
    sess.headers.update(DEFAULT_HEADERS)
    load_playwright_cookies_to_session(sess, cookies_json)

    all_dfs = []
    page = 1
    while page <= max_pages:
        url = add_or_replace_query_param(raw_url, "page", page)
        print(f"GET {url}")
        try:
            r = sess.get(url, timeout=25, allow_redirects=True)
        except requests.RequestException as e:
            print("Request failed:", e)
            break

        print("HTTP status:", r.status_code)
        if r.status_code != 200:
            # if cookie expired you might get 200 login page or 302; but handle non-200 anyway
            print("Non-200 response; stopping.")
            break

        # parse using pandas.read_html from StringIO to avoid FutureWarning
        html_text = r.text
        try:
            df_list = pd.read_html(StringIO(html_text), flavor="bs4")
        except ValueError:
            # no tables
            print("No tables found on page", page)
            # optionally, inspect html_text[:1000] for debugging or re-run playwright if expired
            break

        main_df = max(df_list, key=lambda d: d.shape[0] * d.shape[1])
        print("Parsed table shape:", main_df.shape)

        # drop rows where repeated header or S.No. is NaN
        if "S.No." in main_df.columns:
            main_df = main_df.dropna(subset=["S.No."])
            main_df = main_df[main_df["S.No."].astype(str).str.strip() != "S.No."]

        all_dfs.append(main_df)
        print(f"Appended page {page}, rows: {main_df.shape[0]}")

        # heuristic: screener pages ~25 rows; smaller means last page
        if main_df.shape[0] < 25:
            print("Less than typical page size — assuming last page.")
            break

        page += 1
        time.sleep(sleep_between_pages)

    if not all_dfs:
        print("No data fetched — exiting with empty DataFrame.")
        return pd.DataFrame()

    df = pd.concat(all_dfs, ignore_index=True)
    # drop duplicate columns if any, trim whitespace
    df = df.loc[:, ~df.columns.duplicated()]
    df = df.applymap(lambda x: x.strip() if isinstance(x, str) else x)
    df = df.reset_index(drop=True)

    # basic numeric conversions (commas/percent removal)
    for col in df.columns:
        if df[col].dtype == object:
            sample = df[col].dropna().astype(str)
            if not sample.empty and sample.str.replace(",", "").str.replace("%", "").str.replace("—", "").str.strip().str.match(r"^-?\d+(\.\d+)?$").any():
                df[col] = (
                    df[col]
                    .astype(str)
                    .str.replace(",", "", regex=False)
                    .str.replace("%", "", regex=False)
                    .str.replace("—", "", regex=False)
                    .replace({"": None})
                )
                df[col] = pd.to_numeric(df[col], errors="ignore")

    if save_csv:
        df.to_csv(save_csv, index=False)
        print("Saved CSV ->", save_csv)
    if save_xlsx:
        df.to_excel(save_xlsx, index=False)
        print("Saved XLSX ->", save_xlsx)

    return df

if __name__ == "__main__":
    df = fetch_screener_raw_with_cookies(
        RAW_URL,
        COOKIES_JSON_PATH,
        save_csv=SAVE_CSV,
        save_xlsx=SAVE_XLSX,
        sleep_between_pages=SLEEP_BETWEEN_PAGES,
        max_pages=MAX_PAGES,
    )
    print("Total rows fetched:", len(df))
    print(df.head())
