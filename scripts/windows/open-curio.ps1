#requires -Version 5.1
# Open Curio Web App; silently starts the local service if not already running.
$ErrorActionPreference = 'Stop'
try {
    & (Join-Path $PSScriptRoot 'dev.ps1') -Silent
} catch {
    $msg = "Failed to start Curio:`n$($_.Exception.Message)"
    try {
        Add-Type -AssemblyName PresentationFramework -ErrorAction Stop
        [System.Windows.MessageBox]::Show($msg, 'Curio', 'OK', 'Error') | Out-Null
    } catch {
        Write-Error $msg
    }
    exit 1
}
