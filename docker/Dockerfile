FROM python:3.11-slim

# Install system dependencies for VPN and networking
RUN apt-get update && apt-get install -y --no-install-recommends \
    openvpn \
    iproute2 \
    iptables \
    curl \
    procps \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

# Copy requirements first for better caching
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# Copy application code
COPY . .

# Copy and make entrypoint executable
COPY docker/entrypoint.sh /entrypoint.sh
RUN chmod +x /entrypoint.sh

# Create VPN directory
RUN mkdir -p /vpn

# Health check
HEALTHCHECK --interval=60s --timeout=30s --start-period=120s --retries=3 \
  CMD curl -f http://localhost:8000/health

# Use custom entrypoint
ENTRYPOINT ["/entrypoint.sh"]

# Default command
CMD ["uvicorn", "Screener.screener_service:app", "--host", "0.0.0.0", "--port", "8000", "--workers", "1"]
