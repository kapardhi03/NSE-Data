# config.py
from pathlib import Path
from zoneinfo import ZoneInfo

# Timezone
IST = ZoneInfo("Asia/Kolkata")

# Cache paths
SEVERITY_CACHE_PATH = Path("cache/poc_severity_cache.json")

# Cache TTLs (in seconds)
# Increased to reduce NSE API calls and avoid IP blocking
CACHE_TTL_SYMBOL_SETS = 3600  # 1 hour (symbols don't change often)
CACHE_TTL_MCAP = 3600  # 1 hour
CACHE_TTL_FETCH_ROWS = 300  # 5 minutes (main data - keep reasonably fresh)
CACHE_TTL_DIVIDENDS = 1800  # 30 minutes
CACHE_TTL_AGMS = 1800  # 30 minutes
CACHE_TTL_RISE_IN_OI = 600  # 10 minutes
CACHE_TTL_DERIVATIVES = 600  # 10 minutes

# API Configuration
API_HOST = None  # Will be set dynamically

# Page Configuration
PAGE_TITLE = "NSE — Large Caps & Candidates"
PAGE_LAYOUT = "wide"
PAGE_INITIAL_SIDEBAR_STATE = "expanded"
PAGE_ABOUT = "NSE Stock Analysis Tool - Internal Use Only"
