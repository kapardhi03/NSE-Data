Write-Host "Loading environment variables from .env ..."

# Load .env variables into PowerShell environment
Get-Content ".env" | ForEach-Object {
    if ($_ -match '^\s*#' -or $_ -eq '') { return }  # Skip comments & empty lines
    $name, $value = $_ -split '=', 2
    $name = $name.Trim()
    $value = $value.Trim('"').Trim()
    [System.Environment]::SetEnvironmentVariable($name, $value)
}

Write-Host "Environment variables loaded successfully."

# Extract variables
$host = $env:HOST
$port = $env:PORT
if (-not $host) { $host = "0.0.0.0" }
if (-not $port) { $port = "8000" }

Write-Host "Starting FastAPI backend on $host port $port ..."

# Start FastAPI backend (in background)
Start-Job {
    uvicorn data_service_v2:app --reload --host $using:host --port $using:port
}

# Wait a few seconds to ensure backend starts
Start-Sleep -Seconds 3

Write-Host "Starting Streamlit frontend ..."
streamlit run app.py

Write-Host "Both backend and frontend started successfully."
