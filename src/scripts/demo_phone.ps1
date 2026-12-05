# Phone demo: runs the app behind a public HTTPS tunnel so passkeys work on a real phone.
#
#   .\src\scripts\demo_phone.ps1                          # Cloudflare quick tunnel (no account; new URL every run)
#   .\src\scripts\demo_phone.ps1 -NgrokDomain my-name.ngrok-free.app   # fixed ngrok domain (passkeys survive restarts)
#
# Needs: cloudflared (winget install Cloudflare.cloudflared) or ngrok (winget install ngrok.ngrok + ngrok config add-authtoken <token>).
# WebAuthn only works over HTTPS and binds every passkey to the domain (RP_ID), so the app must know the tunnel URL
# before it starts. This script opens the tunnel first, reads its URL, then starts uvicorn with RP_ID/ORIGIN set.

param(
    [string]$NgrokDomain = "",
    [int]$Port = 8000,
    [switch]$KeepData   # keep data/hotel.db (default: reset it when the domain changes, see below)
)

$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot      # src/: the app, data/, frontend/
$repo = Split-Path -Parent $root              # repository root: .venv and .env live here
Set-Location $root

# ---- Python environment -------------------------------------------------------------------------------------
$venv = Join-Path $repo ".venv"
if (-not (Test-Path "$venv\Scripts\python.exe")) {
    if (-not (Get-Command python -ErrorAction SilentlyContinue)) { throw "python not found. Install Python 3.10+ and try again." }
    Write-Host "Creating .venv and installing requirements ..." -ForegroundColor Cyan
    python -m venv $venv
    & "$venv\Scripts\python.exe" -m pip install -q -r requirements.txt
}
$python = Join-Path $venv "Scripts\python.exe"
$env:HF_HUB_DISABLE_SYMLINKS_WARNING = "1"   # Whisper model cache on Windows: harmless warning, hide it
# check without importing (no stderr output: in Windows PowerShell 5.1 stderr + "Stop" would abort the script)
& $python -c "import importlib.util, sys; sys.exit(0 if importlib.util.find_spec('faster_whisper') else 1)"
$speech = ($LASTEXITCODE -eq 0)

# ---- Tunnel -------------------------------------------------------------------------------------------------
$logDir = Join-Path $root "data"
New-Item -ItemType Directory -Force -Path $logDir | Out-Null
# A tunnel left over from a run whose window was closed (no Ctrl+C) would keep running hidden: stop it first.
$pidFile = Join-Path $logDir "tunnel.pid"
if (Test-Path $pidFile) {
    $old = Get-Process -Id ([int](Get-Content $pidFile -Raw)) -ErrorAction SilentlyContinue
    if ($old -and $old.ProcessName -in @("cloudflared", "ngrok")) { Stop-Process -Id $old.Id -ErrorAction SilentlyContinue }
    Remove-Item $pidFile -ErrorAction SilentlyContinue
}
$tunnel = $null
$url = $null

if ($NgrokDomain) {
    if (-not (Get-Command ngrok -ErrorAction SilentlyContinue)) { throw "ngrok not found. Install: winget install ngrok.ngrok" }
    $tunnel = Start-Process ngrok -ArgumentList "http", "--url=$NgrokDomain", "$Port", "--log=stdout" `
        -PassThru -WindowStyle Hidden -RedirectStandardOutput (Join-Path $logDir "tunnel.log")
    $url = "https://$NgrokDomain"
} else {
    if (-not (Get-Command cloudflared -ErrorAction SilentlyContinue)) { throw "cloudflared not found. Install: winget install Cloudflare.cloudflared" }
    $log = Join-Path $logDir "tunnel.log"
    Remove-Item $log -ErrorAction SilentlyContinue
    $tunnel = Start-Process cloudflared -ArgumentList "tunnel", "--no-autoupdate", "--url", "http://localhost:$Port" `
        -PassThru -WindowStyle Hidden -RedirectStandardError $log -RedirectStandardOutput (Join-Path $logDir "tunnel.out.log")
    Write-Host "Waiting for the Cloudflare tunnel URL ..." -ForegroundColor Cyan
    for ($i = 0; $i -lt 60 -and -not $url; $i++) {
        Start-Sleep -Milliseconds 500
        if (Test-Path $log) {
            # the tunnel URL, not api.trycloudflare.com (which appears in error messages)
            $m = Select-String -Path $log -Pattern "https://(?!api\.)[a-z0-9-]+\.trycloudflare\.com" | Select-Object -First 1
            if ($m) { $url = $m.Matches[0].Value }
        }
    }
    if (-not $url) { Stop-Process -Id $tunnel.Id -ErrorAction SilentlyContinue; throw "No tunnel URL after 30 s; see $log" }
}

Set-Content -Path $pidFile -Value $tunnel.Id
$hostName = ([Uri]$url).Host

# Passkeys are bound to the domain, and enrollment codes (DEMO-1001 ...) are single use. When the domain changes,
# the old passkeys can't be used anyway, so start from fresh demo data unless -KeepData is given.
$lastFile = Join-Path $logDir "last_rp_id.txt"
$last = if (Test-Path $lastFile) { (Get-Content $lastFile -Raw).Trim() } else { "" }
if (-not $KeepData -and $last -ne $hostName -and (Test-Path "data\hotel.db")) {
    Remove-Item "data\hotel.db"
    Write-Host "Domain changed: demo data reset (enrollment codes DEMO-1001 ... usable again)." -ForegroundColor Yellow
}
Set-Content -Path $lastFile -Value $hostName

$env:RP_ID = $hostName
$env:ORIGIN = $url

Write-Host ""
Write-Host "  Front desk (check-in): $url/checkin" -ForegroundColor Green
Write-Host "  Guest concierge:       $url/" -ForegroundColor Green
Write-Host "  Lobby kiosk:           $url/?kiosk=1" -ForegroundColor Green
Write-Host ""
Write-Host "  Open these URLs, not localhost: passkeys only work on the tunnel domain." -ForegroundColor DarkGray
Write-Host "  To get a URL onto the phone: Chrome address bar > Share > Create QR code." -ForegroundColor DarkGray
if (-not $speech) {
    Write-Host "  Voice input off: .venv\Scripts\pip install faster-whisper  (then restart)" -ForegroundColor DarkGray
}
Write-Host "  Stop with Ctrl+C (also stops the tunnel)." -ForegroundColor DarkGray
Write-Host ""

try {
    # --proxy-headers: take the guest's IP from the tunnel's X-Forwarded-For, so rate limits are per guest
    # and not shared by everyone coming through the tunnel.
    & $python -m uvicorn app.main:app --port $Port --proxy-headers --forwarded-allow-ips "127.0.0.1"
} finally {
    if ($tunnel) { Stop-Process -Id $tunnel.Id -ErrorAction SilentlyContinue }
    Remove-Item $pidFile -ErrorAction SilentlyContinue
}
