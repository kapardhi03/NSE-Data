import os
import json
import datetime
import asyncio
import aiohttp
import logging
from typing import Dict, Any, List
from openai import OpenAI
from fundamentals_cache import load_fundamentals_cache

SUPPORTED_MODELS = ["gpt-4o-mini", "gemini-flash-2.5"]
DEFAULT_MODEL = "gpt-4o-mini"

NEWS_CACHE_FILE = "cache/news_cache.json"
os.makedirs("cache", exist_ok=True)

from dotenv import load_dotenv
load_dotenv()
client = OpenAI(api_key=os.getenv("OPENAI_API_KEY"))
logger = logging.getLogger(__name__)

# ---------------- Cache ----------------
def _load_news_cache() -> Dict[str, Any]:
    if os.path.exists(NEWS_CACHE_FILE):
        with open(NEWS_CACHE_FILE, "r") as f:
            return json.load(f)
    return {}

def _save_news_cache(cache: Dict[str, Any]):
    with open(NEWS_CACHE_FILE, "w") as f:
        json.dump(cache, f, indent=2)

def clear_news_cache():
    if os.path.exists(NEWS_CACHE_FILE):
        os.remove(NEWS_CACHE_FILE)

# ---------------- Core ----------------
def fetch_news_with_model(symbol: str, model: str = DEFAULT_MODEL) -> List[Dict[str, Any]]:
    query = f"""
    Fetch the latest financial and stock-related news about {symbol}.
    For each item, provide:
    - title
    - link
    - concise impact summary (≤50 words)
    - date (YYYY-MM-DD)
    - time (HH:MM IST)
    Respond ONLY in JSON array.
    """

    response = client.chat.completions.create(
        model=model,
        messages=[
            {"role": "system", "content": "You are a financial analyst and news aggregator."},
            {"role": "user", "content": query}
        ],
        # tools=[{"type": "web_search"}],
        temperature=0.2
    )

    raw = response.choices[0].message.content.strip()

    try:
        parsed = json.loads(raw)
        if isinstance(parsed, list):
            return parsed
    except Exception:
        pass

    now = datetime.datetime.now()
    return [
        {
            "title": "Parsing error: fallback news",
            "link": "",
            "summary": raw[:120],
            "date": now.strftime("%Y-%m-%d"),
            "time": now.strftime("%H:%M IST")
        }
    ]

import requests

def fetch_live_news(symbol: str, max_results: int = 5) -> List[Dict[str, Any]]:
    """
    Fetch live financial news for the given symbol using NewsAPI.
    """
    api_key = os.getenv("NEWS_API_KEY")
    if not api_key:
        raise RuntimeError("NEWS_API_KEY is not set in environment")

    url = "https://newsapi.org/v2/everything"
    params = {
        "q": symbol,
        "sortBy": "publishedAt",
        "language": "en",
        "pageSize": max_results,
        "apiKey": api_key,
    }

    resp = requests.get(url, params=params, timeout=30)
    if resp.status_code != 200:
        return [{
            "title": "News fetch failed",
            "link": "",
            "summary": f"Error {resp.status_code}: {resp.text[:100]}",
            "date": datetime.datetime.now().strftime("%Y-%m-%d"),
            "time": datetime.datetime.now().strftime("%H:%M IST"),
        }]

    data = resp.json()
    articles = data.get("articles", [])

    results = []
    for art in articles:
        published = art.get("publishedAt", "")
        try:
            dt = datetime.datetime.fromisoformat(published.replace("Z", "+00:00"))
            date_str = dt.strftime("%Y-%m-%d")
            time_str = dt.strftime("%H:%M IST")
        except Exception:
            date_str = datetime.datetime.now().strftime("%Y-%m-%d")
            time_str = datetime.datetime.now().strftime("%H:%M IST")

        results.append({
            "title": art.get("title"),
            "link": art.get("url"),
            "summary": art.get("description") or "",
            "date": date_str,
            "time": time_str,
        })
    return results

def analyze_news_with_fundamentals(symbol: str, news_items: List[Dict[str, Any]], model: str = DEFAULT_MODEL) -> Dict[str, Any]:
    fundamentals = load_fundamentals_cache().get(symbol, {})

    summaries = "\n".join([f"- {n['summary']}" for n in news_items])
    fundamentals_str = ", ".join([f"{k}: {v}" for k, v in fundamentals.items()])

    prompt = f"""
    Fundamentals of {symbol}: {fundamentals_str}

    News Summaries:
    {summaries}

    Tasks:
    1. Judge if the news is relevant to {symbol}.
    2. Create aggregated summary (≤80 words).
    3. Provide sentiment polarity (positive, negative, neutral) with confidence (0–1).
    4. If irrelevant, return None.

    Respond ONLY in JSON:
    {{
      "summary": "...",
      "sentiment": {{
        "polarity": "...",
        "confidence": 0.xx
      }}
    }}
    """

    response = client.chat.completions.create(
        model=model,
        messages=[
            {"role": "system", "content": "You are a financial reasoning model."},
            {"role": "user", "content": prompt},
        ],
        temperature=0.2
    )

    raw = response.choices[0].message.content.strip()
    try:
        return json.loads(raw)
    except Exception:
        return {
            "summary": raw[:200],
            "sentiment": {"polarity": "neutral", "confidence": 0.5},
        }

def get_symbol_news(symbol: str, model: str = DEFAULT_MODEL, use_cache: bool = True) -> Dict[str, Any]:
    cache = _load_news_cache()
    if symbol in cache and use_cache:
        return {symbol: cache[symbol]}

    # Step 1: Fetch live news
    news_items = fetch_live_news(symbol)

    # Step 2: Analyze with GPT
    analysis = analyze_news_with_fundamentals(symbol, news_items, model=model)

    result = {
        symbol: {
            "news": news_items,
            "summary": analysis.get("summary"),
            "sentiment": analysis.get("sentiment"),
        }
    }

    cache[symbol] = result[symbol]
    _save_news_cache(cache)
    return result


# ---------------- Parallel batch ----------------
async def _fetch_symbol(symbol: str, model: str, use_cache: bool, sem: asyncio.Semaphore):
    async with sem:
        loop = asyncio.get_event_loop()
        return await loop.run_in_executor(None, get_symbol_news, symbol, model, use_cache)

async def _gather_all(symbols: list, model: str, use_cache: bool, concurrency: int = 10):
    sem = asyncio.Semaphore(concurrency)
    tasks = [_fetch_symbol(sym, model, use_cache, sem) for sym in symbols]
    results = await asyncio.gather(*tasks)
    merged = {}
    for r in results:
        merged.update(r)
    return merged

def get_large_caps_news(model: str = DEFAULT_MODEL, force_refresh: bool = False) -> Dict[str, Any]:
    with open("large_caps_summary.json", "r") as f:
        data = json.load(f)

    # Handle dict or list formats
    if isinstance(data, dict):
        symbols = list(data.keys())
    elif isinstance(data, list):
        symbols = [item.get("symbol") or item.get("Symbol") or item.get("code")
                   for item in data if isinstance(item, dict)]
        symbols = [s for s in symbols if s]  # drop None
    else:
        symbols = []

    return asyncio.run(_gather_all(symbols, model, use_cache=not force_refresh, concurrency=10))
