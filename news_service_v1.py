import os
import json
import datetime
import asyncio
import aiohttp
import logging
import threading
from typing import Dict, Any, List, Optional

from openai import OpenAI
from fundamentals_cache import load_fundamentals_cache

SUPPORTED_MODELS = ["gpt-4o-mini", "gemini-flash-2.5"]
DEFAULT_MODEL = "gpt-4o-mini"

NEWS_CACHE_FILE = "cache/news_cache.json"
os.makedirs("cache", exist_ok=True)

from dotenv import load_dotenv
load_dotenv()

logger = logging.getLogger(__name__)

# ---------------- OpenAI lazy client ----------------
_client_lock = threading.Lock()
_client_instance = None

def get_openai_client():
    """
    Return a singleton OpenAI client created with the current OPENAI_API_KEY.
    Recreate the client if the key changes.
    Raises RuntimeError if key missing.
    """
    global _client_instance
    key = os.getenv("OPENAI_API_KEY")
    if not key:
        logger.error("OPENAI_API_KEY not set in environment (get_openai_client)")
        raise RuntimeError("OPENAI_API_KEY not set in environment")

    with _client_lock:
        if _client_instance is None:
            _client_instance = OpenAI(api_key=key)
            return _client_instance

        # Defensive: if key changed, recreate client
        existing_key = None
        try:
            existing_key = getattr(_client_instance, "api_key", None)
        except Exception:
            existing_key = None

        if existing_key != key:
            logger.info("OPENAI_API_KEY changed — recreating OpenAI client")
            _client_instance = OpenAI(api_key=key)

        return _client_instance

# ---------------- Cache helpers ----------------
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

    try:
        client = get_openai_client()
        response = client.chat.completions.create(
            model=model,
            messages=[
                {"role": "system", "content": "You are a financial analyst and news aggregator."},
                {"role": "user", "content": query}
            ],
            temperature=0.2
        )
        raw = response.choices[0].message.content.strip()
    except Exception as e:
        logger.exception("OpenAI fetch_news_with_model failed")
        raw = f"OpenAI error: {e}"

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

# Replace/override your existing fetch_live_news and get_symbol_news with this enhanced version.

def fetch_live_news(query: str, max_results: int = 10) -> List[Dict[str, Any]]:
    """
    Robust NewsAPI retrieval.
    - Uses NEWS_API_KEY env var.
    - Returns list of dicts:
        { "title", "link", "summary", "date", "time", "source", "image" }
    - Deduplicates by title+link.
    - Gracefully returns [] if API key missing or call fails.
    """
    from datetime import datetime
    api_key = os.getenv("NEWS_API_KEY")
    if not api_key:
        logger.warning("NEWS_API_KEY not set; returning empty list from fetch_live_news")
        return []

    url = "https://newsapi.org/v2/everything"
    params = {
        "q": query,
        "sortBy": "publishedAt",
        "language": "en",
        "pageSize": max_results,
        "page": 1,
        "apiKey": api_key,
    }

    try:
        resp = requests.get(url, params=params, timeout=15)
    except Exception:
        logger.exception("requests.get to NewsAPI failed")
        return []

    if resp.status_code != 200:
        logger.error("NewsAPI error %s: %s", resp.status_code, (resp.text or "")[:500])
        return []

    data = resp.json()
    articles = data.get("articles", []) or []
    results: List[Dict[str, Any]] = []
    seen = set()
    for art in articles:
        title = (art.get("title") or "").strip()
        link = (art.get("url") or "").strip()
        if not title and not link:
            continue
        dedupe_key = (title, link)
        if dedupe_key in seen:
            continue
        seen.add(dedupe_key)

        published = art.get("publishedAt", "")
        # normalize published -> date, time in IST if possible
        try:
            dt = datetime.fromisoformat(published.replace("Z", "+00:00"))
            # convert to IST timezone if timezone aware
            try:
                dt_ist = dt.astimezone(ZoneInfo("Asia/Kolkata"))
            except Exception:
                dt_ist = dt
            date_str = dt_ist.strftime("%Y-%m-%d")
            time_str = dt_ist.strftime("%H:%M IST")
        except Exception:
            date_str = datetime.now().strftime("%Y-%m-%d")
            time_str = datetime.now().strftime("%H:%M IST")

        image = art.get("urlToImage") or art.get("image") or None
        source = (art.get("source") or {}).get("name", "")

        summary = art.get("description") or art.get("content") or ""

        results.append({
            "title": title,
            "link": link,
            "summary": summary,
            "date": date_str,
            "time": time_str,
            "source": source,
            "image": image
        })

        if len(results) >= max_results:
            break

    return results


