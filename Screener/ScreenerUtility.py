import aiohttp
import asyncio
import random
from bs4 import BeautifulSoup
import logging
import time

BASE_URL = "https://www.screener.in/company"

logger = logging.getLogger(__name__)
logger.setLevel(logging.INFO)

# Global semaphore to limit concurrent requests
RATE_LIMIT_SEMAPHORE = asyncio.Semaphore(1)  # Only 1 concurrent request
LAST_REQUEST_TIME = 0

async def rate_limit_delay():
    """Ensure minimum delay between requests"""
    global LAST_REQUEST_TIME
    current_time = time.time()
    time_since_last = current_time - LAST_REQUEST_TIME
    
    # Minimum 2 seconds between requests
    min_delay = 2.0
    if time_since_last < min_delay:
        sleep_time = min_delay - time_since_last
        await asyncio.sleep(sleep_time)
    
    # Additional random jitter
    await asyncio.sleep(random.uniform(1.0, 3.0))
    LAST_REQUEST_TIME = time.time()

async def fetch_symbol_data(session, symbol: str):
    """
    Fetch EPS and TTM for a single symbol from Screener.
    Now with proper rate limiting and retry logic.
    """
    url = f"{BASE_URL}/{symbol}/consolidated/"
    
    async with RATE_LIMIT_SEMAPHORE:
        await rate_limit_delay()
        
        max_retries = 5
        base_delay = 2.0
        
        for attempt in range(max_retries):
            try:
                timeout = aiohttp.ClientTimeout(total=30, connect=10)
                async with session.get(url, timeout=timeout) as resp:
                    if resp.status == 429:
                        # Check for Retry-After header
                        retry_after = resp.headers.get('Retry-After')
                        if retry_after:
                            wait_time = int(retry_after) + random.uniform(1, 3)
                            logger.warning(f"[429] {symbol}: Rate limited, waiting {wait_time:.1f}s (Retry-After: {retry_after})")
                        else:
                            # Exponential backoff with jitter
                            wait_time = (base_delay * (2 ** attempt)) + random.uniform(1, 5)
                            logger.warning(f"[429] {symbol}: Rate limited, waiting {wait_time:.1f}s (attempt {attempt + 1}/{max_retries})")
                        
                        await asyncio.sleep(wait_time)
                        continue
                    
                    if resp.status == 503 or resp.status == 502:
                        wait_time = base_delay * (2 ** attempt) + random.uniform(1, 3)
                        logger.warning(f"[{resp.status}] {symbol}: Server error, waiting {wait_time:.1f}s (attempt {attempt + 1}/{max_retries})")
                        await asyncio.sleep(wait_time)
                        continue
                    
                    if resp.status != 200:
                        logger.error(f"[ERROR] {symbol}: HTTP {resp.status}")
                        if attempt == max_retries - 1:
                            return symbol, None
                        await asyncio.sleep(base_delay * (attempt + 1))
                        continue

                    html = await resp.text()
                    soup = BeautifulSoup(html, "lxml")

                    eps, ttm = None, None

                    # EPS parsing with better error handling
                    try:
                        eps_tag = soup.find("td", string="EPS")
                        if eps_tag and eps_tag.find_next("td"):
                            text = eps_tag.find_next("td").text.strip().replace(",", "")
                            if text and text not in ["", "-", "NA", "N/A"]:
                                eps = float(text)
                    except Exception as e:
                        logger.debug(f"[DEBUG] {symbol}: EPS parse failed: {e}")

                    # TTM parsing with better error handling
                    try:
                        ttm_tag = soup.find("td", string="TTM")
                        if ttm_tag and ttm_tag.find_next("td"):
                            text = ttm_tag.find_next("td").text.strip().replace(",", "")
                            if text.endswith("%"):
                                text = text[:-1]  # strip %
                            if text and text not in ["", "-", "NA", "N/A"]:
                                ttm = float(text)
                    except Exception as e:
                        logger.debug(f"[DEBUG] {symbol}: TTM parse failed: {e}")

                    logger.info(f"[SUCCESS] {symbol}: EPS={eps}, TTM={ttm}")
                    return symbol, {"EPS": eps, "TTM": ttm}

            except asyncio.TimeoutError:
                wait_time = base_delay * (attempt + 1)
                logger.warning(f"[TIMEOUT] {symbol}: Timeout, retrying in {wait_time:.1f}s (attempt {attempt + 1}/{max_retries})")
                await asyncio.sleep(wait_time)
                continue
            except Exception as e:
                if attempt == max_retries - 1:
                    logger.error(f"[ERROR] {symbol} final attempt failed: {e}")
                    return symbol, None
                wait_time = base_delay * (attempt + 1)
                logger.warning(f"[ERROR] {symbol} attempt {attempt + 1} failed: {e}, retrying in {wait_time:.1f}s")
                await asyncio.sleep(wait_time)
                continue
        
        logger.error(f"[ERROR] {symbol}: All {max_retries} attempts failed")
        return symbol, None


async def fetch_batch_data(symbols):
    """
    Fetch EPS/TTM for all symbols asynchronously with very conservative settings.
    """
    results = {}
    
    # Very conservative connection settings
    connector = aiohttp.TCPConnector(
        limit=1,  # Only 1 total connection
        limit_per_host=1,  # Only 1 per host
        ttl_dns_cache=300,
        use_dns_cache=True,
        ssl=False
    )
    
    # Browser-like headers
    headers = {
        'User-Agent': 'Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36',
        'Accept': 'text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,image/apng,*/*;q=0.8,application/signed-exchange;v=b3;q=0.7',
        'Accept-Language': 'en-US,en;q=0.9',
        'Accept-Encoding': 'gzip, deflate, br',
        'Cache-Control': 'no-cache',
        'Pragma': 'no-cache',
        'Sec-Fetch-Dest': 'document',
        'Sec-Fetch-Mode': 'navigate',
        'Sec-Fetch-Site': 'none',
        'Sec-Fetch-User': '?1',
        'Upgrade-Insecure-Requests': '1'
    }
    
    timeout = aiohttp.ClientTimeout(total=60, connect=15)
    
    async with aiohttp.ClientSession(
        connector=connector, 
        headers=headers,
        timeout=timeout
    ) as session:
        
        logger.info(f"Starting batch processing for {len(symbols)} symbols...")
        
        # Process symbols one by one instead of concurrently
        for i, symbol in enumerate(symbols):
            logger.info(f"Processing {symbol} ({i+1}/{len(symbols)})")
            
            try:
                sym, data = await fetch_symbol_data(session, symbol)
                results[sym] = data
                
                # Extra delay between symbols
                if i < len(symbols) - 1:  # Don't delay after last symbol
                    await asyncio.sleep(random.uniform(2, 4))
                    
            except Exception as e:
                logger.error(f"[ERROR] Failed to process {symbol}: {e}")
                results[symbol] = None

    logger.info(f"Batch processing completed. Success rate: {sum(1 for v in results.values() if v is not None)}/{len(results)}")
    return results