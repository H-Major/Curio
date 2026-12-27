#requires -Version 5.1
# AC-47 / AC-50 offline verification only. Requires setup.ps1 or setup-cn.ps1.
param(
    [string]$Samples,
    [switch]$IncludeSite,
    [switch]$Desktop
)
$ErrorActionPreference = 'Stop'
$arch = if ($env:PROCESSOR_ARCHITEW6432) { $env:PROCESSOR_ARCHITEW6432 } else { $env:PROCESSOR_ARCHITECTURE }
if ($arch -ne 'AMD64') {
    throw "Curio native checks require Windows x64. Found $arch."
}
$root = Split-Path -Parent (Split-Path -Parent $PSScriptRoot)
$uv = Join-Path $root '.local\windows\uv\uv.exe'
$hadSamples = $env:CURIO_WINDOWS_SAMPLES
$hadEnvironment = $env:UV_PROJECT_ENVIRONMENT
if (!(Test-Path -LiteralPath $uv -PathType Leaf)) {
    throw 'Run scripts\windows\setup.ps1 or setup-cn.ps1 in this checkout first.'
}
# Resolve a caller-relative directory before moving to the repository root.
if ($Desktop -and !$Samples) {
    throw 'Pass -Samples for the verified Codex ACP adapter used with desktop installations.'
}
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
    if ($IncludeSite) {
        if (!(Get-Command git.exe -CommandType Application -ErrorAction SilentlyContinue)) {
            throw 'Install Git for Windows to run the local worktree checks.'
        }
        $tests += @(
            'app/backend/tests/test_development_windows.py',
            'app/backend/tests/test_answer_files.py::test_delivery_and_private_fork',
            'app/backend/tests/test_personal_upgrade.py',
            'app/backend/tests/test_site_recovery.py',
            'app/backend/tests/test_demo.py',
            'app/backend/tests/test_personal_chat.py',
            'app/backend/tests/test_identity_api.py::test_setup_expiry_reissue_and_single_claim',
            'app/backend/tests/test_identity_api.py::test_ordinary_access_and_sandbox_routes_are_retired',
            'app/backend/tests/test_identity_api.py::test_network_exact_site_membership_and_local_admin'
        )
    }
    if ($Samples) {
        $tests += 'app/backend/tests/check_windows_native.py'
    }
    if ($Desktop) {
        $tests += 'app/backend/tests/check_windows_desktop.py'
    }
    & $uv run --offline --no-sync --project app/backend python -X utf8 -m pytest -q -rs --tb=short --show-capture=no @tests
    if ($LASTEXITCODE -ne 0) { throw "Native checks failed (exit $LASTEXITCODE)." }
} finally {
    $env:CURIO_WINDOWS_SAMPLES = $hadSamples
    $env:UV_PROJECT_ENVIRONMENT = $hadEnvironment
    Pop-Location
}
