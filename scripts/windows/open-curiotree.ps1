#requires -Version 5.1
# Open CurioTree Web App; silently starts the local service if not already running.
$ErrorActionPreference = 'Stop'
try {
    & (Join-Path $PSScriptRoot 'dev.ps1') -Silent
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
