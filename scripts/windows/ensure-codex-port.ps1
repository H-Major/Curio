#requires -Version 5.1
param(
    [ValidateSet('setup', 'dev')]
    [string]$Stage = 'dev',
    [switch]$Force
)
$ErrorActionPreference = 'Stop'

$root = Split-Path -Parent (Split-Path -Parent $PSScriptRoot)
$runDir = Join-Path $root '.local\windows\run'
$bootMarker = Join-Path $runDir 'win1455.boot'

function Test-Port1455Free {
    try {
        $probe = [Net.Sockets.TcpListener]::new([Net.IPAddress]::Loopback, 1455)
        $probe.Start()
        $probe.Stop()
        return $true
    } catch {
        return $false
    }
}

if (Test-Port1455Free) {
    if ($Stage -eq 'setup') {
        Write-Host '  -> Codex callback port 1455 is free.'
    }
    exit 0
}

if ($env:CURIOTREE_NO_PORT_FIX -in @('1', 'true', 'TRUE', 'yes', 'YES')) {
    exit 0
}

$bootTime = ''
try {
    $bootTime = (Get-CimInstance Win32_OperatingSystem).LastBootUpTime.ToString('o')
} catch {
    $bootTime = ''
}

$dynText = (& netsh int ipv4 show dynamicport tcp 2>$null) -join "`n"
$exclText = (& netsh interface ipv4 show excludedportrange protocol=tcp 2>$null) -join "`n"

$startPort = 0
if ($dynText -match '(?im)^\s*(?:Start Port|启动端口)\s*:\s*(\d+)') {
    $startPort = [int]$Matches[1]
}
$excluded1455 = $false
$rangeText = ''
foreach ($line in ($exclText -split "`r?`n")) {
    if ($line -match '^\s*(\d+)\s+(\d+)') {
        $lo = [int]$Matches[1]
        $hi = [int]$Matches[2]
        if ($lo -le 1455 -and $hi -ge 1455) {
            $excluded1455 = $true
            $rangeText = "$lo-$hi"
            break
        }
    }
}

if (-not $excluded1455 -and ($startPort -eq 0 -or $startPort -ge 49152)) {
    Write-Warning 'Codex OAuth callback port 1455 is currently in use by another process. New Codex logins will fall back to device-code authorization.'
    exit 0
}

$alreadyTried = $false
if (-not $Force -and $bootTime -and (Test-Path -LiteralPath $bootMarker -PathType Leaf)) {
    $prevBoot = (Get-Content -LiteralPath $bootMarker -Raw -Encoding UTF8).Trim()
    if ($prevBoot -eq $bootTime -and $startPort -ge 49152) {
        $alreadyTried = $true
    }
}

if ($alreadyTried) {
    Write-Warning "Windows dynamic port range is already set to $startPort+, but $rangeText remains reserved until Windows reboots. Continuing with device-code fallback if login is needed."
    exit 0
}

Write-Host "Port 1455 is reserved by Windows (start port: $startPort, excluded: $rangeText). Requesting Administrator permission (UAC) to release it..."
try {
    $cmd = 'netsh int ipv4 set dynamicport tcp start=49152 num=16384; netsh int ipv6 set dynamicport tcp start=49152 num=16384; net stop winnat; net start winnat'
    Start-Process -FilePath 'powershell.exe' -Verb RunAs -Wait -ArgumentList @('-NoProfile', '-Command', $cmd)
    if ($bootTime) {
        [void][IO.Directory]::CreateDirectory($runDir)
        Set-Content -LiteralPath $bootMarker -Value $bootTime -Encoding UTF8
    }
    if (Test-Port1455Free) {
        Write-Host '  -> Port 1455 released successfully.'
    } else {
        Write-Warning 'Windows dynamic port range updated to 49152+, but port 1455 remains locked in the current session. Reboot Windows once for it to take full effect.'
    }
} catch {
    Write-Warning 'Administrator elevation was cancelled or failed; continuing with device-code fallback if Codex login is needed.'
}
