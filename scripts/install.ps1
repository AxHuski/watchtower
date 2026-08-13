[CmdletBinding()]
param(
    [string]$PythonExecutable = "python"
)

$ErrorActionPreference = "Stop"
Set-StrictMode -Version Latest

$ProjectRoot = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
$Version = & $PythonExecutable -c "import sys; print(f'{sys.version_info.major}.{sys.version_info.minor}')"
if ($LASTEXITCODE -ne 0) {
    throw "Unable to run $PythonExecutable."
}
$VersionParts = $Version.Trim().Split(".")
if ([int]$VersionParts[0] -lt 3 -or ([int]$VersionParts[0] -eq 3 -and [int]$VersionParts[1] -lt 11)) {
    throw "WATCHTOWER requires Python 3.11 or newer; found $Version."
}

$VenvRoot = Join-Path $ProjectRoot ".venv"
$VenvPython = Join-Path $VenvRoot "Scripts\python.exe"
if (-not (Test-Path -LiteralPath $VenvPython)) {
    & $PythonExecutable -m venv $VenvRoot
}

& $VenvPython -m pip install --upgrade pip
& $VenvPython -m pip install --editable $ProjectRoot

Push-Location $ProjectRoot
try {
    & $VenvPython -m pip check
    & $VenvPython -m unittest discover -p "test_*.py" -v
    & $VenvPython scripts\doctor.py --json
    & $VenvPython -m py_compile watchtower.py watchtower_settings.py wraith_bridge.py scripts\doctor.py scripts\run.py
    & $VenvPython -c "from watchtower import WatchtowerApp; WatchtowerApp()"
} finally {
    Pop-Location
}

Write-Host "WATCHTOWER installation verified at $ProjectRoot"
