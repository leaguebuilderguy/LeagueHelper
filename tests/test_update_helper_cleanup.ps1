$ErrorActionPreference = 'Stop'

$helperPath = Join-Path $PSScriptRoot '..\ui\update_apply.ps1'
. (Resolve-Path -LiteralPath $helperPath).Path

$script:capturedLaunches = @()
function Start-Process {
    param([string]$FilePath, [string[]]$ArgumentList, [string]$WorkingDirectory, [string]$WindowStyle, [string]$ErrorAction)
    $script:capturedLaunches += ,@{ FilePath = $FilePath; ArgumentList = $ArgumentList; WorkingDirectory = $WorkingDirectory; WindowStyle = $WindowStyle }
}

$tempRoot = [System.IO.Path]::GetFullPath([System.IO.Path]::GetTempPath()).TrimEnd([char[]]@([char]92, [char]47))
$safeDir = Join-Path $tempRoot ('leaguehelper-apply-test-' + [Guid]::NewGuid().ToString('N'))
New-Item -ItemType Directory -Path $safeDir -Force | Out-Null
try {
    Start-ApplyHelperDirectoryCleanup -HelperDirectory $safeDir
    if ($script:capturedLaunches.Count -ne 1) { throw 'Expected one cleanup process for a valid updater temp directory.' }
    $launch = $script:capturedLaunches[0]
    if ($launch.WorkingDirectory -ne $tempRoot) { throw 'Cleanup process must run from the temp root.' }
    if ($launch.ArgumentList -notcontains '-EncodedCommand') { throw 'Cleanup process must receive an encoded command.' }
    $outsideParent = Join-Path $tempRoot ('leaguehelper-cleanup-test-' + [Guid]::NewGuid().ToString('N'))
    $unsafeDir = Join-Path $outsideParent 'leaguehelper-apply-unsafe'
    New-Item -ItemType Directory -Path $unsafeDir -Force | Out-Null
    try {
        Start-ApplyHelperDirectoryCleanup -HelperDirectory $unsafeDir
        if ($script:capturedLaunches.Count -ne 1) { throw 'Cleanup must reject matching names outside the temp root.' }
    } finally { Remove-Item -LiteralPath $outsideParent -Recurse -Force -ErrorAction SilentlyContinue }
} finally { Remove-Item -LiteralPath $safeDir -Recurse -Force -ErrorAction SilentlyContinue }

Write-Output 'Updater helper cleanup scheduling tests passed.'
