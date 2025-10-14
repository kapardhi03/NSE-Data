# config.py
from pathlib import Path
from zoneinfo import ZoneInfo

# Timezone
IST = ZoneInfo("Asia/Kolkata")

# Cache paths
SEVERITY_CACHE_PATH = Path("cache/poc_severity_cache.json")

# Cache TTLs (in seconds)
CACHE_TTL_SYMBOL_SETS = 300
CACHE_TTL_MCAP = 300
CACHE_TTL_FETCH_ROWS = 120
CACHE_TTL_DIVIDENDS = 600
CACHE_TTL_AGMS = 600
CACHE_TTL_RISE_IN_OI = 300
CACHE_TTL_DERIVATIVES = 300

# API Configuration
API_HOST = None  # Will be set dynamically

# Page Configuration
PAGE_TITLE = "NSE — Large Caps & Candidates"
PAGE_LAYOUT = "wide"
PAGE_INITIAL_SIDEBAR_STATE = "expanded"
PAGE_ABOUT = "NSE Stock Analysis Tool - Internal Use Only"
