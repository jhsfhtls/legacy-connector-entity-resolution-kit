# Windows PowerShell bootstrap for legacy-connector-entity-resolution-kit
$ErrorActionPreference = "Stop"

$RepoRoot = Split-Path -Parent $PSScriptRoot
$VenvDir = Join-Path $RepoRoot ".venv"
$VenvPython = Join-Path $VenvDir "Scripts\python.exe"

if (-not (Test-Path $VenvPython)) {
    Write-Host "[bootstrap] Creating isolated .venv at $VenvDir"
    python -m venv $VenvDir
    if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
}

Write-Host "[bootstrap] Installing pinned dependencies into .venv"
& $VenvPython -m pip install --upgrade pip
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
& $VenvPython -m pip install -e "$RepoRoot[dev]"
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }

$LceHome = if ($env:LCE_KIT_HOME) { $env:LCE_KIT_HOME } else { Join-Path $HOME ".lce-kit" }
foreach ($sub in @("staging", "quarantine", "state")) {
    $dir = Join-Path $LceHome $sub
    if (-not (Test-Path $dir)) {
        New-Item -ItemType Directory -Force -Path $dir | Out-Null
    }
}

$LceExe = Join-Path $VenvDir "Scripts\lce.exe"
& $LceExe --help | Out-Null
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
Write-Host "[bootstrap] Ready. Runtime home: $LceHome"
