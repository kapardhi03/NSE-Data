import requests

BASE_URL = "http://127.0.0.1:8000"

def test_batch(symbols):
    url = f"{BASE_URL}/screener/batch"
    try:
        resp = requests.post(url, json={"symbols": symbols}, timeout=30)
        print(f"Testing with symbols: {symbols}")
        print("Status Code:", resp.status_code)
        print(resp.text)
    except Exception as e:
        print("❌ Request failed:", e)

if __name__ == "__main__":
    test_batch(["RELIANCE", "INFY", "TCS"])
    test_batch([])
    test_batch({"wrong": ["RELIANCE"]})
