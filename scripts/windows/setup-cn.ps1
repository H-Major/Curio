#requires -Version 5.1
# Windows China mirror setup wrapper
$ErrorActionPreference = 'Stop'
& (Join-Path $PSScriptRoot 'setup.ps1') -ChinaMirror @args
