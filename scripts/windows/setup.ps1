#requires -Version 5.1
# Windows PowerShell 5.1 / PowerShell 7. All bootstrap tools stay in the checkout.
param(
    [switch]$ChinaMirror
)
$ErrorActionPreference = 'Stop'
$useCn = $ChinaMirror -or ($env:CURIOTREE_CN_MIRROR -in @('1', 'true', 'TRUE', 'yes', 'YES'))
$root = Split-Path -Parent (Split-Path -Parent $PSScriptRoot)
$tools = Join-Path $root '.local\windows'
$backend = Join-Path $root 'app\backend'
$frontend = Join-Path $root 'app\frontend'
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

function Install-CurioTool($Name, $Binary, [string[]]$Urls, $Digest) {
    $target = Join-Path $tools $Name
    if (Test-Path -LiteralPath (Join-Path $target $Binary) -PathType Leaf) {
        Write-Host "  -> $Name already installed, skipping download."
        return
    }
    $stage = Join-Path $tools ([guid]::NewGuid().ToString())
    [void][IO.Directory]::CreateDirectory($stage)
    try {
        $zip = Join-Path $stage 'download.zip'
        $out = Join-Path $stage 'unpacked'
        $downloaded = $false
        foreach ($url in $Urls) {
            if (Test-Path -LiteralPath $zip) { Remove-Item -LiteralPath $zip -Force }
            Write-Host "  -> Downloading $Name from $url..."
            try {
                Invoke-WebRequest -UseBasicParsing -Uri $url -OutFile $zip
                Write-Host "  -> Verifying $Name SHA-256..."
                if ((Get-FileHash -LiteralPath $zip -Algorithm SHA256).Hash -eq $Digest) {
                    $downloaded = $true
                    break
                }
                Write-Warning "  -> SHA-256 mismatch from $url, trying next source..."
            } catch {
                Write-Warning "  -> Download failed from $url ($($_.Exception.Message)), trying next source..."
            }
        }
        if (!$downloaded) { throw "Unable to download and verify $Name." }
        Write-Host "  -> Extracting $Name to $target..."
        Expand-Archive -LiteralPath $zip -DestinationPath $out
        $exe = Get-ChildItem -LiteralPath $out -Filter $Binary -File -Recurse | Select-Object -First 1
        if (!$exe) { throw "Missing $Binary in download." }
        [IO.Directory]::Move($exe.DirectoryName, $target)
    } finally {
        if (Test-Path -LiteralPath $stage) { [IO.Directory]::Delete($stage, $true) }
    }
}

function Invoke-CurioTool($Executable, [string[]]$Arguments) {
    & $Executable @Arguments
    if ($LASTEXITCODE -ne 0) { throw "$Executable exited with code $LASTEXITCODE." }
}

