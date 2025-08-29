# health_check.py
"""
Health check script for NSE Stock Analysis Tool
Run this to verify your deployment is working correctly
"""

import requests
import json
import time
from datetime import datetime

def check_nse_api():
    """Test NSE API connectivity"""
    try:
        from NseUtility import NseUtils
        nse = NseUtils()
        
        # Test basic functionality
        test_symbol = "INFY"
        price_info = nse.price_info(test_symbol)
        
        if price_info and 'LastTradedPrice' in price_info:
            print("✅ NSE API: Working")
            print(f"   Sample data for {test_symbol}: ₹{price_info['LastTradedPrice']}")
            return True
        else:
            print("❌ NSE API: Failed to get price data")
            return False
            
    except Exception as e:
        print(f"❌ NSE API: Error - {str(e)}")
        return False

def check_data_files():
    """Check if required data files exist"""
    import os
    
    required_files = [
        'market_caps_large.json',
        'market_caps_candidates.json',
        'NseUtility.py',
        'data_service_v2.py'
    ]
    
    missing_files = []
    for file in required_files:
        if not os.path.exists(file):
            missing_files.append(file)
    
    if not missing_files:
        print("✅ Required Files: All present")
        return True
    else:
        print(f"❌ Missing Files: {', '.join(missing_files)}")
        return False

def check_dependencies():
    """Check if all required packages are installed"""
    required_packages = [
        'streamlit',
        'pandas', 
        'requests',
        'openpyxl'
    ]
    
    missing_packages = []
    for package in required_packages:
        try:
            __import__(package)
        except ImportError:
            missing_packages.append(package)
    
    if not missing_packages:
        print("✅ Dependencies: All installed")
        return True
    else:
        print(f"❌ Missing Packages: {', '.join(missing_packages)}")
        print("   Run: pip install -r requirements.txt")
        return False

def check_streamlit_app(app_url=None):
    """Check if Streamlit app is accessible"""
    if not app_url:
        print("ℹ️  Streamlit App: URL not provided, skipping remote check")
        return True
    
    try:
        response = requests.get(app_url, timeout=10)
        if response.status_code == 200:
            print(f"✅ Streamlit App: Accessible at {app_url}")
            return True
        else:
            print(f"❌ Streamlit App: HTTP {response.status_code}")
            return False
    except requests.RequestException as e:
        print(f"❌ Streamlit App: Connection error - {str(e)}")
        return False

def test_data_service():
    """Test the data service functionality"""
    try:
        from data_service_v2 import load_symbol_sets, load_mcap_cache
        
        # Test symbol loading
        large_syms, cand_syms = load_symbol_sets()
        
        if large_syms and cand_syms:
            print(f"✅ Data Service: Loaded {len(large_syms)} large caps, {len(cand_syms)} candidates")
            
            # Test cache loading
            mcap_cache = load_mcap_cache("market_caps_large.json")
            if mcap_cache:
                print(f"✅ Market Cap Cache: {len(mcap_cache)} entries")
            else:
                print("⚠️  Market Cap Cache: Not found (will fetch live data)")
            
            return True
        else:
            print("❌ Data Service: No symbols loaded")
            return False
            
    except Exception as e:
        print(f"❌ Data Service: Error - {str(e)}")
        return False

def main():
    """Run all health checks"""
    print("🔍 NSE Stock Analysis Tool - Health Check")
    print("=" * 50)
    print(f"⏰ Timestamp: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}")
    print()
    
    checks = [
        ("Dependencies", check_dependencies),
        ("Data Files", check_data_files),
        ("Data Service", test_data_service),
        ("NSE API", check_nse_api),
    ]
    
    results = []
    for name, check_func in checks:
        print(f"🔍 Checking {name}...")
        result = check_func()
        results.append(result)
        print()
    
    # Ask for Streamlit URL if deploying
    print("🌐 Optional: Check deployed Streamlit app")
    app_url = input("Enter your Streamlit app URL (or press Enter to skip): ").strip()
    if app_url:
        print(f"🔍 Checking Streamlit App at {app_url}...")
        streamlit_result = check_streamlit_app(app_url)
        results.append(streamlit_result)
        print()
    
    # Summary
    print("📋 Health Check Summary")
    print("=" * 30)
    
    total_checks = len(results)
    passed_checks = sum(results)
    
    if passed_checks == total_checks:
        print("🎉 ALL CHECKS PASSED! Your app is ready for deployment.")
        print("🚀 You can now deploy to Streamlit Community Cloud.")
    else:
        print(f"⚠️  {passed_checks}/{total_checks} checks passed.")
        print("🔧 Please fix the issues above before deploying.")
    
    return passed_checks == total_checks

if __name__ == "__main__":
    success = main()
    exit(0 if success else 1)