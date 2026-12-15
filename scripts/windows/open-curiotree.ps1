#requires -Version 5.1
# Open CurioTree Web App; silently starts the local service if not already running.
$ErrorActionPreference = 'Stop'
$url = 'http://127.0.0.1:5173/'

function Test-CurioReady {
    try {
        $null = Invoke-RestMethod -Uri 'http://127.0.0.1:8000/api/v1/settings' -TimeoutSec 2
        $null = Invoke-WebRequest -UseBasicParsing -Uri $url -TimeoutSec 2
        return $true
    } catch {
        return $false
    }
}

try {
    if (-not (Test-CurioReady)) {
        & (Join-Path $PSScriptRoot 'dev.ps1') -Silent
    }
    Start-Process $url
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
