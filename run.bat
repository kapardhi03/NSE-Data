@echo off
echo ✅ Loading environment variables from .env

for /f "tokens=1,2 delims==" %%a in ('findstr /v "^#" .env') do (
    set %%a=%%b
)

echo ✅ Environment variables loaded

:: Start backend (Uvicorn)
start cmd /k "uvicorn data_service_v2:app --reload --host 0.0.0.0 --port 8000"

:: Wait a few seconds
timeout /t 3 /nobreak >nul

:: Start frontend (Streamlit)
streamlit run app.py
