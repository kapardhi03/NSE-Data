"""
backend_news_service_v3.py

Replaces previous backend. Features:
- Full OpenAI analyzer integrated (uses OpenAI client if OPENAI_API_KEY set)
- RapidAPI calls with exponential backoff and per-source rate-limiter (min interval, locks)
- FastAPI endpoints: /api/news/sector and /api/news/symbol/{symbol}
- Country validation (optional), cache, NewsAPI fallback

Environment variables expected:
- RAPIDAPI_KEY or X_RAPIDAPI_KEY
- RAPIDAPI_HOST (optional)
- NEWS_API_KEY (optional)
- OPENAI_API_KEY (optional)
- RAPIDAPI_MIN_INTERVAL (optional, seconds, default 0.35)

Drop this file into your backend and run: uvicorn backend_news_service_v3:app --reload
"""

from typing import Dict, Any, List, Optional
import os
import json
import time
import math
import random
import logging
import requests
import datetime as dt
import threading


# OpenAI client (lazy singleton)
try:
    from openai import OpenAI
    OPENAI_PKG = True
except Exception:
    OPENAI_PKG = False

logger = logging.getLogger("news_service_v3")
logger.setLevel(logging.INFO)

from dotenv import load_dotenv
load_dotenv()
# --- Config ---
DEFAULT_RAPIDAPI_HOST = os.getenv("RAPIDAPI_HOST", "real-time-news-data.p.rapidapi.com")
RAPIDAPI_KEY = os.getenv("RAPIDAPI_KEY") or os.getenv("X_RAPIDAPI_KEY")
NEWSAPI_KEY = os.getenv("NEWS_API_KEY")
OPENAI_API_KEY = os.getenv("OPENAI_API_KEY")
RAPIDAPI_MIN_INTERVAL = float(os.getenv("RAPIDAPI_MIN_INTERVAL", "0.35"))

DEFAULT_RAPIDAPI_SOURCES = [
    "www.bloomberg.com",
    "moneycontrol.com",
    "www.investing.com",
    "www.livemint.com",
    "www.reuters.com",
]

CACHE_FILE = "cache/news_cache.json"
os.makedirs(os.path.dirname(CACHE_FILE), exist_ok=True)

# --- OpenAI lazy client helper (recreated if key changes) ---
_client_lock = threading.Lock()
_client_instance = None

def get_openai_client():
    global _client_instance
    key = os.getenv("OPENAI_API_KEY") or OPENAI_API_KEY
    if not key or not OPENAI_PKG:
        raise RuntimeError("OpenAI API key not configured or package missing")
    with _client_lock:
        if _client_instance is None:
            _client_instance = OpenAI(api_key=key)
            return _client_instance
        try:
            existing_key = getattr(_client_instance, "api_key", None)
        except Exception:
            existing_key = None
        if existing_key != key:
            logger.info("OPENAI_API_KEY changed — recreating client")
            _client_instance = OpenAI(api_key=key)
        return _client_instance

# --- utilities ---
from urllib.parse import urlparse

def _validate_country_code(country: Optional[str]) -> Optional[str]:
    if not country:
        return None
    c = str(country).strip()
    if len(c) in (2,3) and c.isalpha():
        return c.upper()
    logger.debug("Invalid country code: %r", country)
    return None


def _parse_to_ist(published_iso: Optional[str]):
    try:
        try:
            from zoneinfo import ZoneInfo
            IST = ZoneInfo("Asia/Kolkata")
        except Exception:
            IST = dt.timezone(dt.timedelta(hours=5, minutes=30))

        if not published_iso:
            now = dt.datetime.now(IST)
            return now.strftime("%Y-%m-%d"), now.strftime("%H:%M IST")
        text = str(published_iso).strip()
        if text.endswith("Z"):
            text = text[:-1] + "+00:00"
        d = dt.datetime.fromisoformat(text)
        if d.tzinfo is None:
            d = d.replace(tzinfo=dt.timezone.utc)
        d_ist = d.astimezone(IST)
        return d_ist.strftime("%Y-%m-%d"), d_ist.strftime("%H:%M IST")
    except Exception:
        now = dt.datetime.now()
        return now.strftime("%Y-%m-%d"), now.strftime("%H:%M IST")

