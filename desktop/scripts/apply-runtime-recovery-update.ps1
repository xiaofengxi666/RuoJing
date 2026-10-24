param(
    [string]$InstallDir = (Join-Path $env:LOCALAPPDATA ([string][char]0x82e5 + [char]0x5883)),
    [switch]$Apply
)
$ErrorActionPreference = 'Stop'
$InstallDir = [IO.Path]::GetFullPath($InstallDir)
$package = [IO.Path]::GetFullPath((Join-Path $PSScriptRoot '..\.stage\runtime-recovery-update'))
$manifest = Get-Content -LiteralPath (Join-Path $package 'manifest.json') -Raw -Encoding UTF8 | ConvertFrom-Json
$exe = Join-Path $InstallDir 'ruojing.exe'
if (-not (Test-Path -LiteralPath $exe -PathType Leaf)) { throw 'RuoJing installation not found.' }

function Resolve-Child([string]$Root, [string]$Relative) {
    $resolved = [IO.Path]::GetFullPath((Join-Path $Root $Relative))
    if (-not $resolved.StartsWith($Root.TrimEnd('\') + '\', [StringComparison]::OrdinalIgnoreCase)) {
        throw 'Update path is outside the selected directory.'
    }
    return $resolved
}
function File-Hash([string]$Path) {
    if (Test-Path -LiteralPath $Path -PathType Leaf) { return (Get-FileHash -LiteralPath $Path -Algorithm SHA256).Hash.ToLowerInvariant() }
    return $null
}

# Verify every source and destination before closing the application or writing.
foreach ($entry in $manifest.files) {
    $source = Resolve-Child $package $entry.path
    $target = Resolve-Child $InstallDir $entry.path
    if ((File-Hash $source) -ne $entry.sha256) { throw "Update source changed: $($entry.path)" }
    $current = File-Hash $target
    if ($current -ne $entry.previous_sha256 -and $current -ne $entry.sha256) {
        throw "Installed file differs from the reviewed version: $($entry.path)"
    }
}
$changes = @($manifest.files | Where-Object { (File-Hash (Resolve-Child $InstallDir $_.path)) -ne $_.sha256 })
Write-Output "Verified update: $($changes.Count) changed files; settings and projects are excluded."
if (-not $Apply) { Write-Output 'Check only. Use -Apply after reviewing the update.'; exit 0 }
if (-not $changes.Count) { Write-Output 'Already installed.'; exit 0 }

$dataDir = Join-Path $env:APPDATA ([string][char]0x82e5 + [char]0x5883)
$runs = @(Get-ChildItem -Path (Join-Path $dataDir 'projects\*\runs\*.json') -File -ErrorAction SilentlyContinue)
foreach ($file in $runs) {
    $run = Get-Content -LiteralPath $file.FullName -Raw -Encoding UTF8 | ConvertFrom-Json
    if ($run.status -in @('queued', 'planning', 'running', 'awaiting_approval')) {
        throw "An active run exists ($($file.BaseName)); finish or pause it before updating."
    }
}
$apps = @(Get-Process -Name ruojing -ErrorAction SilentlyContinue | Where-Object { $_.Path -eq $exe })
$restart = $apps.Count -gt 0
$backup = Resolve-Child $InstallDir ('runtime-update-backups\' + (Get-Date -Format 'yyyyMMdd-HHmmss') + '-' + [guid]::NewGuid().ToString('N').Substring(0, 8))
$applied = [Collections.Generic.List[object]]::new()
try {
    foreach ($app in $apps) {
        if (-not $app.CloseMainWindow()) { throw 'Close RuoJing normally, then apply the update again.' }
        if (-not $app.WaitForExit(15000)) { throw 'RuoJing has not exited. No installation files were changed.' }
    }
    $python = Join-Path $InstallDir 'python\python.exe'
    if (@(Get-Process -Name python -ErrorAction SilentlyContinue | Where-Object { $_.Path -eq $python }).Count) {
        throw 'The bundled core is still running. Wait for it to exit before updating.'
    }
    foreach ($entry in $changes) {
        $target = Resolve-Child $InstallDir $entry.path
        $saved = Resolve-Child $backup $entry.path
        $existed = Test-Path -LiteralPath $target -PathType Leaf
        if ($existed) {
            New-Item -ItemType Directory -Path (Split-Path -Parent $saved) -Force | Out-Null
            Copy-Item -LiteralPath $target -Destination $saved
        }
        $applied.Add([pscustomobject]@{ path = $entry.path; existed = $existed })
        New-Item -ItemType Directory -Path (Split-Path -Parent $target) -Force | Out-Null
        Copy-Item -LiteralPath (Resolve-Child $package $entry.path) -Destination $target -Force
        if ((File-Hash $target) -ne $entry.sha256) { throw "Installed hash mismatch: $($entry.path)" }
    }
    New-Item -ItemType Directory -Path $backup -Force | Out-Null
    $applied | ConvertTo-Json | Set-Content -LiteralPath (Join-Path $backup 'files.json') -Encoding UTF8
    Write-Output "Update applied and verified. Backup: $backup"
} catch {
    foreach ($entry in $applied) {
        $target = Resolve-Child $InstallDir $entry.path
        if ($entry.existed) { Copy-Item -LiteralPath (Resolve-Child $backup $entry.path) -Destination $target -Force }
        elseif (Test-Path -LiteralPath $target -PathType Leaf) { Remove-Item -LiteralPath $target }
    }
    throw
} finally {
    if ($restart -and -not @(Get-Process -Name ruojing -ErrorAction SilentlyContinue | Where-Object { $_.Path -eq $exe }).Count) {
        Start-Process -FilePath $exe -WorkingDirectory $InstallDir -WindowStyle Hidden | Out-Null
    }
}
