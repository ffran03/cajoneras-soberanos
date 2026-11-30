# Instala dependencias (la primera vez), compila el frontend y levanta la app.
#   .\iniciar.ps1        solo en esta compu:            http://localhost:8000
#   .\iniciar.ps1 -Red   también desde otras compus de la misma red (Wi-Fi o cable)
param([switch]$Red)
$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $MyInvocation.MyCommand.Path

Set-Location "$root\backend"
if (-not (Test-Path ".venv")) {
    python -m venv .venv
    .\.venv\Scripts\python -m pip install --upgrade pip
    .\.venv\Scripts\python -m pip install -r requirements.txt
}
if (-not (Test-Path ".env")) { Copy-Item ".env.example" ".env" }

Set-Location "$root\frontend"
if (-not (Test-Path "node_modules")) { npm install }
npm run build

Set-Location "$root\backend"
$listen = "127.0.0.1"
Write-Host "App en http://localhost:8000  (Ctrl+C para detener)"
if ($Red) {
    $listen = "0.0.0.0"
    $ips = Get-NetIPAddress -AddressFamily IPv4 |
        Where-Object { $_.IPAddress -notlike "127.*" -and $_.IPAddress -notlike "169.254.*" } |
        Select-Object -ExpandProperty IPAddress
    foreach ($ip in $ips) { Write-Host "Desde otra compu de la misma red: http://${ip}:8000" }
    Write-Host "Si Windows pregunta, permití el acceso solo en redes privadas."
}
.\.venv\Scripts\python -m uvicorn app.main:app --host $listen --port 8000