# --- per-source rate limiter ---
_source_locks: Dict[str, threading.Lock] = {}
_source_last_called: Dict[str, float] = {}
_source_global_lock = threading.Lock()

def _ensure_source_lock(domain: str):
    with _source_global_lock:
        if domain not in _source_locks:
            _source_locks[domain] = threading.Lock()
            _source_last_called[domain] = 0.0
    return _source_locks[domain]

# --- HTTP with backoff ---

def _http_get_with_backoff(url: str, headers: Dict[str, str], params: Dict[str, Any],
                           max_retries: int = 4, backoff_base: float = 0.6):
    attempt = 0
    while True:
        attempt += 1
        try:
            resp = requests.get(url, headers=headers, params=params, timeout=15)
        except Exception as e:
            logger.exception("HTTP GET failed (attempt %d) %s", attempt, e)
            if attempt > max_retries:
                raise
            sleep_for = backoff_base * (2 ** (attempt - 1)) * (0.8 + 0.4 * random.random())
            time.sleep(sleep_for)
            continue

        # success
        if resp.status_code == 200:
            return resp
        # retryable
        if resp.status_code == 429 or 500 <= resp.status_code < 600:
            logger.warning("Retryable status %s from %s (attempt %d)", resp.status_code, url, attempt)
            if attempt > max_retries:
                return resp
            ra = resp.headers.get("Retry-After")
            if ra:
                try:
                    sleep_for = float(ra)
                except Exception:
                    sleep_for = backoff_base * (2 ** (attempt - 1))
            else:
                sleep_for = backoff_base * (2 ** (attempt - 1)) * (0.9 + 0.3 * random.random())
            time.sleep(sleep_for)
            continue
        # non-retryable
        return resp

# --- RapidAPI fetch for a single source with per-source rate limiting ---

def fetch_via_rapidapi_for_source(query: str, source_domain: str, max_results: int = 10,
                                  time_published: str = "anytime", lang: str = "en",
                                  country: Optional[str] = None) -> List[Dict[str, Any]]:
    if not RAPIDAPI_KEY:
        logger.debug("RAPIDAPI_KEY not set")
        return []
    sd = str(source_domain or "").strip()
    if not sd:
        return []
    parsed = urlparse(sd)
    domain = parsed.netloc if parsed.netloc else sd
    domain = domain.split('/')[0].lower()

    # rate-limit: ensure at least RAPIDAPI_MIN_INTERVAL seconds between calls for this domain
    lock = _ensure_source_lock(domain)
    with lock:
        last = _source_last_called.get(domain, 0.0)
        now = time.time()
        elapsed = now - last
        if elapsed < RAPIDAPI_MIN_INTERVAL:
            to_sleep = RAPIDAPI_MIN_INTERVAL - elapsed
            logger.debug("Throttling sleep %0.3fs for domain %s", to_sleep, domain)
            time.sleep(to_sleep)
        # update last-called now (we will set again after the call)

        rapid_host = DEFAULT_RAPIDAPI_HOST
        url = f"https://{rapid_host}/search"
        params = {
            "query": query,
            "limit": max_results,
            "time_published": time_published or "anytime",
            "lang": lang or "en",
            "source": domain
        }
        validated_country = _validate_country_code(country)
        if validated_country:
            params["country"] = validated_country
        headers = {"x-rapidapi-key": RAPIDAPI_KEY, "x-rapidapi-host": rapid_host}

        resp = _http_get_with_backoff(url, headers=headers, params=params, max_retries=4, backoff_base=0.6)
        _source_last_called[domain] = time.time()

    if resp is None or resp.status_code != 200:
        logger.warning("RapidAPI no results for %s (status %s)", domain, getattr(resp, 'status_code', None))
        return []

    try:
        payload = resp.json() or {}
    except Exception:
        logger.exception("RapidAPI JSON parse failed for %s", domain)
        return []

    items = payload.get('data') or payload.get('articles') or payload.get('items') or []
    results = []
    seen = set()
    base_url = f"https://{domain}" if domain else None

    for art in items:
        title = (art.get('title') or art.get('headline') or '').strip()
        link = (art.get('link') or art.get('url') or art.get('article_url') or '').strip()
        if not title and not link:
            continue
        if base_url and link and link.rstrip('/') == base_url.rstrip('/'):
            continue
        dedupe = (title, link)
        if dedupe in seen:
            continue
        seen.add(dedupe)
        summary = art.get('snippet') or art.get('description') or art.get('content') or ''
        image = art.get('photo_url') or art.get('thumbnail_url') or art.get('image') or None
        source_name = art.get('source_name') or art.get('source') or domain
        published = art.get('published_datetime_utc') or art.get('publishedAt') or art.get('pubDate') or ''
        date_str, time_str = _parse_to_ist(published)
        try:
            year = int(date_str.split('-')[0])
            if year < 2010:
                continue
        except Exception:
            pass
        results.append({
            'title': title,
            'link': link,
            'summary': summary,
            'date': date_str,
            'time': time_str,
            'source': source_name,
            'image': image
        })
        if len(results) >= max_results:
            break
    return results

