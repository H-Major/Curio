#requires -Version 5.1
# Windows PowerShell 5.1 / PowerShell 7. All bootstrap tools stay in the checkout.
param(
    [switch]$ChinaMirror
)
$ErrorActionPreference = 'Stop'
$useCn = $ChinaMirror -or ($env:CURIO_CN_MIRROR -in @('1', 'true', 'TRUE', 'yes', 'YES'))
$root = Split-Path -Parent (Split-Path -Parent $PSScriptRoot)
$tools = Join-Path $root '.local\windows'
$backend = Join-Path $root 'app\backend'
$frontend = Join-Path $root 'app\frontend'
$arch = if ($env:PROCESSOR_ARCHITEW6432) { $env:PROCESSOR_ARCHITEW6432 } else { $env:PROCESSOR_ARCHITECTURE }
switch ($arch) {
    'AMD64' {
        $uvArch = 'x86_64'
        $uvHash = 'acd56d3aa1f34368c52f7f5d3230abdf3e17f43247c396c0096821f5219b5c6c'
    }
    'ARM64' {
        $uvArch = 'aarch64'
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
        if (Test-Path -LiteralPath $target) {
            # An interrupted install may leave uvw.exe or uvx.exe behind.
            # Publish only the missing verified executable, never overwrite
            # a concurrent install or move/delete unrelated files.
            $entry = Get-Item -LiteralPath $target -Force
            if (!$entry.PSIsContainer -or ($entry.Attributes -band [IO.FileAttributes]::ReparsePoint)) {
                throw "Expected a local directory for $Name."
            }
            [IO.File]::Move($exe.FullName, (Join-Path $target $Binary))
        } else {
            [IO.Directory]::Move($exe.DirectoryName, $target)
        }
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

    $nodeArgs = @('run', '--no-project', '--python', '3.12', 'python', 'app/backend/src/node_runtime.py')
    if ($useCn) { $nodeArgs += '--cn' }
    Invoke-CurioTool "$tools\uv\uv.exe" $nodeArgs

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

    # Source archives have no Git objects. Record their trusted install-time bytes.
    if (!(Test-Path -LiteralPath "$root\.git") -and !(Test-Path -LiteralPath "$backend\components\windows")) {
        $sources = @{}
        foreach ($name in 'AppContainer.cs', 'LocalModel.cs') {
            $sources[$name] = (Get-FileHash -LiteralPath "$backend\src\sandbox\$name" -Algorithm SHA256).Hash.ToLowerInvariant()
        }
        $sources | ConvertTo-Json | Set-Content -LiteralPath "$tools\sandbox-sources.json" -Encoding ASCII
    }

    Write-Host '[3/4] Installing frontend dependencies and checking Vite'
    Write-Host '  -> Running pnpm install...'
    Invoke-CurioTool $pnpm (@('--dir', $frontend, 'install', '--frozen-lockfile') + $pnpmFlags)
    Invoke-CurioTool "$tools\node\node.exe" @("$frontend\node_modules\vite\bin\vite.js", '--version')

    Write-Host '[4/4] Checking all bundled Harness catalogs offline. No program discovery or installation.'
    Push-Location -LiteralPath $backend
    try {
        Invoke-CurioTool "$tools\uv\uv.exe" @('run', '--no-sync', 'python', 'src\prepare_harnesses.py')
    } catch {
        Write-Warning 'Catalog check failed. You can still start Curio. Check your clock and release, then review the catalog in administrator settings.'
    } finally {
        Pop-Location
    }
    Write-Host 'Preparing optional Curio desktop and per-user shortcuts...'
    $desktopArgs = @('run', '--no-sync', 'python', '-I', "$root\app\desktop\install.py")
    if ($useCn) { $desktopArgs += '--mirror' }
    Push-Location -LiteralPath $backend
    try {
        Invoke-CurioTool "$tools\uv\uv.exe" $desktopArgs
    } catch {
        Write-Warning 'Desktop setup was skipped. Browser access remains available.'
    } finally { Pop-Location }
    Write-Host 'Environment ready. Run .\scripts\windows\dev.ps1 in a terminal to claim the administrator account. The launcher manages localhost HTTPS automatically unless configured manually. See app/backend/README.md.'
} finally {
    Pop-Location
    $env:Path = $oldPath
    $env:UV_PROJECT_ENVIRONMENT = $oldEnvironment
    $env:UV_DEFAULT_INDEX = $oldDefaultIndex
    $env:UV_PYTHON_INSTALL_MIRROR = $oldPythonMirror
    $env:npm_config_registry = $oldNpmRegistry
    [Net.ServicePointManager]::SecurityProtocol = $oldTls
}
