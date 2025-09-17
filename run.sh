#!/bin/bash

# How to RUN:
# chmod +x run.sh    
# ./run.sh

# Load env vars from .env
export $(grep -v '^#' .env | xargs)

echo "✅ Environment variables loaded from .env"

# Start backend (Uvicorn) in background
uvicorn data_service_v2:app --reload --host 0.0.0.0 --port 8000 &

# Small delay so backend is ready
sleep 3

# Start frontend (Streamlit)
streamlit run app.py