# --- NewsAPI fallback ---

def fetch_via_newsapi(query: str, max_results: int = 10, lang: str = 'en') -> List[Dict[str, Any]]:
    if not NEWSAPI_KEY:
        logger.debug('NEWS_API_KEY not set')
        return []
    url = 'https://newsapi.org/v2/everything'
    params = {'q': query, 'sortBy': 'publishedAt', 'language': lang or 'en', 'pageSize': max_results, 'page': 1, 'apiKey': NEWSAPI_KEY}
    try:
        resp = requests.get(url, params=params, timeout=15)
    except Exception:
        logger.exception('NewsAPI request failed')
        return []
    if resp.status_code != 200:
        logger.warning('NewsAPI returned %s', resp.status_code)
        return []
    try:
        payload = resp.json() or {}
    except Exception:
        logger.exception('NewsAPI JSON parse failed')
        return []
    articles = payload.get('articles', []) or []
    results = []
    seen = set()
    for art in articles:
        title = (art.get('title') or '').strip()
        link = (art.get('url') or '').strip()
        if not title and not link:
            continue
        dedupe = (title, link)
        if dedupe in seen:
            continue
        seen.add(dedupe)
        date_str, time_str = _parse_to_ist(art.get('publishedAt'))
        image = art.get('urlToImage') or None
        source = (art.get('source') or {}).get('name', '')
        summary = art.get('description') or art.get('content') or ''
        results.append({'title': title, 'link': link, 'summary': summary, 'date': date_str, 'time': time_str, 'source': source, 'image': image})
        if len(results) >= max_results:
            break
    return results

# --- Try prioritized RapidAPI then NewsAPI fallback ---

def fetch_live_news(query: str, max_results: int = 10, sources: Optional[List[str]] = None, time_published: str = 'anytime', lang: str = 'en', country: Optional[str] = None) -> List[Dict[str, Any]]:
    if not sources:
        sources = DEFAULT_RAPIDAPI_SOURCES
    validated_country = _validate_country_code(country)
    gathered = []
    seen = set()
    for src in sources:
        if len(gathered) >= max_results:
            break
        try:
            batch = fetch_via_rapidapi_for_source(query=query, source_domain=src, max_results=max_results - len(gathered), time_published=time_published, lang=lang, country=validated_country)
        except Exception:
            logger.exception('RapidAPI fetch failed for %s', src)
            batch = []
        for it in batch:
            dedupe = (it.get('title',''), it.get('link',''))
            if dedupe in seen:
                continue
            seen.add(dedupe)
            gathered.append(it)
            if len(gathered) >= max_results:
                break
        time.sleep(0.12)
    if gathered:
        return gathered
    return fetch_via_newsapi(query=query, max_results=max_results, lang=lang)

