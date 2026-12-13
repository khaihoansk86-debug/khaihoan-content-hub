param(
  [ValidateSet("background", "login", "stop", "status")]
  [string]$Mode = "background",
  [string]$HubUrl = "http://127.0.0.1:8896",
  [string]$StartUrl = "https://www.threads.com/"
)

$ErrorActionPreference = "Stop"
$RootDir = Split-Path -Parent $PSScriptRoot
$ProfileDir = Join-Path $RootDir "chrome_worker_profile"
$ExtSrcDir = Join-Path $RootDir "chrome_sidepanel"
$ExtRunDir = Join-Path $RootDir "chrome_sidepanel_xeon"
$PidFile = Join-Path $RootDir "data\xeon_chrome_worker.pid"

# Locate Chrome for Testing (supports --load-extension in 2026) or fallback to Google Chrome / Edge
$ChromeCandidates = @()
$PupRoot = Join-Path $env:USERPROFILE ".cache\puppeteer"
if (Test-Path $PupRoot) {
  $ChromeCandidates += (Get-ChildItem $PupRoot -Recurse -Filter "chrome.exe" -ErrorAction SilentlyContinue | Select-Object -First 1 -ExpandProperty FullName)
}
$ChromeCandidates += @(
  "C:\Program Files\Google\Chrome\Application\chrome.exe",
  "C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
  "C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe"
)
$ChromeExe = $ChromeCandidates | Where-Object { $_ -and (Test-Path $_) } | Select-Object -First 1
if (-not $ChromeExe) {
  throw "Khong tim thay trinh duyet Chrome/Chromium tren may Xeon."
}

function Stop-Worker {
  if (Test-Path $PidFile) {
    $wpid = (Get-Content $PidFile -ErrorAction SilentlyContinue | Select-Object -First 1).Trim()
    if ($wpid -match '^\d+$') {
      Stop-Process -Id ([int]$wpid) -Force -ErrorAction SilentlyContinue
    }
    Remove-Item $PidFile -Force -ErrorAction SilentlyContinue
  }
  Get-CimInstance Win32_Process -Filter "Name='chrome.exe' OR Name='msedge.exe'" -ErrorAction SilentlyContinue |
    Where-Object { $_.CommandLine -like "*chrome_worker_profile*" } |
    ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }
}

if ($Mode -eq "status") {
  $procs = Get-CimInstance Win32_Process -Filter "Name='chrome.exe' OR Name='msedge.exe'" -ErrorAction SilentlyContinue |
    Where-Object { $_.CommandLine -like "*chrome_worker_profile*" }
  $cnt = ($procs | Measure-Object).Count
  $ramMb = [math]::Round((($procs | Measure-Object WorkingSetSize -Sum).Sum / 1MB), 1)
  Write-Output "XeonChromeWorker RunningProcs=$cnt RAM_MB=$ramMb Binary=$ChromeExe"
  exit 0
}

if ($Mode -eq "stop") {
  Stop-Worker
  Write-Output "XeonChromeWorker STOPPED"
  exit 0
}

# Prepare isolated Xeon Standby Extension copy pointing at local Hub URL (`http://127.0.0.1:8896` or HubUrl)
New-Item -ItemType Directory -Force -Path $ProfileDir | Out-Null
New-Item -ItemType Directory -Force -Path (Split-Path -Parent $PidFile) | Out-Null
if (Test-Path $ExtRunDir) { Remove-Item $ExtRunDir -Recurse -Force }
Copy-Item $ExtSrcDir $ExtRunDir -Recurse -Force

