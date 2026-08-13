[CmdletBinding()]
param(
    [Parameter(Mandatory = $true)]
    [string]$WraithRoot,
    [string]$PythonExecutable = ""
)

$ErrorActionPreference = "Stop"
Set-StrictMode -Version Latest

$ProjectRoot = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
$ResolvedWraithRoot = (Resolve-Path -LiteralPath $WraithRoot).Path
$Snapshot = Join-Path $ResolvedWraithRoot "reports\phase10_watchtower\snapshot.json"
if (-not (Test-Path -LiteralPath $Snapshot)) {
    throw "WRAITH Phase 10 snapshot not found: $Snapshot"
}

if (-not $PythonExecutable) {
    $VenvPython = Join-Path $ProjectRoot ".venv\Scripts\python.exe"
    $PythonExecutable = if (Test-Path -LiteralPath $VenvPython) { $VenvPython } else { "python" }
}

$env:WATCHTOWER_WRAITH_STATUS = $Snapshot
Push-Location $ProjectRoot
try {
    & $PythonExecutable watchtower.py
} finally {
    Pop-Location
}