# --- OpenAI analyzer integration (replaces simple stub) ---

def analyze_news_with_fundamentals(symbol_or_label: str, news_items: List[Dict[str, Any]], fundamentals: Optional[Dict[str, Any]] = None, model: str = 'gpt-4o-mini') -> Dict[str, Any]:
    """
    Calls OpenAI to produce JSON with keys: irrelevant, summary, sentiment, evidence
    Falls back to a local summary if OpenAI not available or fails.
    """
    if not news_items:
        return {'irrelevant': True, 'summary': None, 'sentiment': {'polarity':'neutral','confidence':0.0,'reason':'no news'}, 'evidence': []}
    # compact fundamentals
    fund_items = []
    if fundamentals:
        for i, (k, v) in enumerate(fundamentals.items()):
            if i >= 8:
                break
            val = str(v)
            if len(val) > 120:
                val = val[:117] + '...'
            fund_items.append(f"{k}: {val}")
    fundamentals_str = '; '.join(fund_items) if fund_items else 'No fundamentals provided'

    summaries = []
    for n in news_items[:12]:
        s = n.get('summary') or n.get('title') or ''
        summaries.append(f"- {s}" if s else '- (no summary)')

    prompt = f"""
Fundamentals: {fundamentals_str}

News items (up to 12):
{chr(10).join(summaries)}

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
Respond with the JSON only.
"""

    if OPENAI_PKG and (OPENAI_API_KEY or os.getenv('OPENAI_API_KEY')):
        try:
            client = get_openai_client()
            response = client.chat.completions.create(
                model=model,
                messages=[{'role':'system','content':'You are a financial reasoning model. Be concise and output only JSON.'},{'role':'user','content':prompt}],
                temperature=0.15,
                max_tokens=600,
            )
            raw = response.choices[0].message.content.strip()
        except Exception:
            logger.exception('OpenAI analyze failed')
            raw = None
        if raw:
            # extract JSON
            def _extract_json(text: str):
                start = text.find('{')
                if start == -1:
                    return None
                depth = 0
                for i in range(start, len(text)):
                    if text[i] == '{':
                        depth += 1
                    elif text[i] == '}':
                        depth -= 1
                        if depth == 0:
                            return text[start:i+1]
                return None
            js = _extract_json(raw) or raw
            try:
                parsed = json.loads(js)
            except Exception:
                try:
                    parsed = json.loads(js.replace("'", '"'))
                except Exception:
                    parsed = None
            if parsed and isinstance(parsed, dict):
                irr = bool(parsed.get('irrelevant', False))
                summary = parsed.get('summary') if not irr else None
                sent = parsed.get('sentiment', {})
                polarity = sent.get('polarity', sent.get('Polarity', 'neutral'))
                try:
                    conf = float(sent.get('confidence', sent.get('Confidence', 0.5)) or 0.5)
                except Exception:
                    conf = 0.5
                reason = sent.get('reason', sent.get('Reason', '')) or ''
                evidence = parsed.get('evidence', []) or []
                if polarity not in ('positive','negative','neutral'):
                    polarity = 'neutral'
                conf = max(0.0, min(1.0, conf))
                return {'irrelevant': irr, 'summary': summary, 'sentiment': {'polarity': polarity, 'confidence': round(conf,3), 'reason': reason}, 'evidence': evidence[:3]}
    # fallback local analysis
    titles = [n.get('title','') for n in news_items[:6]]
    summary = ' | '.join([t for t in titles if t])[:400]
    return {'irrelevant': False, 'summary': summary, 'sentiment': {'polarity':'neutral','confidence':0.5,'reason':'local fallback'}, 'evidence': titles[:3]}

# --- High-level getters ---

def _load_cache():
    try:
        if os.path.exists(CACHE_FILE):
            with open(CACHE_FILE, 'r') as f:
                return json.load(f)
    except Exception:
        logger.exception('Failed to read cache')
    return {}

def _save_cache(cache: Dict[str, Any]):
    try:
        with open(CACHE_FILE, 'w') as f:
            json.dump(cache, f, indent=2)
    except Exception:
        logger.exception('Failed to write cache')


