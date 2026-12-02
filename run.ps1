# Start the Real-Time Document Assistant on Windows and open the dashboard (http://127.0.0.1:8765).
# Run:  powershell -ExecutionPolicy Bypass -File run.ps1   (or double-click run.bat)
$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot
$python = Join-Path $PSScriptRoot ".venv\Scripts\python.exe"
if (-not (Test-Path $python)) {
    Write-Error "Not installed yet: see README.md (Installation unter Windows)."
    exit 1
}
if (-not (Test-Path "frontend\.output\public\index.html")) {
    Write-Host "Building the dashboard (once)..."
    Push-Location frontend
    npm install --no-fund --no-audit
    npm run generate
    Pop-Location
}
$port = if ($env:RTDA_PORT) { $env:RTDA_PORT } else { "8765" }
$server = Start-Process -FilePath $python -ArgumentList "-m", "rtda" -PassThru -NoNewWindow
for ($i = 0; $i -lt 90; $i++) {
    try {
        Invoke-WebRequest -UseBasicParsing -TimeoutSec 1 "http://127.0.0.1:$port/api/health" | Out-Null
        Start-Process "http://127.0.0.1:$port"
        break
    } catch { Start-Sleep -Seconds 1 }
}
Write-Host "Real-Time Document Assistant is running. Close this window or press Ctrl+C to stop it."
Wait-Process -Id $server.Id
