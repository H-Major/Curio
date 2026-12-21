#requires -Version 5.1
param(
    [ValidateSet('production','development')]
    [string]$Mode = 'production'
)
& (Join-Path $PSScriptRoot 'dev.ps1') -Stop -Mode $Mode
