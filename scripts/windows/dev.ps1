#requires -Version 5.1
param(
    [ValidateSet('registered', 'fake')]
    [string]$Provider,
    [switch]$Silent,
    [switch]$Stop,
    [ValidateSet('auto','desktop','browser','none')]
    [string]$Open,
    [ValidateSet('production','development')]
    [string]$Mode = 'production'
)
$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent (Split-Path -Parent $PSScriptRoot)
$tools = Join-Path $root '.local\windows'
$backend = Join-Path $root 'app\backend'
$previous = @{}
foreach ($key in 'Path','UV_PROJECT_ENVIRONMENT','CURIO_PROVIDER') {
    $previous[$key] = [Environment]::GetEnvironmentVariable($key)
}
Push-Location -LiteralPath $backend
try {
    $env:Path = "$tools\node;$tools\uv;$tools\pnpm\node_modules\.bin;$env:Path"
    $env:UV_PROJECT_ENVIRONMENT = "$backend\.venv"
    if ($Provider) { $env:CURIO_PROVIDER = $Provider.ToLowerInvariant() }
    elseif (!$env:CURIO_PROVIDER) { $env:CURIO_PROVIDER = 'registered' }
    $options = @('--launcher', '--mode', $Mode.ToLowerInvariant())
    if ($Silent) { $options += '--silent' }
    if ($Open) { $options += @('--open', $Open.ToLowerInvariant()) }
    if ($Stop) { $options += '--stop' }
    if (!$Stop -and $env:CURIO_BUILD_REMOTE -eq '1') {
        & uv.exe run --frozen python ../remote/build_remote.py client
        if ($LASTEXITCODE -ne 0) { throw 'Remote client build failed.' }
    }
    & uv.exe run --frozen python src/main.py @options
    if ($LASTEXITCODE -ne 0) {
        throw 'Curio failed. Check the data directory and launch settings in app/backend/README.md.'
    }
} finally {
    Pop-Location
    foreach ($key in $previous.Keys) {
        [Environment]::SetEnvironmentVariable($key, $previous[$key], 'Process')
    }
}
