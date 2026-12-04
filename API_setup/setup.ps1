# Setup for Windows. Run in this folder:
#     powershell -ExecutionPolicy Bypass -File .\setup.ps1
# Safe to run many times.

$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot

# 1. Find Python 3.10+ (prefer the "py" launcher, fall back to "python")
$pyExe = $null; $pyArgs = @()
foreach ($cand in @("py -3.12", "py -3", "python")) {
    $parts = $cand.Split(" ")
    $a = @($parts | Select-Object -Skip 1)
    try {
        $v = & $parts[0] @a -c "import sys; print(sys.version_info >= (3, 10))" 2>$null
        if ($v -eq "True") { $pyExe = $parts[0]; $pyArgs = $a; break }
    } catch {}
}
if (-not $pyExe) { Write-Host "!! Python 3.10+ not found. Install it from https://python.org (tick 'Add to PATH')." -ForegroundColor Red; exit 1 }

if (-not (Test-Path ".venv")) {
    Write-Host "==> Creating .venv..." -ForegroundColor Cyan
    & $pyExe @pyArgs -m venv .venv
}
$py = ".\.venv\Scripts\python.exe"

# 2. Packages
Write-Host "==> Installing packages (takes a few minutes)..." -ForegroundColor Cyan
& $py -m pip install --upgrade pip --quiet
& $py -m pip install -r requirements.txt --quiet
if ($LASTEXITCODE -ne 0) { Write-Host "!! pip install failed (internet / disk space?)" -ForegroundColor Red; exit 1 }

# 3. Jupyter kernel
& $py -m ipykernel install --user --name hackapertus --display-name "Python (hackapertus)"

# 4. Config files
if (-not (Test-Path ".env")) { Copy-Item ".env.example" ".env" }
if (-not (Test-Path "token.txt")) { New-Item -ItemType File "token.txt" | Out-Null }

# 5. Smoke test if the key is there
if ((Get-Item "token.txt").Length -gt 0 -or (Select-String -Path ".env" -Pattern "^APERTUS_API_KEY=.+" -Quiet)) {
    Write-Host "==> Testing Apertus..." -ForegroundColor Cyan
    & $py apertus.py --list-models
    & $py apertus.py "Say hello to the Basel hackathon in one sentence."
} else {
    Write-Host "==> No key yet: paste it into token.txt, then run: python apertus.py --list-models" -ForegroundColor Yellow
}

Write-Host ""
Write-Host "Done. Next:" -ForegroundColor Green
Write-Host "  .\.venv\Scripts\Activate.ps1"
Write-Host "  python apertus.py ""Hello"""
