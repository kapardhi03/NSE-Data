# NSE Large Cap Dashboard (Prototype)

A minimal, low-latency Streamlit interface that uses your existing **NseUtility.py** and **NSE_Download.py** (unchanged) to:
- Pull **Large Cap** stocks,
- Show **Name, CMP, Market Cap, Sector, PE (stock)**,
- Bucket PE into slabs (0–10, 10–20, ...),
- Provide a **Refresh** button to re-fetch live values,
- Export to CSV/Excel.

> PEG is included as a column but left **N/A** because the current utilities don’t expose growth %. You can later wire in an EPS growth source and the app will compute PEG = PE / growth.

## File layout

```
your_repo_or_folder/
├── NseUtility.py          # (provided by you; unchanged)
├── NSE_Download.py        # (provided by you; unchanged)
├── app.py                 # Streamlit UI
├── data_service.py        # Thin wrapper around NseUtility
├── requirements.txt
└── README.md
```

## Quick start

1. **Install deps** (use a fresh venv if possible):
   ```bash
   pip install -r requirements.txt
   ```

2. **Run the app**:
   ```bash
   streamlit run app.py
   ```

3. In the UI, click **Refresh** to fetch the latest values.

## Notes on latency

- We use a **ThreadPoolExecutor** with a sensible worker count to parallelize per-symbol fetches without hammering NSE.
- A **single pass** fetches: CMP (lastPrice), Market Cap, Sector, and stock PE (from `equity_info()['priceInfo']['pE']`).  
- If NSE is rate-limiting, reduce `MAX_WORKERS` in `data_service.py` or increase `REQUEST_TIMEOUT`.  
- For extremely low latency, consider pre-selecting the large-cap universe once and only refreshing prices/PE in short bursts.

## Exports

- Use the buttons at the bottom of the page to download **CSV** or **Excel** of the current table.
