import aiohttp
import asyncio
import random
from bs4 import BeautifulSoup
import logging

BASE_URL = "https://www.screener.in/company"

logger = logging.getLogger(__name__)
logger.setLevel(logging.INFO)


async def fetch_symbol_data(session, symbol: str):
    """
    Fetch EPS and TTM for a single symbol from Screener.
    Adds jitter delay and safe parsing for % values.
    """
    url = f"{BASE_URL}/{symbol}/consolidated/"
    await asyncio.sleep(random.uniform(0.5, 1.5))  # jitter delay to avoid 429

    try:
        async with session.get(url, timeout=20) as resp:
            if resp.status == 429:
                logger.error(f"[ERROR] {symbol}: HTTP 429 Too Many Requests")
                return symbol, None
            if resp.status != 200:
                logger.error(f"[ERROR] {symbol}: HTTP {resp.status}")
                return symbol, None

            html = await resp.text()
            soup = BeautifulSoup(html, "lxml")

            eps, ttm = None, None

            # EPS
            eps_tag = soup.find("td", string="EPS")
            if eps_tag and eps_tag.find_next("td"):
                text = eps_tag.find_next("td").text.strip().replace(",", "")
                try:
                    eps = float(text) if text not in ["", "-", "NA"] else None
                except Exception:
                    logger.warning(f"[WARN] {symbol}: EPS parse failed: {text}")

            # TTM
            ttm_tag = soup.find("td", string="TTM")
            if ttm_tag and ttm_tag.find_next("td"):
                text = ttm_tag.find_next("td").text.strip().replace(",", "")
                if text.endswith("%"):
                    text = text[:-1]  # strip %
                try:
                    ttm = float(text) if text not in ["", "-", "NA"] else None
                except Exception:
                    logger.warning(f"[WARN] {symbol}: TTM parse failed: {text}")

            return symbol, {"EPS": eps, "TTM": ttm}

    except Exception as e:
        logger.error(f"[ERROR] {symbol} request failed: {e}")
        return symbol, None


async def fetch_batch_data(symbols):
    """
    Fetch EPS/TTM for all symbols asynchronously with limited concurrency.
    """
    results = {}
    conn = aiohttp.TCPConnector(limit=5, ssl=False)  # lower concurrency

    async with aiohttp.ClientSession(connector=conn) as session:
        tasks = [fetch_symbol_data(session, s) for s in symbols]
        responses = await asyncio.gather(*tasks, return_exceptions=True)

        for i, r in enumerate(responses):
            sym = symbols[i]
            if isinstance(r, tuple):
                results[sym] = r[1]
            else:
                logger.error(f"[ERROR] {sym} failed: {r}")
                results[sym] = None

    return results
