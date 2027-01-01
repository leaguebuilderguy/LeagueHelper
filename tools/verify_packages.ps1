#Requires -Version 5.1
<#
.SYNOPSIS
    Checks the two Windows downloads in dist: the installer EXE and the portable ZIP.
.DESCRIPTION
    Always extracts and runs the portable ZIP. With -TestInstall it also installs the
    latest published release, upgrades it with the new installer through the real update
    helper, and checks that user data survives. -TestInstall changes this Windows
    account's LeagueHelper installation, so it only runs on a CI machine.
#>
[CmdletBinding()]
param([switch]$TestInstall, [string]$Version)
$ErrorActionPreference = 'Stop'
Set-StrictMode -Version Latest

$repoRoot = Split-Path -Parent $PSScriptRoot
$dist = Join-Path $repoRoot 'dist'
# A beta build passes its own version, for example 1.0.7-beta.42.
if (-not $Version) { $Version = (Get-Content -LiteralPath (Join-Path $repoRoot 'VERSION') -Raw).Trim() }
$system32 = Join-Path $env:SystemRoot 'System32'
$work = Join-Path ([IO.Path]::GetTempPath()) 'LeagueHelper package check'
if (Test-Path -LiteralPath $work) { Remove-Item -LiteralPath $work -Recurse -Force }
New-Item -ItemType Directory -Path $work | Out-Null

function Assert-True([bool]$Condition, [string]$Message) {
    if (-not $Condition) {
        # Also shown on the GitHub Actions summary page.
        if ($env:GITHUB_ACTIONS -eq 'true') { Write-Host "::error::Package check failed: $Message" }
        throw "FAILED: $Message"
    }
    Write-Host "ok  $Message"
}

function Test-App([string]$AppDir, [string]$Label, [string]$Port) {
    $exe = Join-Path $AppDir 'LeagueHelper.exe'
    foreach ($file in @('LeagueHelper.exe', '_internal\VERSION', '_internal\AutoCoach.ps1',
            '_internal\Get-LiveGame.ps1', '_internal\ui\overlay.html', '_internal\ui\habits.py', '_internal\knowledge\packs\neeko_jungle.json',
            '_internal\tools\apply_installer_update.ps1', 'workers\gemini_worker\gemini_worker.exe',
            'workers\leaguehelper_packs\leaguehelper_packs.exe', 'Start-Ui.cmd', 'Start-AutoCoach.cmd')) {
        Assert-True (Test-Path -LiteralPath (Join-Path $AppDir $file)) "$Label contains $file"
    }
    foreach ($file in @('_internal\VERSION', 'BUILD_VERSION.txt')) {
        $found = (Get-Content -LiteralPath (Join-Path $AppDir $file) -Raw).Trim()
        Assert-True ($found -eq $version) "$Label $file is $version (found $found)"
    }
    $private = '^(dashboard_token\.txt|gemini_api_key\.dpapi|timeline\.db|(coach|death|alert)_latest\..*|overlay_layout\.json|game_epoch\.json)$'
    $leaks = @(Get-ChildItem -LiteralPath $AppDir -Recurse -File | Where-Object { $_.Name -match $private })
    Assert-True ($leaks.Count -eq 0) "$Label contains no user data or keys"

    $run = Start-Process -FilePath $exe -ArgumentList '--self-test', '--console' -Wait -PassThru
    Assert-True ($run.ExitCode -eq 0) "$Label app self-test"
    $packs = & (Join-Path $AppDir 'workers\leaguehelper_packs\leaguehelper_packs.exe') --champ Neeko --role jungle --prompt
    Assert-True ($LASTEXITCODE -eq 0 -and ($packs -join ' ') -match 'Neeko') "$Label champion-pack worker returns Neeko data"
    # Showing its help proves that the frozen worker and its imports load.
    $usage = (& (Join-Path $AppDir 'workers\gemini_worker\gemini_worker.exe') --help) -join ' '
    Assert-True ($LASTEXITCODE -eq 0 -and $usage -match 'prompt-file') "$Label Gemini worker starts"

    $env:LEAGUEHELPER_DATA_DIR = Join-Path $work "data-$Port"
    $env:LEAGUEHELPER_PORT = $Port
    $server = Start-Process -FilePath $exe -ArgumentList '--server' -PassThru -WindowStyle Hidden
    try {
        $served = $null
        for ($i = 0; $i -lt 60 -and -not $served; $i++) {
            if ($server.HasExited) { break }
            try { $served = Invoke-RestMethod "http://127.0.0.1:$Port/api/version" -TimeoutSec 2 } catch { Start-Sleep -Milliseconds 500 }
        }
        Assert-True ($null -ne $served) "$Label server answers"
        $json = $served | ConvertTo-Json -Compress
        Assert-True ($json -match [regex]::Escape($version)) "$Label server reports $version"
    } finally {
        if (-not $server.HasExited) { & "$system32\taskkill.exe" /PID $server.Id /T /F | Out-Null }
        Remove-Item Env:LEAGUEHELPER_DATA_DIR, Env:LEAGUEHELPER_PORT
    }
}

