#requires -Version 5.1
# AC-47 offline verification only. Requires setup.ps1 or setup-cn.ps1.
param(
    [string]$Samples
)
$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent (Split-Path -Parent $PSScriptRoot)
$uv = Join-Path $root '.local\windows\uv\uv.exe'
$hadSamples = $env:CURIO_WINDOWS_SAMPLES
$hadEnvironment = $env:UV_PROJECT_ENVIRONMENT
if (!(Test-Path -LiteralPath $uv -PathType Leaf)) {
    throw 'Run scripts\windows\setup.ps1 or setup-cn.ps1 in this checkout first.'
}
# Resolve a caller-relative directory before moving to the repository root.
if ($Samples) {
    if (!(Test-Path -LiteralPath $Samples -PathType Container)) {
        throw 'Provide the directory containing the AC-47 Windows test samples.'
    }
    $Samples = (Get-Item -LiteralPath $Samples).FullName
}
Push-Location -LiteralPath $root
try {
    $env:UV_PROJECT_ENVIRONMENT = Join-Path $root 'app\backend\.venv'
    $env:CURIO_WINDOWS_SAMPLES = $Samples
    $tests = @('app/backend/tests/test_isolation_windows.py')
    if ($Samples) {
        $tests += 'app/backend/tests/check_windows_native.py'
    }
    & $uv run --offline --no-sync --project app/backend python -m pytest -q -rs --tb=short --show-capture=no @tests
    if ($LASTEXITCODE -ne 0) { throw "Native checks failed (exit $LASTEXITCODE)." }
} finally {
    $env:CURIO_WINDOWS_SAMPLES = $hadSamples
    $env:UV_PROJECT_ENVIRONMENT = $hadEnvironment
    Pop-Location
}
