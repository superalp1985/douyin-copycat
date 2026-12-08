# douyin-copycat :: one-shot environment setup (Windows PowerShell 5.1)
# ASCII-only on purpose: Windows PowerShell 5.1 misreads BOM-less UTF-8 scripts.
#
# Creates a self-contained venv on E: so nothing lands in the system Python
# or in C:\Users\...\AppData (browser core goes to tools\ms-playwright).
$ErrorActionPreference = 'Stop'

$Root    = Split-Path -Parent (Split-Path -Parent $MyInvocation.MyCommand.Path)
$Scripts = Join-Path $Root 'scripts'
$Venv    = Join-Path $Root '.venv'
$Vpy     = Join-Path $Venv 'Scripts\python.exe'
Write-Host "[1/5] skill root : $Root"

# --- locate a bootstrap python ----------------------------------------------
if (-not (Test-Path $Vpy)) {
    $Boot = $null
    foreach ($cand in @('python', 'py')) {
        $cmd = Get-Command $cand -ErrorAction SilentlyContinue
        if ($cmd) { $Boot = $cmd.Source; break }
    }
    if (-not $Boot) { throw "Python not found in PATH. Install Python 3.10+ first." }
    Write-Host "[2/5] creating venv with $Boot ..."
    & $Boot -m venv $Venv
    if ($LASTEXITCODE -ne 0) { throw "venv creation failed with exit code $LASTEXITCODE" }
} else {
    Write-Host "[2/5] reusing existing venv"
}
if (-not (Test-Path $Vpy)) { throw "venv python missing at $Vpy" }

# --- deps --------------------------------------------------------------------
Write-Host "[3/5] installing playwright into venv ..."
& $Vpy -m pip install --disable-pip-version-check -q -r (Join-Path $Scripts 'requirements.txt')
if ($LASTEXITCODE -ne 0) { throw "pip install failed with exit code $LASTEXITCODE" }

# --- browser core on E: ------------------------------------------------------
$env:PLAYWRIGHT_BROWSERS_PATH = Join-Path $Root 'tools\ms-playwright'
Write-Host "[4/5] downloading chromium -> $env:PLAYWRIGHT_BROWSERS_PATH"
& $Vpy -m playwright install chromium
if ($LASTEXITCODE -ne 0) { throw "playwright install failed with exit code $LASTEXITCODE" }

# --- dirs + doctor -----------------------------------------------------------
foreach ($d in @('out', 'out\inbox', 'out\_debug', 'projects', 'tools', '.credentials')) {
    $p = Join-Path $Root $d
    if (-not (Test-Path $p)) { New-Item -ItemType Directory -Path $p | Out-Null }
}

Write-Host "[5/5] self-check"
Set-Location $Scripts
& $Vpy dy_cli.py doctor

Write-Host ""
Write-Host "Done. Use the venv python for every command:"
Write-Host "  cd `"$Scripts`""
Write-Host "  & `"$Vpy`" dy_cli.py login"
Write-Host "  & `"$Vpy`" dy_cli.py search -k `"<product keyword>`" -n 30 --sort likes --days 7 --max-fans 50000"
Write-Host ""
Write-Host "ffmpeg is still required for analysis (stage 4). Install separately if doctor reports it missing."