def get_symbol_news(symbol: str,
                    model: str = "gpt-4o-mini",
                    use_cache: bool = True,
                    max_results: int = 10,
                    sector: Optional[str] = None) -> Dict[str, Any]:
    """
    Improved symbol-level news fetcher + analysis.

    - Attempts NewsAPI using multiple query patterns (symbol, company name from fundamentals, sector).
    - Falls back to `fetch_news_with_model` (OpenAI) if NewsAPI returns nothing or key missing.
    - Runs analyze_news_with_fundamentals to create summary & sentiment (keeps your existing analyzer).
    - Caches result in NEWS_CACHE_FILE via _load_news_cache/_save_news_cache.

    Returns:
      { symbol: {
          "news": [...],
          "summary": "...",
          "sentiment": {...},
          "evidence": [...],
          "last_fetched": "YYYY-MM-DDTHH:MM:SSZ"
        }
      }
    """
    cache = _load_news_cache()
    key = f"symbol::{symbol}"
    if use_cache and key in cache:
        try:
            return {symbol: cache[key]}
        except Exception:
            # fall through to refresh if cache corrupt
            logger.warning("Cache read failed for %s, refreshing", key)

    # Build queries: prefer company name if available
    fundamentals = load_fundamentals_cache().get(symbol, {}) or {}
    company_name_candidates = []
    # common keys that might contain company name
    for k in ("Name", "Company", "companyName", "company", "name"):
        if k in fundamentals and fundamentals[k]:
            company_name_candidates.append(str(fundamentals[k]))

    # Compose prioritized queries
    queries = []
    # 1) symbol exact + India context
    queries.append(f"\"{symbol}\" stock India OR share price OR NSE OR BSE")
    # 2) company name if known (most relevant)
    if company_name_candidates:
        cname = company_name_candidates[0]
        queries.append(f"\"{cname}\" India stock OR earnings OR results OR acquisition OR contract")
        # a shorter name fallback
        queries.append(f"{cname} stock India OR {symbol} stock")
    # 3) sector context if provided
    if sector:
        queries.append(f"{sector} India stocks OR sector news")
    # 4) generic fallback
    queries.append(f"{symbol} India OR {symbol} stock market")

    news_items: List[Dict[str, Any]] = []
    # Try NewsAPI from queries until we have enough items
    for q in queries:
        try:
            batch = fetch_live_news(q, max_results=max_results)
        except Exception:
            logger.exception("fetch_live_news failed for query: %s", q)
            batch = []

        # append unique items
        for it in batch:
            key_pair = (it.get("title", ""), it.get("link", ""))
            if not any((existing.get("title",""), existing.get("link","")) == key_pair for existing in news_items):
                news_items.append(it)
            if len(news_items) >= max_results:
                break
        if len(news_items) >= max_results:
            break

    # If NewsAPI returned nothing, fallback to model-based retrieval (if enabled)
    if not news_items:
        logger.info("NewsAPI returned no items for %s; falling back to model retrieval", symbol)
        try:
            model_news = fetch_news_with_model(symbol, model=model)
            # normalize model output into same shape
            normalized = []
            for art in model_news[:max_results]:
                title = art.get("title") or art.get("headline") or ""
                link = art.get("link") or art.get("url") or ""
                summary = art.get("summary") or art.get("impact") or art.get("description") or ""
                date = art.get("date") or datetime.now().strftime("%Y-%m-%d")
                time_str = art.get("time") or datetime.now().strftime("%H:%M IST")
                image = art.get("image") or art.get("thumbnail") or None
                source = art.get("source") or ""
                normalized.append({
                    "title": title,
                    "link": link,
                    "summary": summary,
                    "date": date,
                    "time": time_str,
                    "source": source,
                    "image": image
                })
            news_items = normalized
        except Exception:
            logger.exception("Model-based fallback failed")

    # If still no items, return empty result with a clear message in summary
    if not news_items:
        analysis = {
            "irrelevant": True,
            "summary": f"No recent news found for {symbol}.",
            "sentiment": {"polarity": "neutral", "confidence": 0.0, "reason": "no news retrieved"},
            "evidence": []
        }
        out = {
            "news": [],
            "summary": analysis.get("summary"),
            "sentiment": analysis.get("sentiment"),
            "evidence": analysis.get("evidence", []),
            "last_fetched": datetime.utcnow().isoformat() + "Z"
        }
        cache[key] = out
        _save_news_cache(cache)
        return {symbol: out}

    # Run your analyzer (this uses your existing analyze_news_with_fundamentals)
    analysis = analyze_news_with_fundamentals(symbol_or_label=symbol, news_items=news_items, fundamentals=fundamentals, model=model)

    # Ensure each news item has standardized keys (image -> image)
    for it in news_items:
        # unify image keys across sources
        if not it.get("image"):
            for alt in ("urlToImage", "image", "image_url", "thumbnail", "cover"):
                if it.get(alt):
                    it["image"] = it.get(alt)
                    break

    out = {
        "news": news_items,
        "summary": analysis.get("summary"),
        "sentiment": analysis.get("sentiment"),
        "evidence": analysis.get("evidence", []),
        "last_fetched": datetime.utcnow().isoformat() + "Z"
    }

    # Cache & return
    try:
        cache[key] = out
        _save_news_cache(cache)
    except Exception:
        logger.exception("Failed to write news cache for %s", key)

    return {symbol: out}


