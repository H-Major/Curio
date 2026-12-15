#requires -Version 5.1
# Stop background CurioTree services started with .\scripts\windows\dev.ps1 -Silent
$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent (Split-Path -Parent $PSScriptRoot)
$pidFile = Join-Path $root '.local\windows\run\dev.pids.json'
$runtimeFile = Join-Path $root '.local\windows\run\dev.runtime.json'

if (!(Test-Path -LiteralPath $pidFile -PathType Leaf)) {
    Write-Host 'No background service PID file found.'
    exit 0
}

$data = Get-Content -LiteralPath $pidFile -Raw -Encoding UTF8 | ConvertFrom-Json
foreach ($prop in @('frontend_pid', 'backend_pid')) {
    $procId = $data.$prop
    if ($procId) {
        & "$env:SystemRoot\System32\taskkill.exe" /PID ([int]$procId) /T /F 2>$null | Out-Null
    }
}
Remove-Item -LiteralPath $pidFile, $runtimeFile -Force -ErrorAction SilentlyContinue
Write-Host 'CurioTree background services stopped.'
