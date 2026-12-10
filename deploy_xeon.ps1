param(
    [switch]$SkipPull
)

$ErrorActionPreference = "Stop"
Set-Location -Path $PSScriptRoot

Write-Host "=== KHAI HOAN CONTENT HUB · XEON 24/7 DOCKER DEPLOY ===" -ForegroundColor Cyan

# 1. Disable AC Standby/Sleep on Windows Server (best effort)
try {
    powercfg /change standby-timeout-ac 0 | Out-Null
    Write-Host "[OK] Windows AC Sleep disabled (24/7 mode)." -ForegroundColor Green
} catch {
    Write-Host "[WARN] Could not set powercfg standby-timeout-ac (run as Admin once if needed)." -ForegroundColor Yellow
}

# 2. Ensure persistent host folders exist
New-Item -ItemType Directory -Force -Path ".\data", ".\data\backups", ".\uploads" | Out-Null

# 3. Auto-migrate root content_hub.sqlite into .\data\content_hub.sqlite on first run
if ((Test-Path ".\content_hub.sqlite") -and -not (Test-Path ".\data\content_hub.sqlite")) {
    Copy-Item ".\content_hub.sqlite" ".\data\content_hub.sqlite" -Force
    Write-Host "[OK] Migrated existing content_hub.sqlite -> .\data\content_hub.sqlite" -ForegroundColor Green
}

# 4. Ensure .env exists
if (-not (Test-Path ".\.env")) {
    Copy-Item ".\.env.example" ".\.env"
    Write-Host "[OK] Created .env from .env.example (edit CLOUDFLARE_TUNNEL_TOKEN in .env for fixed domain)." -ForegroundColor Yellow
}

# 5. Pull latest code from origin/main unless -SkipPull is passed
if (-not $SkipPull -and (Test-Path ".\.git")) {
    Write-Host "[GIT] Pulling latest code from origin/main..." -ForegroundColor Cyan
    git pull --rebase origin main
}

# 6. Build & start 24/7 containers
Write-Host "[DOCKER] Building & starting khaihoan-content-hub + khaihoan-cloudflared..." -ForegroundColor Cyan
docker compose up -d --build

# 7. Verify local healthcheck & display LAN + Public HTTPS URLs
Start-Sleep -Seconds 5
try {
    $health = Invoke-RestMethod -Uri "http://127.0.0.1:8896/health" -TimeoutSec 10
    Write-Host "[OK] Content Hub healthy: $($health.tools) MCP tools online!" -ForegroundColor Green
} catch {
    Write-Host "[WARN] Waiting for container startup... check: docker compose logs -f content-hub" -ForegroundColor Yellow
}

$lanIp = (Get-NetIPAddress -AddressFamily IPv4 | Where-Object {
    $_.IPAddress -notlike "127.*" -and $_.IPAddress -notlike "169.254.*" -and $_.InterfaceAlias -notmatch "vEthernet|WSL|Docker|Loopback"
} | Select-Object -First 1 -ExpandProperty IPAddress)

Write-Host ""
Write-Host "------------------------------------------------------------" -ForegroundColor DarkGray
Write-Host "  Local URL:        http://127.0.0.1:8896"
if ($lanIp) {
    Write-Host "  LAN URL (Mac/PC): http://$($lanIp):8896" -ForegroundColor Green
}

Start-Sleep -Seconds 4
$cfLogs = docker compose logs --tail=60 cloudflared 2>&1 | Out-String
if ($cfLogs -match "(https://[a-zA-Z0-9-]+\.trycloudflare\.com)") {
    $pubUrl = $Matches[1]
    Write-Host "  Public HTTPS:     $pubUrl" -ForegroundColor Yellow
    Write-Host "  Gemini Web MCP:   $pubUrl/mcp" -ForegroundColor Cyan
} else {
    Write-Host "  Cloudflare Logs:  Run 'docker compose logs -f cloudflared' (Named Tunnel active or provisioning)" -ForegroundColor Cyan
}
Write-Host "------------------------------------------------------------" -ForegroundColor DarkGray