# --- Modified analyze function: tolerant if fundamentals empty ---
def analyze_news_with_fundamentals(symbol_or_label: str,
                                   news_items: List[Dict[str, Any]],
                                   fundamentals: Optional[Dict[str, Any]] = None,
                                   model: str = "gpt-4o-mini") -> Dict[str, Any]:
    """
    Analyze news_list with optional fundamentals dict.
    Returns a stable dict:
    {
      "irrelevant": bool,
      "summary": str | None,
      "sentiment": {"polarity": "...", "confidence": 0.xx, "reason": "..."},
      "evidence": [..]
    }
    """
    # compact fundamentals string (top keys)
    fund_items = []
    if fundamentals:
        for i, (k, v) in enumerate(fundamentals.items()):
            if i >= 8:
                break
            val = str(v)
            if len(val) > 120:
                val = val[:117] + "..."
            fund_items.append(f"{k}: {val}")
    fundamentals_str = "; ".join(fund_items) if fund_items else "No fundamentals provided"

    # build concise news summaries (safe fallback)
    summaries = []
    for n in news_items[:12]:  # limit items in-prompt
        s = n.get("summary") or n.get("title") or ""
        summaries.append(f"- {s}" if s else "- (no summary)")

    prompt = f"""
Fundamentals: {fundamentals_str}

News items (up to 12):
{"\n".join(summaries)}

You are an Expert financial analyst. Tasks:
1) Decide whether this news is relevant to '{symbol_or_label}' (true/false).
2) If relevant, produce an aggregated summary (<=80 words).
3) Provide sentiment: polarity (positive|negative|neutral), confidence (0.0-1.0), and a 1-2 sentence reason.
4) Provide up to 3 evidence bullets (short).
5) MUST respond ONLY with JSON object using keys:
   irrelevant: bool,
   summary: str|null,
   sentiment: {{"polarity":str,"confidence":float,"reason":str}},
   evidence: [str,...]
Example:
{{"irrelevant": false, "summary":"...", "sentiment":{{"polarity":"positive","confidence":0.85,"reason":"..."}}, "evidence":["item1","item2"]}}
Respond with the JSON only.
"""

    try:
        client = get_openai_client()
        response = client.chat.completions.create(
            model=model,
            messages=[
                {"role": "system", "content": "You are a financial reasoning model. Be concise and output only JSON."},
                {"role": "user", "content": prompt},
            ],
            temperature=0.15,
            max_tokens=600,
        )
        raw = response.choices[0].message.content.strip()
    except Exception as e:
        logger.exception("OpenAI analyze call failed")
        return {
            "irrelevant": True,
            "summary": None,
            "sentiment": {"polarity": "neutral", "confidence": 0.5, "reason": "model call failed"},
            "evidence": []
        }

    # robust JSON extraction (simple heuristic)
    def _extract_json(text: str):
        start = text.find("{")
        if start == -1:
            return None
        depth = 0
        for i in range(start, len(text)):
            if text[i] == "{":
                depth += 1
            elif text[i] == "}":
                depth -= 1
                if depth == 0:
                    return text[start:i+1]
        return None

    js = _extract_json(raw) or raw
    try:
        parsed = json.loads(js)
    except Exception:
        # try single-quote fix
        try:
            parsed = json.loads(js.replace("'", '"'))
        except Exception:
            logger.warning("Failed to parse model output; returning fallback")
            return {
                "irrelevant": True,
                "summary": raw[:200],
                "sentiment": {"polarity": "neutral", "confidence": 0.5, "reason": "unparseable model output"},
                "evidence": []
            }

    # normalize parsed fields
    irr = bool(parsed.get("irrelevant", False))
    summary = parsed.get("summary") if not irr else None
    sent = parsed.get("sentiment", {})
    polarity = sent.get("polarity", sent.get("Polarity", "neutral"))
    conf = float(sent.get("confidence", sent.get("Confidence", 0.5)) or 0.5)
    reason = sent.get("reason", sent.get("Reason", "")) or ""
    evidence = parsed.get("evidence", []) or []

    if polarity not in ("positive", "negative", "neutral"):
        polarity = "neutral"
    conf = max(0.0, min(1.0, conf))

    return {
        "irrelevant": irr,
        "summary": summary,
        "sentiment": {"polarity": polarity, "confidence": round(conf, 3), "reason": reason},
        "evidence": evidence[:3]
    }