def get_sector_news(sector: str, model: str = 'gpt-4o-mini', max_results: int = 10, use_cache: bool = True,
                    country: Optional[str] = None, time_published: str = 'anytime', lang: str = 'en', sources: Optional[List[str]] = None) -> Dict[str, Any]:
    cache = _load_cache()
    sources_key = ','.join(sources) if sources else ','.join(DEFAULT_RAPIDAPI_SOURCES)
    key = f"sector::{sector}::{country}::{time_published}::{lang}::{sources_key}::{max_results}"
    if use_cache and key in cache:
        return {sector: cache[key]}
    query = f"{sector} India stock market OR stocks OR companies OR earnings OR CAPEX OR deal OR funding"
    news_items = fetch_live_news(query=query, max_results=max_results, sources=sources, time_published=time_published, lang=lang, country=country)
    analysis = analyze_news_with_fundamentals(symbol_or_label=f"Sector:{sector}", news_items=news_items, fundamentals=None, model=model)
    out = {'sector': sector, 'news': news_items, 'summary': analysis.get('summary'), 'sentiment': analysis.get('sentiment'), 'evidence': analysis.get('evidence', []), 'last_fetched': dt.datetime.utcnow().isoformat() + 'Z'}
    cache[key] = out
    _save_cache(cache)
    return {sector: out}


def get_symbol_news(symbol: str, model: str = 'gpt-4o-mini', use_cache: bool = True, max_results: int = 10,
                    sector: Optional[str] = None, country: Optional[str] = None, time_published: str = 'anytime', lang: str = 'en', sources: Optional[List[str]] = None) -> Dict[str, Any]:
    cache = _load_cache()
    sources_key = ','.join(sources) if sources else ','.join(DEFAULT_RAPIDAPI_SOURCES)
    key = f"symbol::{symbol}::{country}::{time_published}::{lang}::{sources_key}::{max_results}"
    if use_cache and key in cache:
        return {symbol: cache[key]}
    fundamentals = {}
    company_name_candidates = []
    for k in ("Name","Company","companyName","company","name"):
        if k in fundamentals and fundamentals[k]:
            company_name_candidates.append(str(fundamentals[k]))
    queries = []
    queries.append(f'"{symbol}" stock India OR share price OR NSE OR BSE')
    if company_name_candidates:
        cname = company_name_candidates[0]
        queries.append(f'"{cname}" India stock OR earnings OR results OR acquisition OR contract')
        queries.append(f"{cname} stock India OR {symbol} stock")
    if sector:
        queries.append(f"{sector} India stocks OR sector news")
    queries.append(f"{symbol} India OR {symbol} stock market")

    news_items: List[Dict[str, Any]] = []
    for q in queries:
        batch = fetch_live_news(query=q, max_results=max_results - len(news_items), sources=sources, time_published=time_published, lang=lang, country=country)
        for it in batch:
            dedupe = (it.get('title',''), it.get('link',''))
            if not any(((e.get('title',''), e.get('link','')) == dedupe) for e in news_items):
                news_items.append(it)
            if len(news_items) >= max_results:
                break
        if len(news_items) >= max_results:
            break
    analysis = analyze_news_with_fundamentals(symbol_or_label=symbol, news_items=news_items, fundamentals=fundamentals, model=model)
    for it in news_items:
        if not it.get('image'):
            for alt in ('urlToImage','image','image_url','thumbnail','cover','photo_url'):
                if it.get(alt):
                    it['image'] = it.get(alt)
                    break
    out = {'news': news_items, 'summary': analysis.get('summary'), 'sentiment': analysis.get('sentiment'), 'evidence': analysis.get('evidence', []), 'last_fetched': dt.datetime.utcnow().isoformat() + 'Z'}
    cache[key] = out
    _save_cache(cache)
    return {symbol: out}

# res = get_symbol_news("RELIANCE")
# from pprint import pprint
# print(f"My result when directly called outside the endpoint:")
# pprint(res)