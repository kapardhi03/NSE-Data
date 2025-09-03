FROM python:3.11-slim

# Install system dependencies
RUN apt-get update && apt-get install -y --no-install-recommends \
    openvpn iproute2 iptables curl build-essential \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY . .

# Entrypoint: start VPN, then run uvicorn
ENTRYPOINT openvpn --config /vpn/protonvpn.ovpn --auth-user-pass /vpn/auth.txt --daemon \
    && exec uvicorn Screener.screener_service:app --host 0.0.0.0 --port 8000 --workers 2 --timeout-keep-alive 30
