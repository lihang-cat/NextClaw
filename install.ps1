# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
#  NextClaw Desktop — Isolated Sandbox Installer (Windows)
#  Creates .venv, installs all deps, sets up data dirs & config,
#  generates launch.cmd using pythonw (hidden console) + error log.
#  No system Python is touched.
# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━

$ErrorActionPreference = "Stop"

$ProjectRoot = Split-Path -Parent $MyInvocation.MyCommand.Path
$VenvDir    = Join-Path $ProjectRoot ".venv"
$DataDir    = Join-Path $ProjectRoot "data"
$LaunchCmd  = Join-Path $ProjectRoot "launch.cmd"

function Write-Info($msg)  { Write-Host "[INFO]  $msg" -ForegroundColor Cyan }
function Write-OK($msg)    { Write-Host "[OK]    $msg" -ForegroundColor Green }
function Write-Warn($msg)  { Write-Host "[WARN]  $msg" -ForegroundColor Yellow }
function Write-Fail($msg)  { Write-Host "[FAIL]  $msg" -ForegroundColor Red; exit 1 }

# ── 1. Check Python ──
Write-Info "Checking Python version..."

$PythonCmd = $null
foreach ($candidate in @("python", "python3", "py")) {
    try {
        $verRaw = & $candidate -c "import sys; print(f'{sys.version_info.major}.{sys.version_info.minor}')" 2>$null
        if ($verRaw -match "^(\d+)\.(\d+)") {
            $major = [int]$Matches[1]
            $minor = [int]$Matches[2]
            if ($major -ge 3 -and $minor -ge 10) {
                $PythonCmd = $candidate
                Write-OK "Found Python $verRaw via $candidate"
                break
            }
        }
    } catch { }
}

if (-not $PythonCmd) {
    Write-Fail "Python 3.10+ not found. Install from https://www.python.org/downloads/ — check 'Add to PATH'"
}

# ── 2. Check pythonw exists ──
$PythonW = $null
try {
    $PythonW = (Get-Command pythonw -ErrorAction Stop).Source
    Write-OK "pythonw found: $PythonW"
} catch {
    Write-Warn "pythonw not found — console window will be visible on launch"
    Write-Warn "Typical cause: Python installed without 'Add python.exe to PATH'"
}

# ── 3. Create isolated venv ──
if (Test-Path $VenvDir) {
    Write-Warn ".venv already exists — skipping (delete .venv to reinstall)"
} else {
    Write-Info "Creating isolated sandbox at .venv..."
    & $PythonCmd -m venv $VenvDir
    Write-OK "Virtual environment created"
}

# Venv Python paths
$VenvPython   = Join-Path $VenvDir "Scripts\python.exe"
$VenvPythonW  = Join-Path $VenvDir "Scripts\pythonw.exe"

# ── 4. Upgrade pip ──
Write-Info "Upgrading pip..."
& $VenvPython -m pip install --upgrade pip --quiet
Write-OK "pip upgraded"

# ── 5. Install dependencies ──
Write-Info "Installing dependencies from requirements.txt..."
$ReqFile = Join-Path $ProjectRoot "requirements.txt"
if (Test-Path $ReqFile) {
    & $VenvPython -m pip install -r $ReqFile --quiet
    Write-OK "All dependencies installed"
} else {
    Write-Fail "requirements.txt not found at $ProjectRoot"
}

# ── 6. Install Playwright browsers ──
Write-Info "Installing Playwright Chromium browser..."
try {
    & $VenvPython -m playwright install chromium --quiet 2>$null
    Write-OK "Playwright Chromium installed"
} catch {
    Write-Warn "Playwright browser install failed (optional — browse_screenshot tool won't work)"
}

# ── 7. Create data directories ──
Write-Info "Setting up data directories..."
$ChromaDir = Join-Path $DataDir "chroma_db"
New-Item -ItemType Directory -Path $ChromaDir -Force | Out-Null

$CalendarFile = Join-Path $DataDir "calendar.json"
if (-not (Test-Path $CalendarFile)) {
    Set-Content -Path $CalendarFile -Value "[]" -Encoding UTF8
}

$TodoFile = Join-Path $DataDir "todo.json"
if (-not (Test-Path $TodoFile)) {
    Set-Content -Path $TodoFile -Value "[]" -Encoding UTF8
}
Write-OK "data/ structure ready (calendar.json, todo.json, chroma_db)"

# ── 8. Create default config.toml ──
$ConfigFile = Join-Path $ProjectRoot "config.toml"
if (-not (Test-Path $ConfigFile)) {
    Write-Info "Creating default config.toml..."
    $ConfigContent = @'
[app]
name = "NextClaw Desktop"
version = "0.2.0"
language = "zh-CN"

[models]
default = "deepseek/deepseek-chat"
default_api_base = ""
default_api_key = ""
sandbox_model = "deepseek/deepseek-chat"
sandbox_api_base = ""
sandbox_api_key = ""

[orchestrator]
max_retries = 3
compress_threshold = 0.5

[memory]
warm_limit = 20
cold_limit = 100

[email]
smtp_host = ""
smtp_port = 465
smtp_user = ""
smtp_pass = ""
from_address = ""
'@
    Set-Content -Path $ConfigFile -Value $ConfigContent -Encoding UTF8
    Write-OK "config.toml created — edit it to set your model & API key"
} else {
    Write-OK "config.toml already exists — keeping your settings"
}

# ── 9. Generate launch.cmd (pythonw — hidden console) ──
Write-Info "Generating launch.cmd..."

$RunPy = Join-Path $ProjectRoot "run.py"
$LogFile = Join-Path $DataDir "nextclaw.log"

if (Test-Path $VenvPythonW) {
    # pythonw runs without console window; redirect stderr to log for debugging
    $CmdContent = @"
@echo off
set LITELLM_LOG=ERROR
set PYTHONIOENCODING=utf-8
`"$VenvPythonW`" `"$RunPy`" 2>`"$LogFile`"
"@
} elseif (Test-Path $VenvPython) {
    # Fallback: visible console if pythonw not available
    Write-Warn "pythonw.exe not found in venv — launch.cmd will show a console window"
    $CmdContent = @"
@echo off
set LITELLM_LOG=ERROR
set PYTHONIOENCODING=utf-8
`"$VenvPython`" `"$RunPy`"
"@
} else {
    Write-Fail "Neither pythonw.exe nor python.exe found in .venv"
}

Set-Content -Path $LaunchCmd -Value $CmdContent -Encoding ASCII
Write-OK "launch.cmd created — double-click to start NextClaw (no console window)"

# ── Done ──
Write-Host ""
Write-Host "━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━" -ForegroundColor Green
Write-Host "  NextClaw Desktop installed successfully!" -ForegroundColor Green
Write-Host "━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━" -ForegroundColor Green
Write-Host ""
Write-Host "  Next steps:" -ForegroundColor Cyan
Write-Host "  1. Edit config.toml — set your model ID, API base, API key" -ForegroundColor Yellow
Write-Host "  2. Double-click: launch.cmd" -ForegroundColor Yellow
Write-Host ""
Write-Host "  Error log: $LogFile" -ForegroundColor Cyan
Write-Host "  Uninstall: delete .venv/ directory — nothing else is touched" -ForegroundColor Cyan
Write-Host ""