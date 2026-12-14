#requires -Version 5.1
param(
    [ValidateSet('codex', 'fake')]
    [string]$Provider = 'codex'
)
$ErrorActionPreference = 'Stop'
$tools = Join-Path $PSScriptRoot '.local\windows'
$backend = Join-Path $PSScriptRoot 'app\backend'
$frontend = Join-Path $PSScriptRoot 'app\frontend'
$uv = "$tools\uv\uv.exe"
$node = "$tools\node\node.exe"
foreach ($file in @($uv, $node, "$frontend\node_modules\vite\bin\vite.js", "$backend\.venv\Scripts\python.exe")) {
    if (!(Test-Path -LiteralPath $file -PathType Leaf)) { throw "Missing $file. Run .\setup.ps1 first." }
}
foreach ($port in 8000, 5173) {
    $listener = [Net.Sockets.TcpListener]::new([Net.IPAddress]::Loopback, $port)
    try { $listener.Start() }
    catch { throw "Port $port is unavailable." }
    finally { $listener.Stop() }
}

$previous = @{}
foreach ($key in 'Path','UV_PROJECT_ENVIRONMENT','CURIOTREE_PROVIDER','CURIOTREE_PORT','VITE_USE_MOCK','VITE_API_BASE_URL') {
    $previous[$key] = [Environment]::GetEnvironmentVariable($key)
}
$api = $null
$ui = $null
try {
    $env:Path = "$tools\node;$tools\uv;$env:Path;$backend\node_modules\.bin"
    $env:UV_PROJECT_ENVIRONMENT = "$backend\.venv"
    $env:CURIOTREE_PROVIDER = $Provider.ToLowerInvariant()
    $env:CURIOTREE_PORT = '8000'
    $env:VITE_USE_MOCK = 'false'
    $env:VITE_API_BASE_URL = 'http://127.0.0.1:5173/api/v1'
    Write-Host "Starting CurioTree ($Provider)..."
    $api = Start-Process -FilePath $uv -WorkingDirectory $backend -NoNewWindow -PassThru -ArgumentList 'run --locked python src/main.py --reload'
    $deadline = [DateTime]::UtcNow.AddMinutes(3)
    while ($true) {
        if ($api.HasExited) { throw "Backend exited with code $($api.ExitCode)." }
        if ([DateTime]::UtcNow -gt $deadline) { throw 'Backend startup timed out.' }
        try {
            $null = Invoke-RestMethod -Uri 'http://127.0.0.1:8000/api/v1/settings' -TimeoutSec 2
            break
        } catch { Start-Sleep -Milliseconds 300 }
    }

    $ui = Start-Process -FilePath $node -WorkingDirectory $frontend -NoNewWindow -PassThru -ArgumentList 'node_modules/vite/bin/vite.js --strictPort'
    Write-Host 'Open http://127.0.0.1:5173 when Vite is ready. Press Ctrl+C to stop both services.'
    while (!$api.HasExited -and !$ui.HasExited) { Start-Sleep -Milliseconds 400 }
    if ($api.HasExited -and $api.ExitCode -ne 0) { throw "Backend exited with code $($api.ExitCode)." }
    if ($ui.HasExited -and $ui.ExitCode -ne 0) { throw "Vite exited with code $($ui.ExitCode)." }
} finally {
    foreach ($process in @($ui, $api)) {
        if ($process -and !$process.HasExited -and !$process.WaitForExit(1500)) {
            & "$env:SystemRoot\System32\taskkill.exe" /PID $process.Id /T /F | Out-Null
        }
    }
    foreach ($key in $previous.Keys) {
        [Environment]::SetEnvironmentVariable($key, $previous[$key], 'Process')
    }
}