$portableZip = Join-Path $dist "LeagueHelper-Portable-$version.zip"
Assert-True (Test-Path -LiteralPath $portableZip) "LeagueHelper-Portable-$version.zip exists"
Expand-Archive -LiteralPath $portableZip -DestinationPath $work
$top = @(Get-ChildItem -LiteralPath $work)
Assert-True ($top.Count -eq 1 -and $top[0].Name -eq 'LeagueHelper') 'portable ZIP has one LeagueHelper folder'
$portable = Join-Path $work 'LeagueHelper'
Assert-True (Test-Path -LiteralPath (Join-Path $portable 'PORTABLE.txt')) 'portable copy is marked as portable'
Test-App $portable 'portable' '17781'

if (-not $TestInstall) { Write-Host 'Installer not tested (-TestInstall runs on CI only).'; return }
if ($env:GITHUB_ACTIONS -ne 'true') { throw '-TestInstall replaces the LeagueHelper installation and only runs on CI.' }

$setup = Join-Path $dist "LeagueHelper-Setup-$version.exe"
Assert-True (Test-Path -LiteralPath $setup) "LeagueHelper-Setup-$version.exe exists"
$limitLine = Select-String -LiteralPath (Join-Path $repoRoot 'tools\installer_updater.py') -Pattern '^MAX_INSTALLER_BYTES = (\d+) \* 1024 \* 1024'
$limit = [int64]$limitLine.Matches[0].Groups[1].Value * 1MB
Assert-True ((Get-Item -LiteralPath $setup).Length -lt $limit) 'installer is below the updater download limit'

$app = Join-Path $env:LOCALAPPDATA 'Programs\LeagueHelper'
$data = Join-Path $env:LOCALAPPDATA 'LeagueHelper'
$release = Invoke-RestMethod 'https://api.github.com/repos/leaguebuilderguy/LeagueHelper/releases/latest' -Headers @{ Authorization = "Bearer $env:GITHUB_TOKEN" }
$asset = $release.assets | Where-Object { $_.name -like 'LeagueHelper-Setup-*.exe' } | Select-Object -First 1
$oldSetup = Join-Path $work $asset.name
Invoke-WebRequest -Uri $asset.browser_download_url -OutFile $oldSetup -UseBasicParsing
$old = Start-Process -FilePath $oldSetup -ArgumentList '/SILENT', '/SUPPRESSMSGBOXES', '/NORESTART' -Wait -PassThru
Assert-True ($old.ExitCode -eq 0) "published $($asset.name) installs"

New-Item -ItemType Directory -Force -Path (Join-Path $data 'logs') | Out-Null
$userFiles = @('build_intent.txt', 'coach_modes.json', 'gemini_api_key.dpapi', 'timeline.db', 'overlay_layout.json')
foreach ($name in $userFiles) { Set-Content -LiteralPath (Join-Path $data $name) -Value "user data $name" }
function Get-UserDataHash { @($userFiles | ForEach-Object { (Get-FileHash -LiteralPath (Join-Path $data $_)).Hash }) -join ',' }
$before = Get-UserDataHash

# The published release's own helper, with the arguments its updater passes after
# verifying a download. The restarted app uses other ports and data so that it cannot
# touch the sample files checked below.
$env:LEAGUEHELPER_DATA_DIR = Join-Path $work 'data-restart'
$env:LEAGUEHELPER_PORT = '17783'
$ended = Start-Process -FilePath "$system32\cmd.exe" -ArgumentList '/c', 'exit' -PassThru -Wait
$helper = Start-Process -FilePath "$system32\WindowsPowerShell\v1.0\powershell.exe" -PassThru -ArgumentList @(
    '-NoProfile', '-ExecutionPolicy', 'Bypass', '-File', "`"$app\_internal\tools\apply_installer_update.ps1`"",
    '-ParentProcessId', $ended.Id, '-InstallerPath', "`"$setup`"", '-AppPath', "`"$app\LeagueHelper.exe`"")
$null = $helper.Handle  # keeps ExitCode available after the process ends
$finished = $helper.WaitForExit(180000)
Assert-True ($finished -and $helper.ExitCode -eq 0) 'update helper of the published release runs the new installer'
Assert-True ((Get-Content -LiteralPath (Join-Path $data 'logs\update.log') -Raw) -match 'Installer completed successfully') 'update log reports success'
Start-Sleep -Seconds 5
$running = @(Get-Process -Name LeagueHelper -ErrorAction SilentlyContinue | Where-Object { $_.Path -eq "$app\LeagueHelper.exe" })
Assert-True ($running.Count -gt 0) 'update helper restarts LeagueHelper'
foreach ($process in $running) { Stop-Process -Id $process.Id -Force -ErrorAction SilentlyContinue }
Start-Sleep -Seconds 2
Remove-Item Env:LEAGUEHELPER_DATA_DIR, Env:LEAGUEHELPER_PORT

Assert-True ($before -eq (Get-UserDataHash)) 'settings, key, history and overlay layout are unchanged by the upgrade'
$entries = @(Get-ChildItem 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Uninstall' | ForEach-Object { Get-ItemProperty $_.PSPath } |
    Where-Object { $_.PSObject.Properties['DisplayName'] -and $_.DisplayName -like 'LeagueHelper*' })
Assert-True ($entries.Count -eq 1 -and $entries[0].DisplayVersion -eq $version) "Windows lists one LeagueHelper, version $version"
Assert-True (-not (Test-Path -LiteralPath (Join-Path $app 'PORTABLE.txt'))) 'installed copy is not marked as portable'
Test-App $app 'installed' '17782'
Write-Host 'All package checks passed.'
$global:LASTEXITCODE = 0