# Bake Standby identity (`xeon_worker_1`, `device_role="standby"`, HubUrl) directly into Xeon worker copy
$spPath = Join-Path $ExtRunDir "sidepanel.js"
$bgPath = Join-Path $ExtRunDir "background.js"
$spTxt = (Get-Content $spPath -Raw -Encoding UTF8).Replace("http://127.0.0.1:8896", $HubUrl.TrimEnd('/'))
$bgTxt = (Get-Content $bgPath -Raw -Encoding UTF8).Replace("http://127.0.0.1:8896", $HubUrl.TrimEnd('/'))
Set-Content -Path $spPath -Value $spTxt -Encoding UTF8
Set-Content -Path $bgPath -Value $bgTxt -Encoding UTF8

# Auto-authenticate against local Xeon Hub using .env admin password (runtime-only, never committed to Git)
$WorkerDefaults = @{
  hub_url          = $HubUrl.TrimEnd('/')
  device_id        = "xeon_worker_1"
  device_role      = "standby"
  bound_profile_id = "khai_hoan"
  machine_name     = "Xeon Server 24/7"
  machine_label    = "Xeon Server 24/7 · Chrome Trực Đêm (Ngầm)"
}
$EnvFile = Join-Path $RootDir ".env"
if (Test-Path $EnvFile) {
  $AdminPass = ""
  foreach ($ln in (Get-Content $EnvFile -Encoding UTF8)) {
    if ($ln -match '^\s*CONTENT_HUB_ADMIN_PASSWORD\s*=\s*(.+)$') { $AdminPass = $Matches[1].Trim() }
  }
  if ($AdminPass) {
    try {
      $loginRes = Invoke-RestMethod -Uri "$($HubUrl.TrimEnd('/'))/api/auth/login" -Method POST -ContentType "application/json" -Body (@{ username = "admin"; password = $AdminPass } | ConvertTo-Json -Compress) -TimeoutSec 5
      if ($loginRes.token) {
        $WorkerDefaults["auth_token"] = $loginRes.token
        $WorkerDefaults["staff_name"] = ($loginRes.user.display_name | ForEach-Object { $_ })
      }
    } catch {}
  }
}
$wdJson = ($WorkerDefaults | ConvertTo-Json -Compress)
[System.IO.File]::WriteAllText((Join-Path $ExtRunDir "worker_defaults.json"), $wdJson, (New-Object System.Text.UTF8Encoding($false)))

# Clean any running instance before relaunch
Stop-Worker
Start-Sleep -Milliseconds 600

$ArgsList = @(
  "--user-data-dir=`"$ProfileDir`"",
  "--load-extension=`"$ExtRunDir`"",
  "--no-first-run",
  "--no-default-browser-check",
  "--disable-background-timer-throttling",
  "--disable-backgrounding-occluded-windows",
  "--disable-renderer-backgrounding",
  "--disable-features=CalculateNativeWinOcclusion"
)

if ($Mode -eq "background") {
  # Runs minimized & offscreen with BelowNormal priority so it NEVER steals desktop focus or POS/Supabase CPU!
  $ArgsList += @(
    "--window-position=-32000,-32000",
    "--window-size=1280,820",
    "`"$StartUrl`""
  )
  $proc = Start-Process -FilePath $ChromeExe -ArgumentList $ArgsList -WindowStyle Minimized -PassThru
} else {
  $ArgsList += @("`"$StartUrl`"")
  $proc = Start-Process -FilePath $ChromeExe -ArgumentList $ArgsList -PassThru
}

if ($proc) {
  Set-Content -Path $PidFile -Value $proc.Id -Encoding ASCII
  Start-Sleep -Seconds 1
  Get-CimInstance Win32_Process -Filter "Name='chrome.exe' OR Name='msedge.exe'" -ErrorAction SilentlyContinue |
    Where-Object { $_.CommandLine -like "*chrome_worker_profile*" } |
    ForEach-Object {
      try { (Get-Process -Id $_.ProcessId).PriorityClass = 'BelowNormal' } catch {}
    }
  Write-Output "XeonChromeWorker STARTED Mode=$Mode PID=$($proc.Id) Binary=$ChromeExe Profile=$ProfileDir"
}
