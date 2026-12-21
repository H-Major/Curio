#requires -Version 5.1
param(
    [ValidateSet('registered', 'codex', 'fake')]
    [string]$Provider,
    [switch]$Silent,
    [switch]$Stop,
    [ValidateSet('production','development')]
    [string]$Mode = 'production'
)
$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent (Split-Path -Parent $PSScriptRoot)
$tools = Join-Path $root '.local\windows'
$backend = Join-Path $root 'app\backend'
$previous = @{}
foreach ($key in 'Path','UV_PROJECT_ENVIRONMENT','CURIOTREE_PROVIDER') {
    $previous[$key] = [Environment]::GetEnvironmentVariable($key)
}
Push-Location -LiteralPath $backend
try {
    $env:Path = "$tools\node;$tools\uv;$tools\pnpm\node_modules\.bin;$env:Path"
    $env:UV_PROJECT_ENVIRONMENT = "$backend\.venv"
    if ($Provider) { $env:CURIOTREE_PROVIDER = $Provider.ToLowerInvariant() }
    elseif (!$env:CURIOTREE_PROVIDER) { $env:CURIOTREE_PROVIDER = 'registered' }
    $options = @('--launcher', '--mode', $Mode.ToLowerInvariant())
    if ($Silent) { $options += '--silent' }
    if ($Stop) { $options += '--stop' }
    & uv.exe run --frozen python src/main.py @options
    if ($LASTEXITCODE -ne 0) {
        throw 'CurioTree failed. Check the data directory and trusted localhost TLS settings in app/backend/README.md.'
    }
} finally {
    Pop-Location
    foreach ($key in $previous.Keys) {
        [Environment]::SetEnvironmentVariable($key, $previous[$key], 'Process')
    }
}
