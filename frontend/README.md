# Frontend Module Documentation

## Overview

This directory contains the modularized frontend code for the NSE Stock Analysis Tool. The original monolithic `app.py` (1925 lines) has been refactored into a clean, maintainable structure.

## Directory Structure

```
frontend/
├── __init__.py
├── config.py                 # Configuration constants
├── components/              # UI Tab Components
│   ├── __init__.py
│   ├── stocks_tab.py        # Stocks tab (350 lines)
│   ├── dividends_tab.py     # Dividends tab (65 lines)
│   ├── agms_tab.py          # AGMs tab (70 lines)
│   ├── buildup_tab.py       # OI Buildup tab (90 lines)
│   └── most_active_tab.py   # MAE/MAD tab (383 lines)
├── modes/                   # Mode Renderers
│   ├── __init__.py
│   ├── data_mode.py         # DATA mode (882 lines)
│   ├── analytics_mode.py    # ANALYTICS mode (285 lines)
│   └── charts_mode.py       # CHARTS mode (297 lines)
├── styles/                  # CSS Styling
│   ├── __init__.py
│   └── custom_styles.py     # All CSS styles (195 lines)
└── utils/                   # Utility Functions
    ├── __init__.py
    ├── cache_loaders.py     # Data caching functions (170 lines)
    ├── display_helpers.py   # Display utilities (155 lines)
    └── export_utils.py      # CSV/Excel export (109 lines)
```

## Module Breakdown

### 1. config.py (27 lines)
Configuration constants including:
- Timezone settings (IST)
- Cache paths
- Cache TTL values
- Page configuration

### 2. components/ (958 lines total)
Individual tab components for the DATA mode:

#### stocks_tab.py (350 lines)
- Dataset selector (Large Caps / Candidates)
- Auto-refresh functionality
- Sector and PE Slab filtering
- POC Alert Severity badges
- Multi-column sorting
- CSV/Excel download

#### dividends_tab.py (65 lines)
- Dividend calendar
- Date range filtering
- CSV export

#### agms_tab.py (70 lines)
- AGM calendar for dividend companies
- Date sorting
- CSV export

#### buildup_tab.py (90 lines)
- Long/Short buildup analysis
- Rise in OI data
- Two-column layout

#### most_active_tab.py (383 lines)
- Most Active Equities (MAE)
- Most Active Derivatives (MAD)
- Derivatives not in equities
- POC severity filtering
- Four-column display

### 3. modes/ (1464 lines total)
Main mode renderers:

#### data_mode.py (882 lines)
Orchestrates all 6 tabs in DATA mode:
- Stocks, Dividends, AGMs, Buildup, MAE/MAD, News
- Tab delegation to components
- Session state management

#### analytics_mode.py (285 lines)
Compact analytics view with:
- Sentiment analysis
- News display
- Quarterly analysis
- Fundamentals display
- Toggle checkboxes for each section

#### charts_mode.py (297 lines)
Candlestick chart viewer:
- Date range selection
- Plotly candlestick charts
- Volume overlay
- KPI metrics
- Price table with downloads
- Quarterly analysis

### 4. styles/ (195 lines)
Centralized CSS styling:

#### custom_styles.py (195 lines)
Functions returning CSS styles:
- `get_sidebar_styles()` - Sidebar width
- `get_base_styles()` - Progress bars and metrics
- `get_poc_badge_styles()` - POC severity badges
- `get_blink_green_styles()` - Blinking animations
- `get_analytics_styles()` - Analytics mode styles
- `get_charts_styles()` - Charts mode styles
- `apply_all_styles()` - Apply base styles

### 5. utils/ (434 lines total)
Reusable utility functions:

#### cache_loaders.py (170 lines)
Data caching with Streamlit decorators:
- `load_severity_snapshot()` - POC cache
- `cached_load_symbol_sets()` - Symbol lists
- `cached_load_mcap_cache()` - Market cap data
- `cached_fetch_rows()` - Stock data
- `cached_fetch_dividends()` - Dividend data
- `cached_fetch_agms()` - AGM data
- `get_nse_client()` - NSE client instance
- `cached_fetch_rise_in_oi()` - OI data
- `cached_fetch_derivatives_not_in_equities()` - Derivative filtering

#### display_helpers.py (155 lines)
Display and visualization utilities:
- `_safe_html()` - HTML sanitization
- `lerp()` - Linear interpolation
- `_interp_color()` - Color interpolation for sentiment
- `_alpha_rgba()` - RGBA color conversion
- `_sparkline()` - Sparkline charts
- `small_sparkline()` - Compact sparklines

#### export_utils.py (109 lines)
Export functionality:
- `create_csv_download_button()` - CSV export
- `create_excel_download_button()` - Excel export
- `create_download_section()` - Complete download UI

## New app.py (97 lines)

The refactored main application file:
- **Configuration**: Page setup and styling
- **Session State**: Initialization
- **Mode Selection**: Sidebar radio buttons
- **Delegation**: Routes to mode renderers

```python
# Before: 1925 lines
# After: 97 lines (95% reduction)
```

## Benefits of Modularization

### 1. Maintainability
- Easy to locate and modify specific features
- Clear separation of concerns
- Single Responsibility Principle

### 2. Readability
- Smaller, focused files
- Self-documenting structure
- Clear function names

### 3. Reusability
- Components can be reused across modes
- Utilities are centralized
- Styles are consistent

### 4. Testability
- Individual modules can be tested
- Mock dependencies easily
- Isolated unit tests

### 5. Performance
- **No performance impact**
- Same execution path
- Cached functions preserved
- Imports are cached by Python

## Usage Example

```python
# Main app.py
from frontend.modes.data_mode import render_data_mode
from frontend.utils.cache_loaders import cached_load_symbol_sets

# Render a mode
if mode == "Data":
    render_data_mode(
        cached_load_symbol_sets=cached_load_symbol_sets,
        # ... other cached functions
    )
```

## Migration Notes

### Original File Backup
- `app_original.py` - Complete backup of original 1925-line file
- Revert anytime: `cp app_original.py app.py`

### Testing Verification
✓ All modules import successfully
✓ Syntax checks passed
✓ No logic changes
✓ All caching preserved
✓ Session state intact

## Total Code Statistics

| Metric | Before | After |
|--------|--------|-------|
| Main app.py | 1925 lines | 97 lines |
| Total modules | 1 file | 18 files |
| Largest file | 1925 lines | 882 lines |
| Code organization | Monolithic | Modular |

## Support

For issues or questions:
1. Check this README
2. Review module docstrings
3. Compare with `app_original.py`