$oldPath = $env:Path
$oldEnvironment = $env:UV_PROJECT_ENVIRONMENT
$oldDefaultIndex = $env:UV_DEFAULT_INDEX
$oldPythonMirror = $env:UV_PYTHON_INSTALL_MIRROR
$oldNpmRegistry = $env:npm_config_registry
$oldTls = [Net.ServicePointManager]::SecurityProtocol
Push-Location -LiteralPath $root
try {
    [Net.ServicePointManager]::SecurityProtocol = $oldTls -bor [Net.SecurityProtocolType]::Tls12
    if ($useCn) {
        Write-Host 'Using China mirror sources for faster setup...'
        if (-not $env:UV_DEFAULT_INDEX) { $env:UV_DEFAULT_INDEX = 'https://mirrors.aliyun.com/pypi/simple/' }
        if (-not $env:UV_PYTHON_INSTALL_MIRROR) { $env:UV_PYTHON_INSTALL_MIRROR = 'https://mirrors.nju.edu.cn/github-release/astral-sh/python-build-standalone' }
        if (-not $env:npm_config_registry) { $env:npm_config_registry = 'https://registry.npmmirror.com' }
    }

    Write-Host "[0/4] Platform check passed: Windows $arch"
    Write-Host '[1/4] Preparing local tools (uv / Node.js / pnpm)'
    $uvOfficial = "https://github.com/astral-sh/uv/releases/download/0.13.15/uv-$uvArch-pc-windows-msvc.zip"
    $uvUrls = if ($useCn) { @("https://gh-proxy.org/$uvOfficial", $uvOfficial) } else { @($uvOfficial) }
    Install-CurioTool 'uv' 'uv.exe' $uvUrls $uvHash

    $nodeOfficial = "https://nodejs.org/dist/v22.22.2/node-v22.22.2-win-$nodeArch.zip"
    $nodeUrls = if ($useCn) {
        @("https://registry.npmmirror.com/-/binary/node/v22.22.2/node-v22.22.2-win-$nodeArch.zip", $nodeOfficial)
    } else {
        @($nodeOfficial)
    }
    Install-CurioTool 'node' 'node.exe' $nodeUrls $nodeHash

    $env:Path = "$tools\node;$tools\uv;$oldPath"
    $env:UV_PROJECT_ENVIRONMENT = "$backend\.venv"
    $npm = "$tools\node\npm.cmd"
    $pnpm = "$tools\pnpm\node_modules\.bin\pnpm.cmd"
    $spec = (Get-Content -LiteralPath "$frontend\package.json" -Raw -Encoding UTF8 | ConvertFrom-Json).packageManager
    if ($spec -notmatch '^pnpm@[0-9]+\.[0-9]+\.[0-9]+$') { throw 'Expected a pinned pnpm version.' }
    $flags = @('--no-save', '--no-package-lock', '--no-audit', '--no-fund')
    $pnpmFlags = @()
    if ($env:npm_config_registry) {
        $flags += "--registry=$($env:npm_config_registry)"
        $pnpmFlags += "--registry=$($env:npm_config_registry)"
    }
    if (!(Test-Path -LiteralPath $pnpm) -or "pnpm@$(& $pnpm --version)" -ne $spec) {
        Write-Host "  -> Installing $spec..."
        Invoke-CurioTool $npm (@('install', '--prefix', "$tools\pnpm", $spec) + $flags)
    } else {
        Write-Host "  -> $spec already installed, skipping."
    }
    Write-Host "  -> Tool versions: $(& "$tools\uv\uv.exe" --version), node $(& "$tools\node\node.exe" --version), pnpm $(& $pnpm --version)"

    Write-Host '[2/4] Preparing Python 3.12 and checking SQLite'
    Push-Location -LiteralPath $backend
    try {
        if ($useCn) {
            $reqStage = Join-Path $tools ([guid]::NewGuid().ToString())
            [void][IO.Directory]::CreateDirectory($reqStage)
            try {
                $reqFile = Join-Path $reqStage 'requirements.txt'
                Write-Host '  -> Installing managed Python 3.12 and exporting locked requirements...'
                Invoke-CurioTool "$tools\uv\uv.exe" @('python', 'install', '--managed-python', '3.12')
                Invoke-CurioTool "$tools\uv\uv.exe" @('venv', '--allow-existing', '--managed-python', '--python', '3.12', $env:UV_PROJECT_ENVIRONMENT)
                Invoke-CurioTool "$tools\uv\uv.exe" @('export', '-q', '--frozen', '--no-emit-project', '--format', 'requirements.txt', '-o', $reqFile)
                Write-Host "  -> Installing Python wheels with hash verification from $($env:UV_DEFAULT_INDEX)..."
                Invoke-CurioTool "$tools\uv\uv.exe" @('pip', 'install', '--python', $env:UV_PROJECT_ENVIRONMENT, '--require-hashes', '--default-index', $env:UV_DEFAULT_INDEX, '-r', $reqFile)
                Write-Host '  -> Verifying SQLite WAL compatibility...'
                Invoke-CurioTool "$tools\uv\uv.exe" @('run', '--no-sync', 'python', '-c', "import sys,sqlite3; sys.path.insert(0,'src'); from db import guard; guard(); print('  -> Python', sys.version.split()[0], 'SQLite', sqlite3.sqlite_version, 'OK')")
            } finally {
                if (Test-Path -LiteralPath $reqStage) { [IO.Directory]::Delete($reqStage, $true) }
            }
        } else {
            Write-Host '  -> Running uv sync for Python 3.12 and backend packages...'
            Invoke-CurioTool "$tools\uv\uv.exe" @('sync', '--locked', '--managed-python', '--python', '3.12')
            Write-Host '  -> Verifying SQLite WAL compatibility...'
            Invoke-CurioTool "$tools\uv\uv.exe" @('run', '--locked', 'python', '-c', "import sys,sqlite3; sys.path.insert(0,'src'); from db import guard; guard(); print('  -> Python', sys.version.split()[0], 'SQLite', sqlite3.sqlite_version, 'OK')")
        }
    } finally { Pop-Location }

    Write-Host '[3/4] Installing frontend dependencies and checking Vite'
    Write-Host '  -> Running pnpm install...'
    Invoke-CurioTool $pnpm (@('--dir', $frontend, 'install', '--frozen-lockfile') + $pnpmFlags)
    Invoke-CurioTool "$tools\node\node.exe" @("$frontend\node_modules\vite\bin\vite.js", '--version')

    Write-Host '[4/4] Installing and verifying Codex ACP'
    $adapter = "$backend\node_modules\@agentclientprotocol\codex-acp"
    $bin = "$backend\node_modules\.bin"
    if (!(Test-Path -LiteralPath "$adapter\package.json") -or
        !(Test-Path -LiteralPath "$bin\codex-acp.cmd") -or
        !(Test-Path -LiteralPath "$bin\codex.cmd") -or
        (Get-Content -LiteralPath "$adapter\package.json" -Raw -Encoding UTF8 | ConvertFrom-Json).version -ne '2.14.1') {
        Write-Host '  -> Installing @agentclientprotocol/codex-acp@2.14.1...'
        Invoke-CurioTool $npm (@('install', '--prefix', $backend, '@agentclientprotocol/codex-acp@2.14.1') + $flags)
    } else {
        Write-Host '  -> Codex ACP 2.14.1 already installed, skipping.'
    }
    Write-Host '  -> Verifying codex-acp and codex CLI...'
    Invoke-CurioTool "$tools\node\node.exe" @('--check', "$adapter\dist\index.js")
    Invoke-CurioTool "$bin\codex.cmd" @('--version')
    & (Join-Path $PSScriptRoot 'ensure-codex-port.ps1') -Stage setup
    Write-Host 'Ready. Sign in to Codex if needed, then run .\scripts\windows\dev.ps1 or double-click scripts\windows\open-curiotree.vbs.'
} finally {
    Pop-Location
    $env:Path = $oldPath
    $env:UV_PROJECT_ENVIRONMENT = $oldEnvironment
    $env:UV_DEFAULT_INDEX = $oldDefaultIndex
    $env:UV_PYTHON_INSTALL_MIRROR = $oldPythonMirror
    $env:npm_config_registry = $oldNpmRegistry
    [Net.ServicePointManager]::SecurityProtocol = $oldTls
}
