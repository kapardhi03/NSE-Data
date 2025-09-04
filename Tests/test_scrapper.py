#!/usr/bin/env python3
"""
Simple test script to verify the screener service works
"""
import requests
import json
import time

# Test symbols
TEST_SYMBOLS = ["RELIANCE", "TCS", "HDFCBANK", "INFY", "ICICIBANK"]

def test_health():
    """Test health endpoint"""
    try:
        resp = requests.get("http://localhost:8000/health", timeout=10)
        print(f"✅ Health check: {resp.json()}")
        return True
    except Exception as e:
        print(f"❌ Health check failed: {e}")
        return False

def test_ip():
    """Test IP endpoint (verify VPN)"""
    try:
        resp = requests.get("http://localhost:8000/ip", timeout=10)
        data = resp.json()
        print(f"🌍 Current IP: {data.get('ip', 'unknown')}")
        return True
    except Exception as e:
        print(f"❌ IP check failed: {e}")
        return False

def test_scraper():
    """Test scraper with small batch"""
    try:
        payload = {"symbols": TEST_SYMBOLS}
        print(f"🔍 Testing scraper with {len(TEST_SYMBOLS)} symbols...")
        
        start_time = time.time()
        resp = requests.post(
            "http://localhost:8000/screener/batch",
            json=payload,
            timeout=60
        )
        duration = time.time() - start_time
        
        if resp.status_code == 200:
            data = resp.json()
            stats = data.get('stats', {})
            print(f"✅ Scraper test completed in {duration:.1f}s")
            print(f"📊 Stats: {stats}")
            
            # Show some results
            results = data.get('data', {})
            for symbol, result in list(results.items())[:3]:
                if result:
                    print(f"  {symbol}: EPS={result.get('EPS')}, TTM={result.get('TTM')}")
                else:
                    print(f"  {symbol}: No data")
            
            return stats.get('successful', 0) > 0
        else:
            print(f"❌ Scraper test failed: {resp.status_code}")
            print(f"Response: {resp.text}")
            return False
            
    except Exception as e:
        print(f"❌ Scraper test failed: {e}")
        return False

def main():
    """Run all tests"""
    print("🚀 Testing Screener Service...")
    print("=" * 50)
    
    # Wait for service to be ready
    print("⏳ Waiting for service to start...")
    for i in range(30):
        if test_health():
            break
        time.sleep(2)
        print(f"  Attempt {i+1}/30...")
    else:
        print("❌ Service failed to start")
        return
    
    # Run tests
    tests = [
        ("Health Check", test_health),
        ("IP Check", test_ip),
        ("Scraper Test", test_scraper)
    ]
    
    results = {}
    for name, test_func in tests:
        print(f"\n🧪 Running {name}...")
        try:
            results[name] = test_func()
        except Exception as e:
            print(f"❌ {name} crashed: {e}")
            results[name] = False
    
    # Summary
    print("\n" + "=" * 50)
    print("📋 Test Results:")
    for name, passed in results.items():
        status = "✅ PASS" if passed else "❌ FAIL"
        print(f"  {name}: {status}")
    
    all_passed = all(results.values())
    print(f"\n🎯 Overall: {'✅ ALL TESTS PASSED' if all_passed else '❌ SOME TESTS FAILED'}")

if __name__ == "__main__":
    main()