# --- New: sector-level news fetch + analyze ---
def get_sector_news(sector: str,
                    model: str = "gpt-4o-mini",
                    max_results: int = 10,
                    use_cache: bool = True) -> Dict[str, Any]:
    """
    Returns a dict:
    {
      "<sector>": {
         "sector": "<sector>",
         "news": [... up to max_results items ...],
         "summary": "... aggregated summary ...",
         "sentiment": {polarity, confidence, reason},
         "last_fetched": "YYYY-MM-DDTHH:MM:SS"
      }
    }
    """
    cache = _load_news_cache()
    key = f"sector::{sector}"
    if use_cache and key in cache:
        return {sector: cache[key]}

    # craft query to surface sector-specific market/hype news
    query = f"{sector} India stock market OR stocks OR companies OR earnings OR CAPEX OR deal OR funding"
    news_items = fetch_live_news(query, max_results=max_results)

    # run analysis WITHOUT per-symbol fundamentals (sector-level)
    analysis = analyze_news_with_fundamentals(symbol_or_label=f"Sector:{sector}", news_items=news_items, fundamentals=None, model=model)

    out = {
        "sector": sector,
        "news": news_items,
        "summary": analysis.get("summary"),
        "sentiment": analysis.get("sentiment"),
        "evidence": analysis.get("evidence", []),
        "last_fetched": datetime.datetime.utcnow().isoformat() + "Z"
    }

    cache[key] = out
    _save_news_cache(cache)
    return {sector: out}

# --- Modify get_symbol_news signature to accept optional sector (backwards-compatible) ---
def get_symbol_news(symbol: str, model: str = "gpt-4o-mini", use_cache: bool = True, sector: Optional[str] = None) -> Dict[str, Any]:
    """
    Returns {symbol: {news: [...], summary:..., sentiment:...}}
    If sector is provided, the model may take sector into account (optional).
    """
    cache = _load_news_cache()
    key = f"symbol::{symbol}"
    if use_cache and key in cache:
        return {symbol: cache[key]}

    # Step 1: Fetch live news for the symbol (search the symbol and company name)
    # Query uses symbol + company name term fallback - keep short
    query = f"{symbol} stock India OR {symbol} share price"
    news_items = fetch_live_news(query, max_results=6)

    # Step 2: load fundamentals for that symbol
    fundamentals = load_fundamentals_cache().get(symbol, {}) or {}

    # Step 3: Analyze with GPT
    analysis = analyze_news_with_fundamentals(symbol_or_label=symbol, news_items=news_items, fundamentals=fundamentals, model=model)

    result = {
        symbol: {
            "news": news_items,
            "summary": analysis.get("summary"),
            "sentiment": analysis.get("sentiment"),
            "evidence": analysis.get("evidence", []),
            "last_fetched": datetime.datetime.utcnow().isoformat() + "Z"
        }
    }

    cache[key] = result[symbol]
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
