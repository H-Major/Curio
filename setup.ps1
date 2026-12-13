#requires -Version 5.1
# Windows PowerShell 5.1 / PowerShell 7. All bootstrap tools stay in the checkout.
$ErrorActionPreference = 'Stop'
$tools = Join-Path $PSScriptRoot '.local\windows'
$backend = Join-Path $PSScriptRoot 'app\backend'
$frontend = Join-Path $PSScriptRoot 'app\frontend'
$arch = if ($env:PROCESSOR_ARCHITEW6432) { $env:PROCESSOR_ARCHITEW6432 } else { $env:PROCESSOR_ARCHITECTURE }
switch ($arch) {
    'AMD64' {
        $nodeArch = 'x64'
        $uvArch = 'x86_64'
        $nodeHash = '7c93e9d92bf68c07182b471aa187e35ee6cd08ef0f24ab060dfff605fcc1c57c'
        $uvHash = 'acd56d3aa1f34368c52f7f5d3230abdf3e17f43247c396c0096821f5219b5c6c'
    }
    'ARM64' {
        $nodeArch = 'arm64'
        $uvArch = 'aarch64'
        $nodeHash = '380d375cf650c5a7f2ef3ce29ac6ea9a1c9d2ec8ea8e8391e1a34fd543886ab3'
        $uvHash = '3992b7145b046670430ef0b7797c6df30072f934c944cc3cd0ef67630eef2055'
    }
    default { throw "Expected Windows x64 or ARM64, found $arch." }
}

function Install-CurioTool($Name, $Binary, $Url, $Digest) {
    $target = Join-Path $tools $Name
    if (Test-Path -LiteralPath (Join-Path $target $Binary) -PathType Leaf) { return }
    $stage = Join-Path $tools ([guid]::NewGuid().ToString())
    [void][IO.Directory]::CreateDirectory($stage)
    try {
        $zip = Join-Path $stage 'download.zip'
        $out = Join-Path $stage 'unpacked'
        Write-Host "Downloading $Name..."
        Invoke-WebRequest -UseBasicParsing -Uri $Url -OutFile $zip
        if ((Get-FileHash -LiteralPath $zip -Algorithm SHA256).Hash -ne $Digest) {
            throw "SHA-256 mismatch for $Name."
        }
        Expand-Archive -LiteralPath $zip -DestinationPath $out
        $exe = Get-ChildItem -LiteralPath $out -Filter $Binary -File -Recurse | Select-Object -First 1
        if (!$exe) { throw "Missing $Binary in download." }
        [IO.Directory]::Move($exe.DirectoryName, $target)
    } finally {
        [IO.Directory]::Delete($stage, $true)
    }
}

function Invoke-CurioTool($Executable, [string[]]$Arguments) {
    & $Executable @Arguments
    if ($LASTEXITCODE -ne 0) { throw "$Executable exited with code $LASTEXITCODE." }
}

$oldPath = $env:Path
$oldEnvironment = $env:UV_PROJECT_ENVIRONMENT
$oldTls = [Net.ServicePointManager]::SecurityProtocol
Push-Location -LiteralPath $PSScriptRoot
try {
    [Net.ServicePointManager]::SecurityProtocol = $oldTls -bor [Net.SecurityProtocolType]::Tls12
    Write-Host '[1/4] Preparing local tools'
    Install-CurioTool 'uv' 'uv.exe' "https://github.com/astral-sh/uv/releases/download/0.13.15/uv-$uvArch-pc-windows-msvc.zip" $uvHash
    Install-CurioTool 'node' 'node.exe' "https://nodejs.org/dist/v22.22.2/node-v22.22.2-win-$nodeArch.zip" $nodeHash
    $env:Path = "$tools\node;$tools\uv;$oldPath"
    $env:UV_PROJECT_ENVIRONMENT = "$backend\.venv"
    $npm = "$tools\node\npm.cmd"
    $pnpm = "$tools\pnpm\node_modules\.bin\pnpm.cmd"
    $spec = (Get-Content -LiteralPath "$frontend\package.json" -Raw -Encoding UTF8 | ConvertFrom-Json).packageManager
    if ($spec -notmatch '^pnpm@[0-9]+\.[0-9]+\.[0-9]+$') { throw 'Expected a pinned pnpm version.' }
    $flags = @('--no-save', '--no-package-lock', '--no-audit', '--no-fund')
    if (!(Test-Path -LiteralPath $pnpm) -or "pnpm@$(& $pnpm --version)" -ne $spec) {
        Invoke-CurioTool $npm (@('install', '--prefix', "$tools\pnpm", $spec) + $flags)
    }

    Write-Host '[2/4] Preparing Python 3.12 and SQLite'
    Push-Location -LiteralPath $backend
    try {
        Invoke-CurioTool "$tools\uv\uv.exe" @('sync', '--locked', '--managed-python', '--python', '3.12')
        Invoke-CurioTool "$tools\uv\uv.exe" @('run', '--locked', 'python', '-c', "import sys,sqlite3; sys.path.insert(0,'src'); from db import guard; guard(); print('SQLite', sqlite3.sqlite_version)")
    } finally { Pop-Location }

    Write-Host '[3/4] Installing frontend dependencies'
    Invoke-CurioTool $pnpm @('--dir', $frontend, 'install', '--frozen-lockfile')
    Invoke-CurioTool "$tools\node\node.exe" @("$frontend\node_modules\vite\bin\vite.js", '--version')

    Write-Host '[4/4] Installing Codex ACP'
    $adapter = "$backend\node_modules\@agentclientprotocol\codex-acp"
    $bin = "$backend\node_modules\.bin"
    if (!(Test-Path -LiteralPath "$adapter\package.json") -or
        !(Test-Path -LiteralPath "$bin\codex-acp.cmd") -or
        !(Test-Path -LiteralPath "$bin\codex.cmd") -or
        (Get-Content -LiteralPath "$adapter\package.json" -Raw -Encoding UTF8 | ConvertFrom-Json).version -ne '2.14.1') {
        Invoke-CurioTool $npm (@('install', '--prefix', $backend, '@agentclientprotocol/codex-acp@2.14.1') + $flags)
    }
    Invoke-CurioTool "$tools\node\node.exe" @('--check', "$adapter\dist\index.js")
    Invoke-CurioTool "$bin\codex.cmd" @('--version')
    Write-Host 'Ready. Sign in to Codex if needed, then run .\dev.ps1'
} finally {
    Pop-Location
    $env:Path = $oldPath
    $env:UV_PROJECT_ENVIRONMENT = $oldEnvironment
    [Net.ServicePointManager]::SecurityProtocol = $oldTls
}
