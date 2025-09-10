# scripts/information_mode/moneycontrol_category_full_scraper.py
"""
MoneyControl category scraper (non-recursive, paginated, yields one-by-one)

- Fetches only category listing pages (e.g. /news/business/, /news/business/stocks/, ...)
- Iterates pages until no new items or max_pages reached.
- Attempts to avoid nav/menu items and duplicates.
- Outputs Title, snippet, link. Optionally saves to CSV.

Requirements:
  pip install requests beautifulsoup4 lxml pandas
"""
from pathlib import Path
import time
import logging
from typing import List, Dict, Generator, Optional
import requests
from requests.adapters import HTTPAdapter, Retry
from bs4 import BeautifulSoup
import pandas as pd
import re

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("mc_cat_scraper_full")

BASE = "https://www.moneycontrol.com"

DEFAULT_HEADERS = {
    "User-Agent": ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                   "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/122.0 Safari/537.36"),
    "Accept-Language": "en-US,en;q=0.9",
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "DNT": "1",
    "Referer": "https://www.google.com/",
}

# Categories you listed
CATEGORIES = {
    "business": "https://www.moneycontrol.com/news/business/",
    "stocks": "https://www.moneycontrol.com/news/business/stocks/",
    "markets": "https://www.moneycontrol.com/news/business/markets",
    "economy": "https://www.moneycontrol.com/news/business/economy/",
    "companies": "https://www.moneycontrol.com/news/business/companies/",
    "trends": "https://www.moneycontrol.com/news/trends/",
    "ipo": "https://www.moneycontrol.com/news/business/ipo/",
}

# Titles that are navigation / menu we should exclude if they appear as anchor text
MENU_TITLES = set([
    "news", "business", "markets", "stocks", "trends", "ipo", "companies", "economy",
    "mutual funds", "personal finance", "technical analysis", "commodities",
    "gold rate", "silver rate", "opinion", "special", "startup", "real estate"
])

# helpers
def create_session(timeout: int = 10, retries: int = 3, backoff: float = 0.3) -> requests.Session:
    s = requests.Session()
    retry = Retry(
        total=retries,
        backoff_factor=backoff,
        status_forcelist=(429, 500, 502, 503, 504),
        allowed_methods=frozenset(["GET", "POST"])
    )
    s.mount("https://", HTTPAdapter(max_retries=retry))
    s.mount("http://", HTTPAdapter(max_retries=retry))
    s.headers.update(DEFAULT_HEADERS)
    s.timeout = timeout
    # prime cookies
    try:
        r = s.get(BASE + "/", timeout=timeout)
        r.raise_for_status()
        logger.info("Primed session, cookies set.")
    except Exception as e:
        logger.debug("Priming session failed (non-fatal): %s", e)
    return s

def _is_valid_article_anchor(a) -> bool:
    href = a.get("href", "")
    if not href: 
        return False
    # ignore anchors that point to section roots (exactly category root) or anchors with javascript
    if href.strip().lower().startswith("javascript:"):
        return False
    text = (a.get_text() or "").strip()
    if not text:
        return False
    # reject one-word uppercase navigation items or short menu words
    t = text.strip().lower()
    if t in MENU_TITLES:
        return False
    # require a minimum title length and presence of letters
    if len(t) < 6 or not re.search(r"[a-zA-Z]", t):
        # still allow if it contains multiple words > 1 & not menu
        if len(t.split()) <= 1:
            return False
    return True

def _normalize_link(href: str) -> Optional[str]:
    if not href:
        return None
    href = href.strip()
    if href.startswith("//"):
        return "https:" + href
    if href.startswith("/"):
        return BASE + href
    # sometimes links are absolute
    if href.startswith("http://") or href.startswith("https://"):
        return href
    # otherwise ignore
    return None

def parse_listing_page(html: str, category_url: str) -> List[Dict]:
    """Return list of candidate article dicts (title, link, snippet)."""
    soup = BeautifulSoup(html, "lxml")
    anchors = soup.find_all("a", href=True)
    items = []
    seen_links = set()
    for a in anchors:
        try:
            if not _is_valid_article_anchor(a):
                continue
            href_raw = a["href"]
            link = _normalize_link(href_raw)
            if not link:
                continue
            # ignore anchors that point exactly to the category root
            if link.rstrip("/") == category_url.rstrip("/"):
                continue
            if link in seen_links:
                continue
            # extract title heuristically: anchor text or parent heading
            title = a.get_text().strip()
            if not title:
                parent = a.find_parent(["h1","h2","h3"])
                if parent:
                    title = parent.get_text().strip()
            title = re.sub(r"\s+", " ", title)
            if not title or title.strip().lower() in MENU_TITLES:
                continue
            # snippet: next paragraph or sibling small tag
            snippet = ""
            sib_p = a.find_next_sibling("p")
            if sib_p and sib_p.get_text().strip():
                snippet = sib_p.get_text().strip()
            else:
                # try parent paragraph or div
                parent = a.parent
                if parent:
                    p = parent.find("p")
                    if p and p.get_text().strip():
                        snippet = p.get_text().strip()
            items.append({"title": title, "link": link, "snippet": snippet})
            seen_links.add(link)
        except Exception:
            continue
    return items

