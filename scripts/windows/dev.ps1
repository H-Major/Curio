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
$runtimeFile = Join-Path $runDir 'dev.runtime.json'
$uv = "$tools\uv\uv.exe"
$node = "$tools\node\node.exe"
foreach ($file in @($uv, $node, "$frontend\node_modules\vite\bin\vite.js", "$backend\.venv\Scripts\python.exe")) {
    if (!(Test-Path -LiteralPath $file -PathType Leaf)) { throw "Missing $file. Run .\scripts\windows\setup.ps1 first." }
}

function Test-PidAlive([object]$procId) {
    if ($null -eq $procId) { return $false }
    try {
        $null = Get-Process -Id ([int]$procId) -ErrorAction Stop
        return $true
    } catch {
        return $false
    }
}

foreach ($statePath in @($runtimeFile, $pidFile)) {
    if (Test-Path -LiteralPath $statePath -PathType Leaf) {
        $existing = $null
        try {
            $existing = Get-Content -LiteralPath $statePath -Raw -Encoding UTF8 | ConvertFrom-Json
        } catch {
            $existing = $null
        }
        $alive = $existing -and ((Test-PidAlive $existing.backend_pid) -or (Test-PidAlive $existing.frontend_pid))
        if ($alive -and $existing.backend_port -and $existing.url) {
            try {
                $null = Invoke-RestMethod -Uri "http://127.0.0.1:$($existing.backend_port)/api/v1/settings" -TimeoutSec 2
                $null = Invoke-WebRequest -UseBasicParsing -Uri $existing.url -TimeoutSec 2
                Write-Host "CurioTree is already running: $($existing.url) (backend port $($existing.backend_port))"
                return
            } catch {
                throw 'Detected an unresponsive CurioTree process. Run .\scripts\windows\stop.ps1 first.'
            }
        }
        if ($alive) {
            throw 'Detected an existing CurioTree process. Run .\scripts\windows\stop.ps1 first.'
        }
        Remove-Item -LiteralPath $runtimeFile, $pidFile -Force -ErrorAction SilentlyContinue
        break
    }
}

$previous = @{}
foreach ($key in 'Path','UV_PROJECT_ENVIRONMENT','CURIOTREE_PROVIDER','CURIOTREE_PORT','CURIOTREE_FRONTEND_PORT','CURIOTREE_STRICT_PORT','CURIOTREE_LAN_ADDRESSES') {
    $previous[$key] = [Environment]::GetEnvironmentVariable($key)
}
$api = $null
$ui = $null
$keepAlive = $false
try {
    $env:Path = "$tools\node;$tools\uv;$env:Path"
    $env:UV_PROJECT_ENVIRONMENT = "$backend\.venv"
    $env:CURIOTREE_PROVIDER = $Provider.ToLowerInvariant()

    $portInfoRaw = & $node "$frontend\dev-server.mjs" --pick-ports
    if ($LASTEXITCODE -ne 0) { throw 'Unable to select free ports or detect network addresses.' }
    $portInfo = $portInfoRaw | ConvertFrom-Json

    $backendPort = [int]$portInfo.backendPort
    $frontendPort = [int]$portInfo.frontendPort
    $appUrl = "http://127.0.0.1:$frontendPort/"
    $env:CURIOTREE_PORT = "$backendPort"
    $env:CURIOTREE_FRONTEND_PORT = "$frontendPort"
    $env:CURIOTREE_LAN_ADDRESSES = ConvertTo-Json -InputObject @($portInfo.addresses) -Compress

    if ($backendPort -ne [int]$portInfo.preferredBackendPort -or $frontendPort -ne [int]$portInfo.preferredFrontendPort) {
        Write-Host "Default ports were busy; switched automatically to backend $backendPort, frontend $frontendPort."
    }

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
            $null = Invoke-RestMethod -Uri "http://127.0.0.1:$backendPort/api/v1/settings" -TimeoutSec 2
            break
        } catch { Start-Sleep -Milliseconds 300 }
    }

    # A first build can take longer than the HTTP readiness window. The server
    # revalidates the result and uses the guarded dev entry if preparation failed.
    & $node "$frontend\dev-server.mjs" --prepare
    if ($LASTEXITCODE -ne 0) { throw 'Frontend preparation was interrupted.' }
    if ($api.HasExited) { throw "Backend exited with code $($api.ExitCode)." }

    [void][IO.Directory]::CreateDirectory($runDir)
    if ($useSilent) {
        $ui = Start-Process -FilePath $node -WorkingDirectory $frontend -WindowStyle Hidden -RedirectStandardOutput $uiOut -RedirectStandardError $uiErr -PassThru -ArgumentList 'dev-server.mjs --prepared'
    } else {
        $ui = Start-Process -FilePath $node -WorkingDirectory $frontend -NoNewWindow -PassThru -ArgumentList 'dev-server.mjs --prepared'
    }

    $uiDeadline = [DateTime]::UtcNow.AddMinutes(1)
    while ($true) {
        if ($ui.HasExited) { throw "Frontend exited with code $($ui.ExitCode)." }
        if ([DateTime]::UtcNow -gt $uiDeadline) { throw 'Frontend startup timed out.' }
        try {
            $null = Invoke-WebRequest -UseBasicParsing -Uri $appUrl -TimeoutSec 2
            break
        } catch { Start-Sleep -Milliseconds 300 }
    }

    $stateJson = @{
        backend_pid = $api.Id
        frontend_pid = $ui.Id
        backend_port = $backendPort
        frontend_port = $frontendPort
        url = $appUrl
        provider = $env:CURIOTREE_PROVIDER
    } | ConvertTo-Json
    Set-Content -LiteralPath $runtimeFile -Value $stateJson -Encoding UTF8

    if ($useSilent) {
        Set-Content -LiteralPath $pidFile -Value $stateJson -Encoding UTF8
        $keepAlive = $true
        Write-Host "CurioTree started silently ($Provider): $appUrl"
        Write-Host "Logs: $logDir"
        Write-Host 'Stop: .\scripts\windows\stop.ps1'
        return
    }

    while (!$api.HasExited -and !$ui.HasExited) { Start-Sleep -Milliseconds 400 }
    if ($api.HasExited -and $api.ExitCode -ne 0) { throw "Backend exited with code $($api.ExitCode)." }
    if ($ui.HasExited -and $ui.ExitCode -ne 0) { throw "Frontend exited with code $($ui.ExitCode)." }
} finally {
    if (!$keepAlive) {
        foreach ($process in @($ui, $api)) {
            if ($process -and !$process.HasExited -and !$process.WaitForExit(1500)) {
                & "$env:SystemRoot\System32\taskkill.exe" /PID $process.Id /T /F | Out-Null
            }
        }
        Remove-Item -LiteralPath $runtimeFile -Force -ErrorAction SilentlyContinue
    }
    foreach ($key in $previous.Keys) {
        [Environment]::SetEnvironmentVariable($key, $previous[$key], 'Process')
    }
}
