#requires -Version 5.1
# Open CurioTree Web App; silently starts the local service if not already running.
$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent (Split-Path -Parent $PSScriptRoot)
$runDir = Join-Path $root '.local\windows\run'
$pidFile = Join-Path $runDir 'dev.pids.json'
$runtimeFile = Join-Path $runDir 'dev.runtime.json'

function Test-PidAlive([object]$procId) {
    if ($null -eq $procId) { return $false }
    try {
        $null = Get-Process -Id ([int]$procId) -ErrorAction Stop
        return $true
    } catch {
        return $false
    }
}

function Get-CurioRuntime {
    foreach ($path in @($runtimeFile, $pidFile)) {
        if (Test-Path -LiteralPath $path -PathType Leaf) {
            try {
                return Get-Content -LiteralPath $path -Raw -Encoding UTF8 | ConvertFrom-Json
            } catch {
                return $null
            }
        }
    }
    return $null
}

function Test-CurioReady([ref]$outUrl) {
    $state = Get-CurioRuntime
    if ($state) {
        $alive = (Test-PidAlive $state.backend_pid) -or (Test-PidAlive $state.frontend_pid)
        if (-not $alive) {
            Remove-Item -LiteralPath $runtimeFile, $pidFile -Force -ErrorAction SilentlyContinue
            return $false
        }
        try {
            $null = Invoke-RestMethod -Uri "http://127.0.0.1:$($state.backend_port)/api/v1/settings" -TimeoutSec 2
            $null = Invoke-WebRequest -UseBasicParsing -Uri $state.url -TimeoutSec 2
            $outUrl.Value = $state.url
            return $true
        } catch {
            return $false
        }
    }

    try {
        $settings = Invoke-RestMethod -Uri 'http://127.0.0.1:8000/api/v1/settings' -TimeoutSec 2
        if ($null -eq $settings.lan_access_enabled) { return $false }
        $null = Invoke-WebRequest -UseBasicParsing -Uri 'http://127.0.0.1:5173/' -TimeoutSec 2
        $outUrl.Value = 'http://127.0.0.1:5173/'
        return $true
    } catch {
        return $false
    }
}

try {
    $targetUrl = 'http://127.0.0.1:5173/'
    if (-not (Test-CurioReady ([ref]$targetUrl))) {
        & (Join-Path $PSScriptRoot 'dev.ps1') -Silent
        $state = Get-CurioRuntime
        if ($state -and $state.url) { $targetUrl = $state.url }
    }
    Start-Process $targetUrl
} catch {
    $msg = "Failed to start CurioTree:`n$($_.Exception.Message)"
    try {
        Add-Type -AssemblyName PresentationFramework -ErrorAction Stop
        [System.Windows.MessageBox]::Show($msg, 'CurioTree', 'OK', 'Error') | Out-Null
    } catch {
        Write-Error $msg
    }
    exit 1
}
