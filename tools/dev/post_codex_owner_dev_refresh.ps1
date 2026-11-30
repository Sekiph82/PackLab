[CmdletBinding()]
param([switch]$AllowPublishedCommit)

$ErrorActionPreference = 'Stop'
$root = (Split-Path -Parent (Split-Path -Parent $PSScriptRoot))
if ($AllowPublishedCommit) {
    & git -C $root fetch origin main
    if ($LASTEXITCODE -ne 0) { throw 'Could not refresh origin/main before owner runtime deployment.' }
    $localSha = (& git -C $root rev-parse HEAD).Trim()
    $remoteSha = (& git -C $root rev-parse origin/main).Trim()
    if ($localSha -ne $remoteSha) { throw 'Local HEAD does not equal fetched origin/main.' }
}
$sha = (& git -C $root rev-parse HEAD).Trim()
if ($LASTEXITCODE -ne 0 -or $sha -notmatch '^[0-9a-f]{40}$') { throw 'Could not resolve exact published source HEAD.' }
$ownerRoot = Join-Path ([Environment]::GetFolderPath('DesktopDirectory')) 'PackLab\OwnerDev'
# The launcher is rebuilt for the new runtime and only works once 'current' points at it, and
# 'current' cannot be replaced while PackLab runs. Checking only at the end left a new launcher
# with the old 'current' (Studio refused to start), so refuse up front, and again right before
# the launcher is replaced (the runtime build in between takes minutes).
function Test-PackLabRunning {
    $studio = @(Get-Process -ErrorAction SilentlyContinue | Where-Object { $_.ProcessName -like 'python*' -and $_.MainWindowTitle -like 'PackLab Studio*' })
    $prefix = (Join-Path $ownerRoot 'current') + '\'
    $usingCurrent = @(Get-CimInstance Win32_Process -ErrorAction SilentlyContinue | Where-Object { $_.CommandLine -and $_.CommandLine.IndexOf($prefix, [StringComparison]::OrdinalIgnoreCase) -ge 0 })
    return ($studio.Count -gt 0 -or $usingCurrent.Count -gt 0)
}
if (Test-PackLabRunning) { throw 'PackLab is running: close PackLab first. Nothing was changed.' }
# PL-0444: stage pinned COLMAP/OpenMVS into OwnerDev\engines (shared by every runtime
# release; Studio resolves it as source "bundled"). Archives are cached outside Git and
# sha256-verified; a failure only leaves engines unresolved, Studio still deploys.
$engineCache = Join-Path $env:LOCALAPPDATA 'PackLab\engine-bundle-cache'
Push-Location -LiteralPath $root
try { & uv run --locked python -m tools.packaging.engine_bundle --cache $engineCache --dest (Join-Path $ownerRoot 'engines') }
finally { Pop-Location }
if ($LASTEXITCODE -ne 0) { Write-Warning 'Engine bundle staging failed; PackLab Studio will report COLMAP/OpenMVS as missing.' }
$deployArgs = @{ RepositoryRoot = $root; OwnerRoot = $ownerRoot }
if ($AllowPublishedCommit) { $deployArgs.AllowPublishedCommit = $true }
$runtimeOutput = @(& (Join-Path $PSScriptRoot 'update_owner_dev_runtime.ps1') @deployArgs)
if ($LASTEXITCODE -ne 0) { throw 'Owner runtime deployment failed.' }
$runtimeLine = $runtimeOutput | Where-Object { $_ -match '^OWNER_DEV_RUNTIME_READY ' } | Select-Object -Last 1
if (-not $runtimeLine) { throw 'Owner runtime release identity is missing.' }
$runtimeFields = ([string]$runtimeLine) -split '\s+', 4
if ($runtimeFields.Count -ne 4 -or $runtimeFields[0] -ne 'OWNER_DEV_RUNTIME_READY') { throw 'Owner runtime release identity is malformed.' }
$runtimeSha = $runtimeFields[1]
$runtimeId = $runtimeFields[2]
if ($runtimeSha -notmatch '^[0-9a-f]{40}$' -or $runtimeId -notmatch ('^' + [regex]::Escape($runtimeSha) + '-[0-9a-f]{32}$')) { throw 'Owner runtime release identity is invalid.' }
if ($runtimeSha -ne $sha) { throw 'Owner runtime release differs from source HEAD.' }
if (Test-PackLabRunning) { throw 'PackLab was opened during the refresh: close PackLab and run the refresh again. The installed launcher was not changed.' }
& (Join-Path $PSScriptRoot 'build_owner_packlab_exe.ps1') -RepositoryRoot $root -OwnerRoot $ownerRoot -SourceCommit $sha -RuntimeId $runtimeId
$halfDone = ' The launcher is already updated but OwnerDev\current is not: PackLab will not start until you close PackLab and run the refresh again.'
if ($LASTEXITCODE -ne 0) { throw ('Native owner launcher build/deployment failed.' + $halfDone) }
$refreshOutput = & (Join-Path $PSScriptRoot 'refresh_owner_packlab_shortcuts.ps1') -OwnerRoot $ownerRoot -RuntimeId $runtimeId
if ($LASTEXITCODE -ne 0) { throw ('Desktop EXE deployment or Start Menu refresh failed.' + $halfDone) }
$currentOutput = & (Join-Path $PSScriptRoot 'update_owner_dev_current_runtime.ps1') -OwnerRoot $ownerRoot -RuntimeId $runtimeId
if ($LASTEXITCODE -ne 0 -or (@($currentOutput) -join "`n") -notmatch ('OWNER_DEV_CURRENT_READY ' + [regex]::Escape($sha) + ' ' + [regex]::Escape($runtimeId) + ' ')) { throw ('Compatibility current junction refresh failed.' + $halfDone) }
$manifestPath = Join-Path (Join-Path $ownerRoot 'releases') (Join-Path $runtimeId 'owner-dev-runtime.json')
$manifest = Get-Content -LiteralPath $manifestPath -Raw | ConvertFrom-Json
$expectedSha = (& git -C $root rev-parse HEAD).Trim()
if ($manifest.source_commit -ne $expectedSha -or $manifest.runtime_id -ne $runtimeId -or $manifest.uv_lock_sha256 -notmatch '^[0-9a-f]{64}$') { throw 'Runtime/source/dependency-lock identity differs from refreshed source HEAD.' }
if ((@($refreshOutput) -join "`n") -notmatch ('OWNER_DEV_EXE_READY ' + [regex]::Escape($expectedSha) + ' ' + [regex]::Escape($runtimeId) + ' ')) { throw 'Native Desktop owner readiness proof is missing.' }
Write-Output $refreshOutput
Write-Output $currentOutput
