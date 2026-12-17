# Release key stays in the current user's Windows certificate store.
[CmdletBinding()]
param(
    [Parameter(Mandatory = $true)]
    [ValidatePattern('^[A-Fa-f0-9]{40}$')]
    [string] $CertificateThumbprint
)
$ErrorActionPreference = 'Stop'
$certificate = Get-Item -LiteralPath "Cert:\CurrentUser\My\$CertificateThumbprint"
if (!$certificate.HasPrivateKey) { throw 'The signing identity needs a private key.' }
$backend = (Resolve-Path "$PSScriptRoot\..\..\app\backend").Path
$dir = Join-Path $backend 'components\windows'
$stage = Join-Path $dir ([System.IO.Path]::GetRandomFileName())
New-Item -ItemType Directory -Force -Path $stage | Out-Null
$compiler = Join-Path $env:SystemRoot 'Microsoft.NET\Framework64\v4.0.30319\csc.exe'
$manifest = @{}
foreach ($name in @('AppContainer', 'LocalModel')) {
    $source = Join-Path $backend "src\sandbox\$name.cs"
    $exe = if ($name -eq 'AppContainer') { 'CurioTreeSandbox.exe' } else { 'LocalModel.exe' }
    $program = Join-Path $stage $exe
    & $compiler /nologo /target:exe /platform:anycpu /optimize+ "/out:$program" $source
    if ($LASTEXITCODE -ne 0) { throw 'Sandbox build failed.' }
    $signed = Set-AuthenticodeSignature -FilePath $program -Certificate $certificate -HashAlgorithm SHA256 -TimestampServer 'http://timestamp.digicert.com'
    if ($signed.Status -ne 'Valid') { throw 'Invalid Authenticode signature.' }
    $manifest[$exe] = @{
        size = (Get-Item -LiteralPath $program).Length
        sha256 = (Get-FileHash -LiteralPath $program -Algorithm SHA256).Hash.ToLowerInvariant()
    }
}
$manifest | ConvertTo-Json | Set-Content -LiteralPath (Join-Path $stage 'manifest.json') -Encoding UTF8
foreach ($file in @('CurioTreeSandbox.exe', 'LocalModel.exe', 'manifest.json')) {
    Move-Item -LiteralPath (Join-Path $stage $file) -Destination $dir -Force
}
Remove-Item -LiteralPath $stage