def fetch_category_pages(session: requests.Session, category_url: str, max_pages: int = 20,
                         rate_limit: float = 0.5) -> List[Dict]:
    """
    Iterate pages of a category listing (non-recursive).
    Pagination first tries '?pg=N' pattern. Stops early if a page yields no new items.
    Returns a deduplicated list of articles for that category.
    """
    results = []
    seen = set()
    for page in range(1, max_pages + 1):
        if page == 1:
            url = category_url
        else:
            # two common patterns; try pg= and page- style
            url = f"{category_url.rstrip('/')}/?pg={page}"
        logger.info("Fetching category page: %s", url)
        try:
            r = session.get(url, timeout=session.timeout)
            r.raise_for_status()
            html = r.text
        except Exception as e:
            logger.warning("Failed to fetch %s: %s", url, e)
            # try alternative page pattern once if pg= failed
            if page > 1:
                alt = f"{category_url.rstrip('/')}/page-{page}/"
                try:
                    r = session.get(alt, timeout=session.timeout)
                    r.raise_for_status()
                    html = r.text
                except Exception as e2:
                    logger.debug("Alt pagination failed for %s: %s", alt, e2)
                    break
            else:
                break

        items = parse_listing_page(html, category_url)
        new_items = []
        for it in items:
            if it["link"] in seen:
                continue
            seen.add(it["link"])
            new_items.append(it)
            results.append(it)
        logger.info("Page %d: found %d items, new %d", page, len(items), len(new_items))

        # polite rate limit
        time.sleep(rate_limit)

        # stop if this page added no new items
        if len(new_items) == 0:
            logger.info("Stopping pagination for %s because no new items on page %d", category_url, page)
            break
    return results

def fetch_all_categories(categories: Dict[str, str] = CATEGORIES, max_pages_per_cat: int = 20,
                         rate_limit: float = 0.5) -> List[Dict]:
    session = create_session()
    all_items = []
    for name, url in categories.items():
        logger.info("Starting scrape of category: %s -> %s", name, url)
        items = fetch_category_pages(session, url, max_pages=max_pages_per_cat, rate_limit=rate_limit)
        for it in items:
            it["category"] = name
        all_items.extend(items)
        logger.info("Collected %d items from %s", len(items), name)
    return all_items

def stream_all_articles(categories: Dict[str, str] = CATEGORIES, max_pages_per_cat: int = 20,
                        rate_limit: float = 0.5) -> Generator[Dict, None, None]:
    """Yield one article dict at a time so caller can process/save progressively."""
    session = create_session()
    for name, url in categories.items():
        logger.info("Streaming category: %s", name)
        seen = set()
        for page in range(1, max_pages_per_cat + 1):
            if page == 1:
                page_url = url
            else:
                page_url = f"{url.rstrip('/')}/?pg={page}"
            logger.info("Fetching %s", page_url)
            try:
                r = session.get(page_url, timeout=session.timeout)
                r.raise_for_status()
            except Exception as e:
                logger.warning("Failed to fetch %s: %s", page_url, e)
                break
            items = parse_listing_page(r.text, url)
            new_found = False
            for it in items:
                if it["link"] in seen:
                    continue
                seen.add(it["link"])
                it["category"] = name
                yield it
                new_found = True
            time.sleep(rate_limit)
            if not new_found:
                break

if __name__ == "__main__":
    out_dir = Path("out")
    out_dir.mkdir(parents=True, exist_ok=True)

    # Example 1: fetch everything (careful with max_pages_per_cat)
    all_items = fetch_all_categories(max_pages_per_cat := 10, rate_limit := 0.4)
    df = pd.DataFrame(all_items)
    csv_path = out_dir / "moneycontrol_all_categories.csv"
    df.to_csv(csv_path, index=False)
    logger.info("Saved combined CSV to %s (rows=%d)", csv_path, len(df))

    # Example 2: stream one-by-one and print Title, snippet, link
    print("\nStreaming headlines (one by one):\n")
    for i, item in enumerate(stream_all_articles(max_pages_per_cat := 5, rate_limit := 0.4), 1):
        print(f"{i}. {item['title']}")
        if item.get("snippet"):
            print("   snippet:", item["snippet"][:200])
        print("   link:", item["link"])
        # stop early for demo
        if i >= 200:
            print("... stopped after 200 items for demo")
            break
