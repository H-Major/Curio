#requires -Version 5.1
param(
    [ValidateSet('codex', 'fake')]
    [string]$Provider = 'codex',
    [switch]$Silent
)
$ErrorActionPreference = 'Stop'
if (-not $PSBoundParameters.ContainsKey('Provider') -and $env:CURIOTREE_PROVIDER) {
    $candidate = $env:CURIOTREE_PROVIDER.Trim().ToLowerInvariant()
    if ($candidate -notin @('codex', 'fake')) {
        throw "Unsupported CURIOTREE_PROVIDER: $candidate (expected codex or fake)."
    }
    $Provider = $candidate
}
$useSilent = $Silent -or ($env:CURIOTREE_SILENT -in @('1', 'true', 'TRUE', 'yes', 'YES'))

$root = Split-Path -Parent (Split-Path -Parent $PSScriptRoot)
$tools = Join-Path $root '.local\windows'
$backend = Join-Path $root 'app\backend'
$frontend = Join-Path $root 'app\frontend'
$runDir = Join-Path $tools 'run'
$logDir = Join-Path $tools 'logs'
$pidFile = Join-Path $runDir 'dev.pids.json'
$uv = "$tools\uv\uv.exe"
$node = "$tools\node\node.exe"
foreach ($file in @($uv, $node, "$frontend\node_modules\vite\bin\vite.js", "$backend\.venv\Scripts\python.exe")) {
    if (!(Test-Path -LiteralPath $file -PathType Leaf)) { throw "Missing $file. Run .\scripts\windows\setup.ps1 first." }
}
foreach ($port in 8000, 5173) {
    $listener = [Net.Sockets.TcpListener]::new([Net.IPAddress]::Loopback, $port)
    try { $listener.Start() }
    catch { throw "Port $port is unavailable. Stop existing service or run .\scripts\windows\stop.ps1." }
    finally { $listener.Stop() }
}

$previous = @{}
foreach ($key in 'Path','UV_PROJECT_ENVIRONMENT','CURIOTREE_PROVIDER','CURIOTREE_PORT','CURIOTREE_LAN_ADDRESSES') {
    $previous[$key] = [Environment]::GetEnvironmentVariable($key)
}
$api = $null
$ui = $null
$keepAlive = $false
try {
    $env:Path = "$tools\node;$tools\uv;$env:Path;$backend\node_modules\.bin"
    $env:UV_PROJECT_ENVIRONMENT = "$backend\.venv"
    $env:CURIOTREE_PROVIDER = $Provider.ToLowerInvariant()
    $env:CURIOTREE_PORT = '8000'
    $env:CURIOTREE_LAN_ADDRESSES = & $node "$frontend\dev-server.mjs" --addresses
    if ($LASTEXITCODE -ne 0) { throw 'Unable to detect network addresses.' }

    if ($useSilent) {
        [void][IO.Directory]::CreateDirectory($runDir)
        [void][IO.Directory]::CreateDirectory($logDir)
        $apiOut = Join-Path $logDir 'backend.log'
        $apiErr = Join-Path $logDir 'backend.err.log'
        $uiOut = Join-Path $logDir 'frontend.log'
        $uiErr = Join-Path $logDir 'frontend.err.log'

        $api = Start-Process -FilePath $uv -WorkingDirectory $backend -WindowStyle Hidden -RedirectStandardOutput $apiOut -RedirectStandardError $apiErr -PassThru -ArgumentList 'run --no-sync python src/main.py --reload'
    } else {
        Write-Host "Starting CurioTree ($Provider)..."
        $api = Start-Process -FilePath $uv -WorkingDirectory $backend -NoNewWindow -PassThru -ArgumentList 'run --no-sync python src/main.py --reload'
    }

    $deadline = [DateTime]::UtcNow.AddMinutes(3)
    while ($true) {
        if ($api.HasExited) { throw "Backend exited with code $($api.ExitCode)." }
        if ([DateTime]::UtcNow -gt $deadline) { throw 'Backend startup timed out.' }
        try {
            $null = Invoke-RestMethod -Uri 'http://127.0.0.1:8000/api/v1/settings' -TimeoutSec 2
            break
        } catch { Start-Sleep -Milliseconds 300 }
    }

    if ($useSilent) {
        $ui = Start-Process -FilePath $node -WorkingDirectory $frontend -WindowStyle Hidden -RedirectStandardOutput $uiOut -RedirectStandardError $uiErr -PassThru -ArgumentList 'dev-server.mjs'
        $uiDeadline = [DateTime]::UtcNow.AddMinutes(1)
        while ($true) {
            if ($ui.HasExited) { throw "Vite exited with code $($ui.ExitCode)." }
            if ([DateTime]::UtcNow -gt $uiDeadline) { throw 'Frontend startup timed out.' }
            try {
                $null = Invoke-WebRequest -UseBasicParsing -Uri 'http://127.0.0.1:5173/' -TimeoutSec 2
                break
            } catch { Start-Sleep -Milliseconds 300 }
        }
        @{ backend_pid = $api.Id; frontend_pid = $ui.Id; provider = $env:CURIOTREE_PROVIDER } |
            ConvertTo-Json | Set-Content -LiteralPath $pidFile -Encoding UTF8
        $keepAlive = $true
        Write-Host "CurioTree started silently ($Provider): http://127.0.0.1:5173/"
        Write-Host "Logs: $logDir"
        Write-Host 'Stop: .\scripts\windows\stop.ps1'
        return
    }

    $ui = Start-Process -FilePath $node -WorkingDirectory $frontend -NoNewWindow -PassThru -ArgumentList 'dev-server.mjs'
    while (!$api.HasExited -and !$ui.HasExited) { Start-Sleep -Milliseconds 400 }
    if ($api.HasExited -and $api.ExitCode -ne 0) { throw "Backend exited with code $($api.ExitCode)." }
    if ($ui.HasExited -and $ui.ExitCode -ne 0) { throw "Vite exited with code $($ui.ExitCode)." }
} finally {
    if (!$keepAlive) {
        foreach ($process in @($ui, $api)) {
            if ($process -and !$process.HasExited -and !$process.WaitForExit(1500)) {
                & "$env:SystemRoot\System32\taskkill.exe" /PID $process.Id /T /F | Out-Null
            }
        }
    }
    foreach ($key in $previous.Keys) {
        [Environment]::SetEnvironmentVariable($key, $previous[$key], 'Process')
    }
}
