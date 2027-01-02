param(
    [int]$TickSeconds = 60,
    [int]$IdleSeconds = 20,
    [int]$PollSeconds = 5,
    [int]$TickTimeoutSeconds = 180,
    [int]$DeathTimeoutSeconds = 90,
    [int]$PlanTimeoutSeconds = 60,
    [int]$MaxInferencesPerGame = 40,
    [int]$MinSecondsBetweenInferences = 15,
    [int]$MaxSourceAgeSeconds = 90,
    [int]$NoGameEndSeconds = 300,
    [int]$MaxCommandLineChars = 28000,
    [int]$MaxGameStartAttempts = 50,
    [string]$TimelineUrl = 'http://127.0.0.1:7777/api/events',
    [int]$UpdateCheckHours = 6,
    [switch]$NoUpdateCheck
)

if ($PollSeconds -lt 1) { $PollSeconds = 5 }
if ($IdleSeconds -lt 1) { $IdleSeconds = 20 }
if ($TickSeconds -lt 1) { $TickSeconds = 60 }
if ($TickTimeoutSeconds -lt 5) { $TickTimeoutSeconds = 180 }
if ($DeathTimeoutSeconds -lt 5) { $DeathTimeoutSeconds = 90 }
if ($PlanTimeoutSeconds -lt 5) { $PlanTimeoutSeconds = 60 }
if ($MaxInferencesPerGame -lt 1) { $MaxInferencesPerGame = 40 }
if ($MinSecondsBetweenInferences -lt 0) { $MinSecondsBetweenInferences = 15 }
if ($MaxSourceAgeSeconds -lt 10) { $MaxSourceAgeSeconds = 90 }
if ($NoGameEndSeconds -lt 30) { $NoGameEndSeconds = 300 }
if ($MaxCommandLineChars -lt 2000) { $MaxCommandLineChars = 28000 }
if ($MaxGameStartAttempts -lt 1) { $MaxGameStartAttempts = 50 }
if ($UpdateCheckHours -lt 1) { $UpdateCheckHours = 6 }

$ErrorActionPreference = 'Continue'
$script:dir = $PSScriptRoot
if ($env:LEAGUEHELPER_DATA_DIR) {
    $script:dataDir = [System.IO.Path]::GetFullPath($env:LEAGUEHELPER_DATA_DIR)
} elseif ($env:LOCALAPPDATA) {
    $script:dataDir = Join-Path $env:LOCALAPPDATA 'LeagueHelper'
} else {
    $script:dataDir = Join-Path $HOME '.local\share\leaguehelper'
}
New-Item -ItemType Directory -Force -Path $script:dataDir | Out-Null
$env:LEAGUEHELPER_DATA_DIR = $script:dataDir
foreach ($configName in @('build_intent.txt', 'coach_modes.json')) {
    $sourceConfig = Join-Path $script:dir $configName
    $targetConfig = Join-Path $script:dataDir $configName
    if ((Test-Path -LiteralPath $sourceConfig) -and -not (Test-Path -LiteralPath $targetConfig)) {
        Copy-Item -LiteralPath $sourceConfig -Destination $targetConfig -ErrorAction SilentlyContinue
    }
}
$script:RunId = ([guid]::NewGuid().ToString('N')).Substring(0, 8)
$script:liveTmp = Join-Path $env:TEMP ("lol_autocoach_" + $script:RunId + "_live.json")
$script:scriptOut = Join-Path $env:TEMP ("lol_autocoach_" + $script:RunId + "_livetext.txt")
$script:tickOut = Join-Path $env:TEMP ("lol_autocoach_" + $script:RunId + "_tick.txt")
$script:tickErr = Join-Path $env:TEMP ("lol_autocoach_" + $script:RunId + "_tick.err")
$script:deathOut = Join-Path $env:TEMP ("lol_autocoach_" + $script:RunId + "_death.txt")
$script:deathErr = Join-Path $env:TEMP ("lol_autocoach_" + $script:RunId + "_death.err")
$script:planOut = Join-Path $env:TEMP ("lol_autocoach_" + $script:RunId + "_plan.txt")
$script:planErr = Join-Path $env:TEMP ("lol_autocoach_" + $script:RunId + "_plan.err")
$script:planMeta = Join-Path $script:dataDir 'plan_latest.json'
$script:coachFile = Join-Path $script:dataDir 'coach_latest.txt'
$script:coachMeta = Join-Path $script:dataDir 'coach_latest.json'
$script:alertMeta = Join-Path $script:dataDir 'alert_latest.json'
$script:deathFile = Join-Path $script:dataDir 'death_latest.txt'
$script:deathMeta = Join-Path $script:dataDir 'death_latest.json'
$script:apiBase = ($TimelineUrl -replace '/api/events/?$', '')
if ($script:apiBase -match '^(https?://[^/]+)') { $script:apiBase = $matches[1] }
if (-not $script:apiBase) { $script:apiBase = 'http://127.0.0.1:7777' }
$script:gameUrl = $script:apiBase + '/api/game'
$script:clock = [System.Diagnostics.Stopwatch]::StartNew()

$ownsMutex = $false
$script:InstanceMutex = $null
try {
    $script:InstanceMutex = New-Object -TypeName System.Threading.Mutex -ArgumentList @($false, 'Local\LeagueHelperAutoCoach')
    try { $ownsMutex = $script:InstanceMutex.WaitOne(0, $false) }
    catch [System.Threading.AbandonedMutexException] { $ownsMutex = $true }
} catch {
    $script:InstanceMutex = $null
    $ownsMutex = $true
}
if (-not $ownsMutex) {
    Write-Host 'Another LeagueHelper AutoCoach instance is already running. Aborting.' -ForegroundColor Red
    exit 1
}

$ocExe = Join-Path $env:USERPROFILE '.opencode\bin\opencode.exe'
if (-not (Test-Path -LiteralPath $ocExe)) { $ocExe = (Get-Command opencode -ErrorAction SilentlyContinue).Source }
$script:coachExe = ''

. (Join-Path $script:dir 'common.ps1')

$script:sessionActive = $false
$script:sessionId = ''
$script:sessionIdSource = 'generated'
$script:sessionChamp = ''
$script:sessionPlayer = ''
$script:sessionMode = ''
$script:sessionMap = ''
$script:lastGameTime = 0.0
$script:processedDeathKeys = @{}
$script:lastDeathT = -1.0
$script:seq = 0
$script:activeDeath = $null
$script:deathRetryAtSec = 0.0
$script:deathState = 'idle'
$script:tickProc = $null
$script:tickWatch = $null
$script:tickSnapshot = $null
$script:deathProc = $null
$script:deathWatch = $null
$script:planProc = $null
$script:planWatch = $null
$script:planRequestId = ''
$script:planAttempts = 0
$script:planText = ''
$script:planLines = @()
$script:planGameTime = 0.0
$script:wasDead = $false
$script:gameResult = ''
$script:roster = @{}
$script:rosterTeam = ''
$script:tickFails = 0
$script:nextTickAtSec = 0.0
$script:coachSessionId = ''
$script:apiFails = 0
$script:apiDownSinceSec = -1.0
$script:disconnected = $false
$script:coverageOpen = $false
$script:coverageStartSec = 0.0
$script:lastGoodPollAtSec = $null
$script:gameStartAcked = $false
$script:gameStartAttempts = 0
$script:gameStartNextTrySec = 0.0
$script:nextSessionProbeSec = 0.0
$script:ts = ''
$script:myName = ''
$script:myGameName = ''
$script:myTagLine = ''
$script:myPosition = ''
$script:snapHistory = New-Object 'System.Collections.Generic.List[object]'
$script:eventHistory = New-Object 'System.Collections.Generic.List[object]'
$script:jungleHistory = New-Object 'System.Collections.Generic.List[object]'
$script:eventKeys = @{}
$script:SnapHistoryLimit = 12
$script:EventHistoryLimit = 24
$script:PreDeathWindowSeconds = 90
$script:PreDeathEventLimit = 6
$script:inferencesThisGame = 0
$script:lastInferenceAtSec = -100000.0
$script:tickRequestId = ''
$script:deathRequestId = ''
$script:lastItemSignature = ''
$script:lastGearSignature = ''
$script:lastObjectiveKey = ''
$script:alertHistory = New-Object 'System.Collections.Generic.List[object]'
$script:AlertHistoryLimit = 20
$script:AlertCooldownSeconds = 300.0
$script:lastAlertLevel = 0
$script:lastAlertAtSec = -100000.0
$script:lastAlertScore = 0.0
$script:lastSampleTime = -100000.0
$script:workerMode = ''
$script:seenEnemyItemKeys = @{}
$script:lastOpponentLevel = 0
$script:fullItems = $null
$script:itemSpike = $null
$script:junglerSeen = $null
$script:completedItemIds = @{}
$script:forceTick = $false
$script:budgetExhausted = $false
$script:nextUpdateCheckSec = 0.0

function Get-ElapsedSeconds {
    return $script:clock.Elapsed.TotalSeconds
}

function Stop-ProcessTree {
    param($Process)
    if (-not $Process) { return }
    $procId = 0
    try { $procId = [int]$Process.Id } catch { return }
    if ($procId -le 0) { return }
    try {
        if (-not $Process.HasExited) {
            $null = & taskkill.exe /PID $procId /T /F 2>$null
        }
    } catch { }
    try {
        if (-not $Process.HasExited) { Stop-Process -Id $procId -Force -ErrorAction SilentlyContinue }
    } catch { }
}

function Get-UpdateCheckStatePath {
    $base = $env:TEMP
    if (-not $base) { $base = $script:dir }
    if (-not $base) { $base = [System.IO.Path]::GetTempPath() }
    return (Join-Path $base 'leaguehelper_update_check_state.json')
}

function Test-LeagueHelperUpdate {
    # Best-effort, non-blocking update check. Never applies anything, never runs
    # during a live game, ignores every error, and throttles itself via a small
    # state file. Errors must never affect the coaching loop.
    param([switch]$Force)
    if ($NoUpdateCheck) { return }
    if ($script:sessionActive) { return }
    $nowUtc = (Get-Date).ToUniversalTime()
    $statePath = Get-UpdateCheckStatePath
    $lastCheck = $null
    $lastAttempt = $null
    try {
        if (Test-Path -LiteralPath $statePath) {
            $raw = Get-Content -LiteralPath $statePath -Raw -Encoding UTF8
            if ($raw) {
                $parsed = $raw | ConvertFrom-Json
                if ($parsed -and $parsed.lastCheckUtc) {
                    $lastCheck = [datetime]::Parse("$($parsed.lastCheckUtc)").ToUniversalTime()
                }
                if ($parsed -and $parsed.lastAttemptUtc) {
                    $lastAttempt = [datetime]::Parse("$($parsed.lastAttemptUtc)").ToUniversalTime()
                }
            }
        }
    } catch { $lastCheck = $null; $lastAttempt = $null }
    if (-not $Force) {
        if ($lastCheck -and ((($nowUtc) - $lastCheck).TotalHours -lt $UpdateCheckHours)) { return }
        if ($lastAttempt -and ((($nowUtc) - $lastAttempt).TotalMinutes -lt 15)) { return }
    }
    $stamp = Get-Date -Format 'HH:mm:ss'
    $ok = $false
    try {
        $body = @{ force = $false } | ConvertTo-Json -Compress
        $res = Invoke-RestMethod -Uri 'http://127.0.0.1:7777/api/update/check' -Method Post -ContentType 'application/json' -Body $body -TimeoutSec 3 -ErrorAction Stop
        $ok = $true
        if ($res -and $res.ok -and ("$($res.status)" -eq 'update_available')) {
            Write-Host "[$stamp] Update available: $($res.current) -> $($res.latest). Open the dashboard Setup tab to install." -ForegroundColor Yellow
        }
    } catch { $ok = $false }
    try {
        $state = [ordered]@{ lastAttemptUtc = $nowUtc.ToString('o'); source = 'autocoach'; hours = $UpdateCheckHours }
        if ($ok) {
            $state['lastCheckUtc'] = $nowUtc.ToString('o')
        } elseif ($lastCheck) {
            $state['lastCheckUtc'] = $lastCheck.ToString('o')
        }
        Set-Content -LiteralPath $statePath -Value ($state | ConvertTo-Json -Compress) -Encoding Ascii -ErrorAction SilentlyContinue
    } catch { }
}

# Same order as ui/debugmode.py: environment, debug.json, then the default.
$script:debugLog = $true
$debugValue = "$env:LEAGUEHELPER_DEBUG".Trim()
if ($debugValue -match '^(0|false|off|no)$') {
    $script:debugLog = $false
} elseif ($debugValue -notmatch '^(1|true|on|yes)$') {
    try {
        $debugConfig = Get-Content -LiteralPath (Join-Path $script:dataDir 'debug.json') -Raw -ErrorAction Stop | ConvertFrom-Json
        if ($debugConfig.debug -is [bool]) { $script:debugLog = $debugConfig.debug }
    } catch { }
}

function Write-DebugLog {
    param([string]$Message)
    if ($script:debugLog) { Write-Host ("[{0}] debug: {1}" -f (Get-Date -Format 'HH:mm:ss'), $Message) -ForegroundColor DarkGray }
}

function Publish-Text {
    param([string]$Path, [string]$Text)
    $tmp = "$Path.tmp." + $script:RunId
    for ($i = 0; $i -lt 3; $i++) {
        try {
            Set-Content -LiteralPath $tmp -Value $Text -Encoding UTF8 -ErrorAction Stop
            Move-Item -LiteralPath $tmp -Destination $Path -Force -ErrorAction Stop
            return
        } catch {
            Start-Sleep -Milliseconds 100
        }
    }
    Remove-Item -LiteralPath $tmp -Force -ErrorAction SilentlyContinue
    Write-Host "Failed to publish $Path" -ForegroundColor Red
}

function Read-FileText {
    param([string]$Path)
    if (-not (Test-Path -LiteralPath $Path)) { return '' }
    try {
        $t = Get-Content -LiteralPath $Path -Raw -Encoding UTF8
        if ($null -eq $t) { return '' }
        return "$t"
    } catch { return '' }
}

function Publish-Record {
    param(
        [string]$JsonPath,
        [string]$TextPath,
        [string]$Kind,
        [string]$Status,
        [string]$Text,
        [string]$ErrorText,
        $ObservedGameTime,
        $Seq,
        $Extra,
        $SourceAgeSec
    )
    $age = $SourceAgeSec
    if ($null -eq $age) {
        if ($null -ne $script:lastGoodPollAtSec) {
            $age = [math]::Round([math]::Max(0.0, (Get-ElapsedSeconds) - $script:lastGoodPollAtSec), 3)
        }
    }
    $obj = [ordered]@{
        schema = 'leaguehelper.v1'
        kind = $Kind
        session = $script:sessionId
        sessionId = $script:sessionId
        sessionSource = $script:sessionIdSource
        seq = $Seq
        observedGameTime = $ObservedGameTime
        completedAt = (Get-Date).ToUniversalTime().ToString('o')
        status = $Status
        error = $ErrorText
        sourceAgeSec = $age
        text = $Text
    }
    if ($Extra) { foreach ($k in $Extra.Keys) { $obj[$k] = $Extra[$k] } }
    Publish-Text -Path $JsonPath -Text ($obj | ConvertTo-Json -Compress -Depth 6)
    Write-DebugLog ("published {0} status={1} session={2} seq={3} gameTime={4}" -f $Kind, $Status, $script:sessionId, $Seq, $ObservedGameTime)
    if ($TextPath) { Publish-Text -Path $TextPath -Text $Text }
}

function Post-TimelineBody {
    param([hashtable]$Body)
    try {
        $json = $Body | ConvertTo-Json -Depth 6 -Compress
        $res = Invoke-RestMethod -Uri $TimelineUrl -Method Post -ContentType 'application/json' -Body $json -TimeoutSec 3 -ErrorAction Stop
        if ($res -and ($res.PSObject.Properties.Name -contains 'ok') -and (-not $res.ok)) { return $false }
        return $true
    } catch {
        return $false
    }
}

function Send-GameStart {
    if (-not $script:sessionActive) { return $false }
    if ($script:gameStartAcked) { return $true }
    if ($script:gameStartAttempts -ge $MaxGameStartAttempts) { return $false }
    $nowSec = Get-ElapsedSeconds
    if ($nowSec -lt $script:gameStartNextTrySec) { return $false }
    $script:gameStartAttempts++
    $body = @{
        kind = 'game_start'
        label = ("{0} {1}" -f $script:sessionChamp, $script:sessionMode)
        sessionId = $script:sessionId
        champ = $script:sessionChamp
        mode = $script:sessionMode
        gameTime = $script:lastGameTime
        data = @{ champ = $script:sessionChamp; mode = $script:sessionMode; source = $script:sessionIdSource }
    }
    if ($script:sessionMap) { try { $body.map = [int]$script:sessionMap } catch { } }
    if (Post-TimelineBody -Body $body) {
        $script:gameStartAcked = $true
        $script:gameStartAttempts = 0
        $script:gameStartNextTrySec = 0.0
        return $true
    }
    $wait = [math]::Min(30.0, [math]::Pow(2.0, [math]::Min(6, $script:gameStartAttempts)))
    $script:gameStartNextTrySec = $nowSec + $wait
    return $false
}

function Send-TimelineEvent {
    param(
        [string]$Kind,
        [string]$Label = '',
        [hashtable]$Data = $null,
        [string]$RequestId = '',
        [string]$Status = '',
        [double]$GameTime = -1,
        [string]$Text = '',
        [string]$AdviceKind = '',
        $TokensIn = $null,
        $TokensOut = $null,
        $Cost = $null
    )
    if ($script:sessionActive -and (-not $script:gameStartAcked) -and ($Kind -ne 'game_start')) {
        $null = Send-GameStart
    }
    $gt = $script:lastGameTime
    if ($GameTime -ge 0) { $gt = $GameTime }
    $body = @{
        kind = $Kind
        label = $Label
        sessionId = $script:sessionId
        champ = $script:sessionChamp
        mode = $script:sessionMode
        gameTime = $gt
    }
    if ($script:sessionMap) { try { $body.map = [int]$script:sessionMap } catch { } }
    if ($Data) { $body.data = $Data }
    if ($RequestId) { $body.requestId = $RequestId }
    if ($Status) { $body.status = $Status }
    if ($Text) { $body.text = $Text }
    if ($AdviceKind) {
        $body.adviceKind = $AdviceKind
        if ($Data) { $body.meta = $Data }
    }
    if ($null -ne $TokensIn) { $body.tokensIn = $TokensIn }
    if ($null -ne $TokensOut) { $body.tokensOut = $TokensOut }
    if ($null -ne $Cost) { $body.cost = $Cost }
    return (Post-TimelineBody -Body $body)
}

function Send-Coverage {
    param([string]$Action, [string]$Reason = '')
    if ($Action -eq 'start') {
        if ($script:coverageOpen) { return }
        $script:coverageOpen = $true
        $script:coverageStartSec = Get-ElapsedSeconds
        $null = Send-TimelineEvent -Kind 'coverage' -Label ("coverage_start gameTime={0} reason={1}" -f ([int]$script:lastGameTime), $Reason) -Data @{ action = 'start'; reason = $Reason; gameTime = [double]$script:lastGameTime }
    } else {
        if (-not $script:coverageOpen) { return }
        $script:coverageOpen = $false
        $secs = [int][math]::Max(0.0, (Get-ElapsedSeconds) - $script:coverageStartSec)
        $null = Send-TimelineEvent -Kind 'coverage' -Label ("coverage_stop gameTime={0} seconds={1} reason={2}" -f ([int]$script:lastGameTime), $secs, $Reason) -Data @{ action = 'stop'; reason = $Reason; gameTime = [double]$script:lastGameTime; seconds = $secs }
    }
}

function Get-ServerSessionId {
    try {
        $res = Invoke-RestMethod -Uri $script:gameUrl -Method Get -TimeoutSec 3 -ErrorAction Stop
        if (-not $res) { return '' }
        if (($res.PSObject.Properties.Name -contains 'inGame') -and (-not $res.inGame)) { return '' }
        if ($res.PSObject.Properties.Name -contains 'sessionId') {
            $sid = "$($res.sessionId)"
            if ($sid) { return $sid }
        }
    } catch { }
    return ''
}

function Get-InferenceBudget {
    $remaining = [math]::Max(0, $MaxInferencesPerGame - $script:inferencesThisGame)
    return [pscustomobject]@{ Used = $script:inferencesThisGame; Limit = $MaxInferencesPerGame; Remaining = $remaining }
}

function Request-InferenceSlot {
    param([string]$Kind, [switch]$IgnoreCooldown)
    $budget = Get-InferenceBudget
    if ($budget.Remaining -le 0) {
        if (-not $script:budgetExhausted) {
            $script:budgetExhausted = $true
            Write-Host "[$script:ts] Inference budget exhausted ($MaxInferencesPerGame this game) - coaching paused, detection continues." -ForegroundColor Yellow
            $null = Send-TimelineEvent -Kind 'status' -Label ("budget exhausted ({0}/{1})" -f $budget.Used, $budget.Limit) -Data @{ used = $budget.Used; limit = $budget.Limit }
        }
        return $null
    }
    if (-not $IgnoreCooldown) {
        if (((Get-ElapsedSeconds) - $script:lastInferenceAtSec) -lt $MinSecondsBetweenInferences) { return $null }
    }
    $script:inferencesThisGame++
    $script:lastInferenceAtSec = Get-ElapsedSeconds
    $rid = [guid]::NewGuid().ToString('N')
    $null = Send-TimelineEvent -Kind 'inference' -RequestId $rid -Status 'started' -Label $Kind
    return $rid
}

function Test-ForcedTickAllowed {
    # Kills, purchases and objectives request an early tick. Without a limit they
    # spend the whole per-game budget around mid game and coaching goes silent.
    # Allow a few up front, then release the rest evenly until 35:00. Regular
    # ticks and death reports are not limited here.
    param([double]$GameTime)
    $upFront = [math]::Min(6.0, [double]$MaxInferencesPerGame)
    $share = [math]::Max(0.0, [math]::Min(1.0, $GameTime / 2100.0))
    $released = $upFront + (([double]$MaxInferencesPerGame - $upFront) * $share)
    return ([double]$script:inferencesThisGame -lt $released)
}

function Complete-Inference {
    param([string]$RequestId, [string]$Status, [hashtable]$Data = $null, $TokensIn = $null, $TokensOut = $null, $Cost = $null)
    if (-not $RequestId) { return }
    $null = Send-TimelineEvent -Kind 'inference' -RequestId $RequestId -Status $Status -Data $Data -TokensIn $TokensIn -TokensOut $TokensOut -Cost $Cost
}

function Get-DragonObjectiveState {
    param($Data)
    $teamByName = @{}
    if ($Data.allPlayers) {
        foreach ($p in $Data.allPlayers) {
            foreach ($n in @((Get-PlayerLabel $p), "$($p.riotIdGameName)", "$($p.summonerName)")) {
                $n = "$n"
                if ($n) {
                    $key = $n.ToLowerInvariant()
                    if (-not $teamByName.ContainsKey($key)) { $teamByName[$key] = "$($p.team)" }
                }
            }
        }
    }
    $orderElems = 0
    $chaosElems = 0
    $unknownElems = 0
    $lastDragon = -1.0
    $lastDragonType = ''
    $lastBaron = -1.0
    if ($Data.events -and $Data.events.Events) {
        foreach ($e in $Data.events.Events) {
            $n = "$($e.EventName)"
            $t = [double]$e.EventTime
            if ($n -eq 'DragonKill') {
                $dt = "$($e.DragonType)"
                if ($dt -ne 'Elder') {
                    $k = "$($e.KillerName)".ToLowerInvariant()
                    $kt = ''
                    if ($teamByName.ContainsKey($k)) { $kt = $teamByName[$k] }
                    if ($kt -eq 'ORDER') { $orderElems++ }
                    elseif ($kt -eq 'CHAOS') { $chaosElems++ }
                    else { $unknownElems++ }
                }
                if ($t -gt $lastDragon) { $lastDragon = $t; $lastDragonType = $dt }
            } elseif ($n -eq 'BaronKill') {
                if ($t -gt $lastBaron) { $lastBaron = $t }
            }
        }
    }
    $soulTeam = ''
    if ($orderElems -ge 4) { $soulTeam = 'ORDER' }
    elseif ($chaosElems -ge 4) { $soulTeam = 'CHAOS' }
    $soulState = 'none'
    if ($soulTeam) {
        $soulState = $soulTeam
    } elseif ($unknownElems -gt 0) {
        if ((($orderElems + $unknownElems) -ge 4) -or (($chaosElems + $unknownElems) -ge 4)) { $soulState = 'unknown' }
    }
    $schedule = Get-DragonSchedule -LastDragon $lastDragon -LastType $lastDragonType -SoulTeam $soulTeam
    $spawn = $schedule.Spawn
    $kind = $schedule.Kind
    $baronSpawn = 1200.0
    if ($lastBaron -ge 0) { $baronSpawn = $lastBaron + 360.0 }
    return [pscustomobject]@{
        DragonSpawn = $spawn
        DragonKind = $kind
        Soul = $soulState
        OrderElems = $orderElems
        ChaosElems = $chaosElems
        UnknownElems = $unknownElems
        BaronSpawn = $baronSpawn
    }
}

function Get-ObjectiveSchedule {
    # Every tracked epic monster that can still be taken, with its spawn time.
    param($Data, [double]$GameTime)
    $ds = Get-DragonObjectiveState -Data $Data
    $hordeKills = 0
    $heraldKilled = $false
    if ($Data.events -and $Data.events.Events) {
        foreach ($e in $Data.events.Events) {
            if ("$($e.EventName)" -eq 'HordeKill') { $hordeKills++ }
            elseif ("$($e.EventName)" -eq 'HeraldKill') { $heraldKilled = $true }
        }
    }
    $dragonLabel = 'Dragon'
    if ($ds.DragonKind -eq 'elder') { $dragonLabel = 'Elder Dragon' }
    $list = @(
        [pscustomobject]@{ Key = ("dragon:{0}:{1}" -f $ds.DragonKind, [int]$ds.DragonSpawn); Name = $dragonLabel; Spawn = [double]$ds.DragonSpawn; Kind = $ds.DragonKind; Soul = $ds.Soul },
        [pscustomobject]@{ Key = ("baron:{0}" -f [int]$ds.BaronSpawn); Name = 'Baron'; Spawn = [double]$ds.BaronSpawn; Kind = 'baron'; Soul = $ds.Soul }
    )
    if (($GameTime -lt 885) -and ($hordeKills -lt 3)) { $list += [pscustomobject]@{ Key = 'grubs:480'; Name = 'Void Grubs'; Spawn = 480.0; Kind = 'grubs'; Soul = $ds.Soul } }
    if (($GameTime -lt 1185) -and (-not $heraldKilled)) { $list += [pscustomobject]@{ Key = 'herald:900'; Name = 'Rift Herald'; Spawn = 900.0; Kind = 'herald'; Soul = $ds.Soul } }
    return ,$list
}

function Get-NextObjective {
    param($Data, [double]$GameTime)
    $best = $null
    foreach ($c in (Get-ObjectiveSchedule -Data $Data -GameTime $GameTime)) {
        $left = [double]$c.Spawn - $GameTime
        if (($left -ge -30) -and ($left -le 75)) {
            if (($null -eq $best) -or ($left -lt $best.SecondsLeft)) {
                $label = $c.Name
                if ($c.Kind -in @('dragon', 'elder')) { $label = $c.Kind }
                $best = [pscustomobject]@{ Key = $c.Key; Label = $label; SecondsLeft = $left; Kind = $c.Kind; Soul = $c.Soul }
            }
        }
    }
    return $best
}


function Get-AlertPhaseProfile {
    param([double]$GameTime, [string]$Category)
    $phase = 'Early'
    if ($GameTime -ge 1500) { $phase = 'Late' }
    elseif ($GameTime -ge 840) { $phase = 'Mid' }
    $weight = 1.0
    switch ($phase) {
        'Early' {
            # Mean of Beacon's early_laning and mid_laning weights, combined
            # to match LeagueHelper's requested single <14:00 early phase.
            switch ($Category) {
                'macro' { $weight = 0.75 }
                'objectives' { $weight = 1.0 }
                'reset_timing' { $weight = 1.25 }
                'trading' { $weight = 1.5 }
                'wave_management' { $weight = 1.75 }
            }
        }
        'Mid' {
            switch ($Category) {
                'macro' { $weight = 2.0 }
                'objectives' { $weight = 2.0 }
                'reset_timing' { $weight = 1.0 }
                'trading' { $weight = 0.5 }
                'wave_management' { $weight = 0.5 }
            }
        }
        'Late' {
            switch ($Category) {
                'macro' { $weight = 2.0 }
                'objectives' { $weight = 2.0 }
                'reset_timing' { $weight = 1.5 }
                'trading' { $weight = 0.1 }
                'wave_management' { $weight = 0.5 }
            }
        }
    }
    return [pscustomobject]@{ Phase = $phase; Weight = $weight }
}

function Test-AlertPlayerName {
    param($Player, [string]$Name)
    if (-not $Player -or -not $Name) { return $false }
    foreach ($candidate in @((Get-PlayerLabel $Player), "$($Player.riotIdGameName)", "$($Player.summonerName)")) {
        if ($candidate -and ($candidate -ieq $Name)) { return $true }
    }
    return $false
}

function Get-AlertItemIdentity {
    param($Player, $Item)
    $itemId = 0
    try { $itemId = [int]$Item.itemID } catch { $itemId = 0 }
    if ($itemId -le 0) { return '' }
    $label = Get-PlayerLabel $Player
    if (-not $label) { $label = "$($Player.championName)|$($Player.team)" }
    return ("{0}|{1}|{2}" -f "$($Player.team)", $label, $itemId)
}

function Get-CompletedItemIds {
    # Full items: nothing further is built from them. Boots do not count.
    # The scoreboard price field is not used, because its meaning is not documented.
    if ($script:completedItemIds.Count) { return $script:completedItemIds }
    $path = Join-Path $script:dataDir 'items.json'
    if (-not (Test-Path -LiteralPath $path)) { return $script:completedItemIds }
    try {
        $catalog = (Get-Content -LiteralPath $path -Raw -Encoding UTF8 | ConvertFrom-Json).data
        $upgrades = @{}
        foreach ($prop in $catalog.PSObject.Properties) {
            # Ornn upgrades are not bought, so the item below them is already complete.
            if (($prop.Value.gold.purchasable -ne $true) -or $prop.Value.requiredAlly) { $upgrades[$prop.Name] = $true }
        }
        $done = @{}
        foreach ($prop in $catalog.PSObject.Properties) {
            $item = $prop.Value
            if (([double]$item.gold.total -lt 2200) -or (@($item.tags) -contains 'Boots')) { continue }
            if (@($item.into | Where-Object { $_ -and -not $upgrades.ContainsKey("$_") }).Count) { continue }
            $done[[int]$prop.Name] = "$($item.name)"
        }
        $script:completedItemIds = $done
    } catch { }
    return $script:completedItemIds
}

function Get-FullItems {
    param($Player, $Completed)
    $ids = @()
    foreach ($item in @($Player.items)) {
        if (-not $item) { continue }
        try { $id = [int]$item.itemID } catch { continue }
        if ($Completed.ContainsKey($id)) { $ids += $id }
    }
    return ,$ids
}

function Get-SpikeCandidate {
    # Who finished a full item first, the player or the direct opponent.
    # Kept for 20s, so that a stronger alert in the same poll does not swallow it.
    param($Me, $Opponent, [double]$GameTime)
    $completed = Get-CompletedItemIds
    if (-not $Me -or -not $Opponent -or -not $completed.Count) { return $null }
    $mine = Get-FullItems $Me $completed
    $theirs = Get-FullItems $Opponent $completed
    $last = $script:fullItems
    $foe = "$($Opponent.championName)"
    $script:fullItems = @{ Mine = $mine; Theirs = $theirs; Foe = $foe }
    # The first look only sets the starting point. Items may be minutes old.
    if (-not $last -or ($last.Foe -ne $foe)) { $script:itemSpike = $null; return $null }
    $ahead = [math]::Max($mine.Count, $theirs.Count)
    $score = ("{0} full item{1} against {2}" -f $ahead, $(if ($ahead -eq 1) { '' } else { 's' }), [math]::Min($mine.Count, $theirs.Count))
    $side = ''
    if (($mine.Count -gt $theirs.Count) -and ($mine.Count -gt $last.Mine.Count)) {
        $side = 'mine'
        $new = @($mine | Where-Object { $last.Mine -notcontains $_ })
        $how = ("look for a trade or an all-in before {0} finishes the next one." -f $foe)
        if ($script:myPosition -ieq 'JUNGLE') { $how = ("look for {0} or the next objective before they finish theirs." -f $foe) }
        $text = ("[DERIVED] You finished {0} first ({1}): {2}" -f $(if ($new.Count) { $completed[$new[0]] } else { 'an item' }), $score, $how)
    } elseif (($theirs.Count -gt $mine.Count) -and ($theirs.Count -gt $last.Theirs.Count)) {
        $side = 'theirs'
        $new = @($theirs | Where-Object { $last.Theirs -notcontains $_ })
        $text = ("[DERIVED] {0} finished {1} first ({2}): avoid an even 1v1 until you finish yours. Fight with teammates instead." -f $foe, $(if ($new.Count) { $completed[$new[0]] } else { 'an item' }), $score)
    }
    if ($side) { $script:itemSpike = @{ Side = $side; Text = $text; Until = $GameTime + 20 } }
    $spike = $script:itemSpike
    if (-not $spike) { return $null }
    $stillTrue = (($spike.Side -eq 'mine') -and ($mine.Count -gt $theirs.Count)) -or (($spike.Side -eq 'theirs') -and ($theirs.Count -gt $mine.Count))
    if (-not $stillTrue -or ($GameTime -gt $spike.Until)) { $script:itemSpike = $null; return $null }
    return [pscustomobject]@{ Detector = 'item_spike'; BasePriority = 86; Category = 'trading'; Cooldown = 60.0; Text = $spike.Text }
}

function Get-PlayerRespawn {
    # Seconds until this player is back, or 0 when alive or unknown.
    param($Player)
    if (-not $Player -or ($Player.isDead -ne $true)) { return 0.0 }
    try { return [math]::Max(0.0, [double]$Player.respawnTimer) } catch { return 0.0 }
}

function Get-UpObjective {
    # Most valuable monster that is up right now.
    param($Schedule, [double]$GameTime)
    foreach ($kind in @('elder', 'baron', 'dragon', 'herald', 'grubs')) {
        foreach ($o in $Schedule) { if (($o.Kind -eq $kind) -and ($o.Spawn -le $GameTime)) { return $o } }
    }
    return $null
}

function Get-SituationCandidates {
    # Team-level situations built only from observed death timers, kill events,
    # gold and fixed spawn times. Nothing here knows positions, waves or vision,
    # so every call that needs them is conditional.
    param($Data, $ActivePlayer, $Me, [double]$GameTime)
    $out = New-Object 'System.Collections.Generic.List[object]'
    if (-not $Me -or -not "$($Me.team)") { return ,($out.ToArray()) }
    $myTeam = "$($Me.team)"
    $meDead = ($Me.isDead -eq $true)
    $enemyDown = @()
    $allyDown = @()
    $enemyJungler = $null
    $allyJungler = $null
    foreach ($p in $Data.allPlayers) {
        $ally = ("$($p.team)" -eq $myTeam)
        if ("$($p.position)" -ieq 'JUNGLE') { if ($ally) { $allyJungler = $p } else { $enemyJungler = $p } }
        $respawn = Get-PlayerRespawn $p
        if ($respawn -lt 8) { continue }
        if ($ally) { $allyDown += $respawn } else { $enemyDown += $respawn }
    }
    $schedule = Get-ObjectiveSchedule -Data $Data -GameTime $GameTime
    $up = Get-UpObjective -Schedule $schedule -GameTime $GameTime
    $isAre = 'is'
    if ($up -and ($up.Kind -eq 'grubs')) { $isAre = 'are' }

    $edge = $enemyDown.Count - $allyDown.Count
    if ((-not $meDead) -and ($edge -ge 2)) {
        $first = ($enemyDown | Measure-Object -Minimum).Minimum
        $back = Format-GameClock ($GameTime + $first)
        $use = 'take the nearest tower you can reach, then leave before they are back.'
        if ($first -lt 15) { $use = 'push one wave or hit a tower, then back off.' }
        elseif ($up -and (($up.Kind -notin @('baron', 'elder')) -or ($first -ge 25))) { $use = ("{0} {1} up - take it now if you are close, otherwise hit a tower." -f $up.Name, $isAre) }
        $who = ("{0} enemies down" -f $enemyDown.Count)
        if ($allyDown.Count) { $who += (", {0} of yours" -f $allyDown.Count) }
        $out.Add([pscustomobject]@{ Detector = 'numbers_advantage'; BasePriority = 110; Category = 'objectives'; Cooldown = 60.0
            Text = ("[DERIVED] {0}, first back at {1}: {2}" -f $who, $back, $use) })
    } elseif ((-not $meDead) -and ($edge -le -2)) {
        $last = ($allyDown | Measure-Object -Maximum).Maximum
        $avoid = 'do not take a fight'
        if ($up) { $avoid = ("do not contest {0}" -f $up.Name) }
        $out.Add([pscustomobject]@{ Detector = 'outnumbered'; BasePriority = 112; Category = 'objectives'; Cooldown = 60.0
            Text = ("[DERIVED] {0} allies down, all back at {1}: {2} until then. Clear a wave you can reach safely." -f $allyDown.Count, (Format-GameClock ($GameTime + $last)), $avoid) })
    }

    $jungleRespawn = Get-PlayerRespawn $enemyJungler
    if ((-not $meDead) -and $up -and ($jungleRespawn -ge 15) -and ($edge -ge 0) -and $allyJungler -and ($allyJungler.isDead -ne $true)) {
        $ask = 'start now with your jungler if you are close.'
        if ($script:myPosition -ieq 'JUNGLE') { $ask = 'start now if you are close and healthy.' }
        $out.Add([pscustomobject]@{ Detector = 'objective_uncontested_smite'; BasePriority = 108; Category = 'objectives'; Cooldown = 90.0
            Text = ("[DERIVED] {0} {1} up and enemy jungler {2} is dead until {3}: {4}" -f $up.Name, $isAre, $enemyJungler.championName, (Format-GameClock ($GameTime + $jungleRespawn)), $ask) })
    }

    # Spend gold while there is still time to walk back before the spawn.
    $gold = 0
    if ($ActivePlayer -and ($null -ne $ActivePlayer.currentGold)) { try { $gold = [int][math]::Floor([double]$ActivePlayer.currentGold) } catch { } }
    if ((-not $meDead) -and ($gold -ge 1300)) {
        foreach ($o in ($schedule | Sort-Object Spawn)) {
            $left = $o.Spawn - $GameTime
            if (($left -lt 60) -or ($left -gt 100)) { continue }
            $verb = 'spawns'
            if ($o.Kind -eq 'grubs') { $verb = 'spawn' }
            $out.Add([pscustomobject]@{ Detector = 'objective_prep'; BasePriority = 100; Category = 'objectives'; Cooldown = 150.0
                Text = ("[DERIVED] {0} {1} at {2} and you hold {3}g: recall now and be back by {4}." -f $o.Name, $verb, (Format-GameClock $o.Spawn), $gold, (Format-GameClock ($o.Spawn - 15))) })
            break
        }
    }

    # Baron buff lasts 180s.
    if ($Data.events -and $Data.events.Events) {
        foreach ($event in $Data.events.Events) {
            if ("$($event.EventName)" -ne 'BaronKill') { continue }
            try { $t = [double]$event.EventTime } catch { continue }
            if (($t -gt $GameTime) -or (($GameTime - $t) -gt 20)) { continue }
            $team = ''
            foreach ($p in $Data.allPlayers) { if (Test-AlertPlayerName -Player $p -Name "$($event.KillerName)") { $team = "$($p.team)"; break } }
            if (-not $team) { continue }
            $until = Format-GameClock ($t + 180)
            $text = ("[DERIVED] Enemy has Baron until {0}: clear waves from under towers and avoid open fights." -f $until)
            if ($team -eq $myTeam) { $text = ("[DERIVED] Your team has Baron until {0}: reset fast, then push towers with your minions. Dying loses the buff." -f $until) }
            $out.Add([pscustomobject]@{ Detector = 'baron_buff'; BasePriority = 105; Category = 'objectives'; Cooldown = 170.0; Text = $text })
        }
    }
    return ,($out.ToArray())
}

function Get-RespawnCall {
    # Said once when the player comes back: who is missing and who is dangerous.
    # It judges numbers only. Positions, waves and cooldowns are not known.
    param($Data, $Me, [double]$GameTime)
    if (($GameTime -lt 300) -or -not "$($Me.team)") { return $null }
    # Someone back within 15 seconds is there before the player has walked to a fight.
    $walk = 15
    $mine = 0; $theirs = 0
    $missingAllies = @(); $missingEnemies = @()
    $danger = $null; $dangerLead = 0
    $myLevel = 0
    try { $myLevel = [int]$Me.level } catch { }
    foreach ($p in $Data.allPlayers) {
        $respawn = Get-PlayerRespawn $p
        $ally = ("$($p.team)" -eq "$($Me.team)")
        $away = ($respawn -ge $walk)
        if ($away) {
            $row = [pscustomobject]@{ Name = "$($p.championName)"; Respawn = $respawn }
            if ($ally) { $missingAllies += $row } else { $missingEnemies += $row }
            continue
        }
        if ($ally) { $mine++; continue }
        $theirs++
        $k = Get-PStat $p 'kills'; $d = Get-PStat $p 'deaths'
        if (($null -eq $k) -or ($null -eq $d)) { continue }
        $lead = [int]$k - [int]$d
        $level = 0
        try { $level = [int]$p.level } catch { }
        if (($lead -ge 4) -or ($myLevel -and (($level - $myLevel) -ge 2) -and ($lead -ge 1))) {
            if ((-not $danger) -or ($lead -gt $dangerLead)) { $danger = ("{0} {1}/{2}" -f $p.championName, $k, $d); $dangerLead = $lead }
        }
    }
    if (($mine + $missingAllies.Count -lt 2) -or ($theirs + $missingEnemies.Count -lt 2)) { return $null }
    $edge = $mine - $theirs
    $count = ("{0}v{1}" -f $mine, $theirs)
    if ($edge -lt 0) {
        $last = $missingAllies | Sort-Object Respawn -Descending | Select-Object -First 1
        $text = ("{0}, WAIT: {1} is back at {2}. Clear a wave you can reach safely." -f $count, $last.Name, (Format-GameClock ($GameTime + $last.Respawn)))
        if ($danger) { $text += (" {0} is alive." -f $danger) }
    } elseif (($edge -ge 2) -or (($edge -eq 1) -and -not $danger)) {
        $first = $missingEnemies | Sort-Object Respawn | Select-Object -First 1
        $text = ("{0}, FIGHT: {1} is dead until {2}. Force something before then." -f $count, $first.Name, (Format-GameClock ($GameTime + $first.Respawn)))
        $up = Get-UpObjective -Schedule (Get-ObjectiveSchedule -Data $Data -GameTime $GameTime) -GameTime $GameTime
        if ($up) { $verb = 'is'; if ($up.Kind -eq 'grubs') { $verb = 'are' }; $text += (" {0} {1} up." -f $up.Name, $verb) }
        if ($danger) { $text += (" Respect {0}." -f $danger) }
    } elseif ($danger) {
        $text = ("{0}, CAREFUL: {1} is alive. Move with your team, not alone." -f $count, $danger)
    } else {
        # An even map with no clear threat is not worth an alert.
        return $null
    }
    return [pscustomobject]@{ Detector = 'respawn_call'; BasePriority = 120; Category = 'objectives'; Cooldown = 20.0; Text = ('[DERIVED] ' + $text) }
}

function Remove-ConflictingAlerts {
    # Two alerts must not tell the player opposite things, or the same thing twice.
    param($Candidates, $Me, $NextObjective)
    $names = @($Candidates | ForEach-Object { $_.Detector })
    $drop = @()
    if ($names -contains 'respawn_call') { $drop += @('numbers_advantage', 'outnumbered', 'teamfight_burst', 'role_opponent_died', 'level_spike', 'item_spike') }
    if ($names -contains 'outnumbered') { $drop += @('teamfight_burst', 'dragon_spawn', 'baron_spawn', 'role_opponent_died', 'level_spike', 'item_spike', 'objective_prep') }
    if ($names -contains 'numbers_advantage') { $drop += @('teamfight_burst', 'objective_uncontested_smite', 'role_opponent_died', 'objective_prep') }
    if ($names -contains 'objective_uncontested_smite') { $drop += 'role_opponent_died' }
    if ($names -contains 'item_spike') { $drop += @('level_spike', 'enemy_item_completed') }
    if ($names -contains 'objective_prep') { $drop += 'unspent_gold' }
    # Being told to get in position is useless when you respawn after the spawn.
    if ($NextObjective -and ((Get-PlayerRespawn $Me) -gt [double]$NextObjective.SecondsLeft)) { $drop += @('dragon_spawn', 'baron_spawn') }
    return ,@($Candidates | Where-Object { $drop -notcontains $_.Detector })
}

function Get-CoachSettings {
    # Quiet: no AI requests, only high-value local calls. Learning: auto, on or off.
    $result = @{ Quiet = $false; Learning = 'auto' }
    $path = Join-Path $script:dataDir 'coach_modes.json'
    if (Test-Path -LiteralPath $path) {
        try {
            $config = Get-Content -LiteralPath $path -Raw -Encoding UTF8 | ConvertFrom-Json
            $result.Quiet = ($config.quiet -eq $true)
            if ("$($config.learning)" -in @('auto', 'on', 'off')) { $result.Learning = "$($config.learning)" }
        } catch { }
    }
    return $result
}

function Get-AiProviderChoice {
    # The dashboard's choice: auto, gemini or opencode.
    try {
        $saved = Get-Content -LiteralPath (Join-Path $script:dataDir 'ai_provider.json') -Raw -Encoding UTF8 -ErrorAction Stop | ConvertFrom-Json
        if ("$($saved.provider)" -in @('gemini', 'opencode')) { return "$($saved.provider)" }
    } catch { }
    return 'auto'
}

function Test-InferenceProvider {
    # Same rule as active() in ui/ai.py.
    $chosen = Get-AiProviderChoice
    if ($chosen -eq 'opencode') { return $true }
    if (Test-Path -LiteralPath (Join-Path $script:dataDir 'gemini_api_key.dpapi')) { return $true }
    return (($chosen -ne 'gemini') -and [bool]$ocExe)
}

function Set-CoachWorkerMode {
    # 'ai' sends coaching requests; 'local' uses only built-in alerts.
    param([string]$Mode)
    if ($script:workerMode -eq $Mode) { return }
    $script:workerMode = $Mode
    if ($Mode -eq 'local') {
        Stop-PlanWorker
        if ($script:tickProc) {
            Complete-Inference -RequestId $script:tickRequestId -Status 'cancelled' -Data @{ reason = 'AI coaching turned off' }
            $script:tickRequestId = ''
            Stop-ProcessTree $script:tickProc
            $script:tickProc = $null
            $script:tickWatch = $null
            $script:tickSnapshot = $null
        }
        Publish-Record -JsonPath $script:coachMeta -TextPath $script:coachFile -Kind 'coach' -Status 'local_only' -Text '' -ErrorText '' -ObservedGameTime $script:lastGameTime -Seq $script:seq -Extra @{ role = $script:myPosition }
        Write-Host "[$script:ts] Local coaching only - no AI requests." -ForegroundColor DarkGray
    } else {
        $script:nextTickAtSec = 0.0
        Publish-Record -JsonPath $script:coachMeta -TextPath $script:coachFile -Kind 'coach' -Status 'starting' -Text '' -ErrorText '' -ObservedGameTime $script:lastGameTime -Seq $script:seq -Extra @{ role = $script:myPosition }
    }
}

function Send-ProgressSample {
    # One compact row per game minute. Habit tracking needs CS over time.
    param($Me, $ActivePlayer, [double]$GameTime)
    if (-not $Me -or (($GameTime - $script:lastSampleTime) -lt 60)) { return }
    $gold = $null
    if ($ActivePlayer -and ($null -ne $ActivePlayer.currentGold)) { try { $gold = [int][math]::Floor([double]$ActivePlayer.currentGold) } catch { } }
    $ok = Send-TimelineEvent -Kind 'heartbeat' -Label 'progress_sample' -Data @{ cs = (Get-PStat $Me 'creepScore'); deaths = (Get-PStat $Me 'deaths'); level = $Me.level; gold = $gold; role = "$($Me.position)" } -GameTime $GameTime
    if ($ok) { $script:lastSampleTime = $GameTime }
}

function Get-DeathContext {
    # Observed facts at the first poll after a death, used for habits and the local report.
    param($Data, $Me, $ActivePlayer, [double]$DeathTime, [double]$GameTime, [string]$Killer = '')
    $context = @{ killer = ''; gold = $null; backAt = $null; objective = ''; objectiveAt = $null; objectiveIn = $null }
    if ($ActivePlayer -and ($null -ne $ActivePlayer.currentGold)) { try { $context.gold = [int][math]::Floor([double]$ActivePlayer.currentGold) } catch { } }
    foreach ($p in @($Data.allPlayers)) {
        if ($Killer -and (($Killer -ieq (Get-PlayerLabel $p)) -or ($Killer -ieq "$($p.riotIdGameName)") -or ($Killer -ieq "$($p.summonerName)"))) { $context.killer = "$($p.championName)"; break }
    }
    $respawn = Get-PlayerRespawn $Me
    if ($respawn -gt 0) { $context.backAt = [math]::Round($GameTime + $respawn, 1) }
    foreach ($o in ((Get-ObjectiveSchedule -Data $Data -GameTime $DeathTime) | Sort-Object Spawn)) {
        if ($o.Spawn -gt $DeathTime) {
            $context.objective = $o.Name
            $context.objectiveAt = $o.Spawn
            $context.objectiveIn = [math]::Round($o.Spawn - $DeathTime, 1)
            break
        }
    }
    return $context
}

function Publish-LocalDeathReport {
    # Death summary without AI. It states facts and never guesses why the player died.
    # AiError: the AI report failed. The death stays open so that a retry can replace this report.
    param($Death, $Context, [string]$AiError = '')
    # Show the champion, not the player's name. Minions and turrets have no champion.
    $died = "$($Death.Clock)"
    if ($Context.killer) { $died = ("{0} to {1}" -f $Death.Clock, $Context.killer) }
    $facts = @(("Died at {0}." -f $died))
    $do = 'Check the scoreboard and decide your first move before you respawn.'
    if (($null -ne $Context.gold) -and ($Context.gold -ge 300)) {
        $facts += ("You have {0}g to spend." -f $Context.gold)
        $do = ("Spend your {0}g now." -f $Context.gold)
    }
    $next = ''
    if ($null -ne $Context.backAt) { $facts += ("You are back at {0}." -f (Format-GameClock $Context.backAt)) }
    if (($null -ne $Context.objectiveIn) -and ($Context.objectiveIn -le 120)) {
        $at = Format-GameClock $Context.objectiveAt
        $next = ("{0} spawns at {1}." -f $Context.objective, $at)
        if (($null -ne $Context.backAt) -and ($Context.backAt -gt $Context.objectiveAt)) { $do += (" {0} spawns at {1}, before you are back: tell your team not to force it." -f $Context.objective, $at) }
        else { $do += (" Then go toward {0} ({1})." -f $Context.objective, $at) }
    }
    $text = (@("DIED: $died") + @($facts | ForEach-Object { "OBSERVED: $_" }) + @("DO NOW: $do")) -join "`r`n"
    Publish-Record -JsonPath $script:deathMeta -TextPath $script:deathFile -Kind 'death' -Status 'ok' -Text $text -ErrorText $AiError -ObservedGameTime $Death.GameTime -Seq $Death.Seq -Extra @{
        eventId = $Death.Key; clock = $Death.Clock; gameClock = $Death.Clock; killer = $Death.Killer
        killedByChampion = [bool]$Death.KilledByChampion; eventTime = $Death.Time; detectedAt = $Death.DetectedAtUtc
        observedAt = (Get-Date).ToUniversalTime().ToString('o'); died = $died; facts = @($facts); hypotheses = @()
        now = ''; next = $next; doNow = $do; role = $script:myPosition; source = 'local'
    }
    $null = Send-TimelineEvent -Kind 'advice' -AdviceKind 'death' -Text $text -GameTime ([double]$Death.GameTime) -Data @{ clock = $Death.Clock; eventId = $Death.Key; source = 'local' }
    if ($AiError) { return }
    $script:processedDeathKeys[$Death.Key] = $true
    $script:lastDeathT = [math]::Max([double]$script:lastDeathT, [double]$Death.Time)
    $script:deathState = 'completed'
    $script:activeDeath = $null
}

function Get-FocusBlock {
    # One measured habit from recorded games. Empty when learning is off or unproven.
    try { $res = Invoke-RestMethod -Uri ($script:apiBase + '/api/focus') -Method Get -TimeoutSec 3 -ErrorAction Stop } catch { return '' }
    if (-not $res -or -not $res.focus -or ($res.focus.source -ne 'history')) { return '' }
    return ([Environment]::NewLine + '=== PLAYER FOCUS (measured from recorded games) ===' + [Environment]::NewLine + "$($res.focus.evidence) Goal this game: $($res.focus.goal)" + [Environment]::NewLine + 'This is supplied history, not inference. Let it break ties between similar calls. Mention it only when it changes the current decision; never lecture.')
}

function Get-KeyPlayersBlock {
    # Who is ahead and behind, calculated by the server from the scoreboard.
    try { $res = Invoke-RestMethod -Uri $script:gameUrl -Method Get -TimeoutSec 3 -ErrorAction Stop } catch { return '' }
    if (-not $res -or -not $res.summary -or -not $res.summary.keyPlayers) { return '' }
    $lines = @()
    foreach ($row in @(@('carry', 'Ally furthest ahead'), @('threat', 'Enemy furthest ahead'), @('punish', 'Enemy furthest behind'))) {
        $p = $res.summary.keyPlayers.($row[0])
        if (-not $p) { continue }
        $who = "$($p.champ)"
        if ($p.me) { $who += ' (YOU)' }
        $lead = ''
        if ($null -ne $p.lead) { $lead = (", {0:+0;-0;0} item gold against the same role" -f [int]$p.lead) }
        $lines += ("{0}: {1} {2}/{3}{4}" -f $row[1], $who, $p.k, $p.d, $lead)
    }
    $s = $res.summary
    if ($s.down -and ($null -ne $s.down.mine) -and ($null -ne $s.down.enemy)) {
        $alive = ("Alive: {0} v {1}" -f (5 - [int]$s.down.mine), (5 - [int]$s.down.enemy))
        if ($null -ne $s.enemyBackAt) { $alive += (", first enemy back at {0}" -f (Format-GameClock ([double]$s.enemyBackAt))) }
        $lines += $alive
    }
    if ($s.opponent) {
        $gap = @()
        foreach ($row in @(@('levelDiff', 'level'), @('csDiff', 'CS'), @('itemGoldDiff', 'item gold'))) {
            $value = $s.opponent.($row[0])
            if ($null -ne $value) { $gap += ("{0} {1:+0;-0;0}" -f $row[1], [int]$value) }
        }
        if ($gap.Count) { $lines += ("You against {0}: {1}" -f $s.opponent.champ, ($gap -join ', ')) }
    }
    if (-not $lines.Count) { return '' }
    return ([Environment]::NewLine + '=== KEY PLAYERS (calculated from the scoreboard) ===' + [Environment]::NewLine + ($lines -join [Environment]::NewLine) + [Environment]::NewLine + 'Use this to choose who to play through, who to deny and who to punish. Item gold leaves out unspent gold. It does not show shutdown value, position or cooldowns.')
}

function Get-PlanBlock {
    if (-not $script:planText) { return '' }
    return ([Environment]::NewLine + ("=== GAME PLAN (made at {0} from champions and roles; a prediction) ===" -f (Format-GameClock $script:planGameTime)) + [Environment]::NewLine + $script:planText + [Environment]::NewLine + 'Keep your calls consistent with this plan while the scoreboard supports it. When the current state contradicts it, follow the current state and name what changed in Reason. Do not repeat the plan to the player.')
}

function ConvertFrom-GamePlan {
    # Returns only complete plans. Lines that name a champion of the wrong team are dropped.
    param([string]$Text, $Data, [string]$MyTeam)
    $labels = [ordered]@{ win = 'WIN'; carry = 'PLAY THROUGH'; threat = 'SHUT DOWN'; early = 'EARLY'; swing = 'SWING PLAY'; avoid = 'AVOID' }
    $lines = @()
    foreach ($key in $labels.Keys) {
        $pattern = '(?im)^[\s*_-]*' + [regex]::Escape($labels[$key]) + '[\s*_]*:[\s*_]*(.+?)[\s*_]*$'
        if ($Text -notmatch $pattern) { continue }
        $value = "$($matches[1])".Trim()
        if (-not $value) { continue }
        if ($value.Length -gt 200) { $value = $value.Substring(0, 200).Trim() }
        if ($key -in @('carry', 'threat')) {
            $right = $false
            if (($key -eq 'carry') -and ($value -match '(?i)\b(you|yourself)\b')) { $right = $true }
            foreach ($p in $Data.allPlayers) {
                if ((("$($p.team)" -eq $MyTeam) -eq ($key -eq 'carry')) -and "$($p.championName)" -and ($value.IndexOf("$($p.championName)", [System.StringComparison]::OrdinalIgnoreCase) -ge 0)) { $right = $true }
            }
            if (-not $right) { continue }
        }
        $lines += [pscustomobject]@{ key = $key; label = $labels[$key]; text = $value }
    }
    $found = @($lines | ForEach-Object { $_.key })
    if (($found -notcontains 'win') -or ($found -notcontains 'swing') -or ($lines.Count -lt 4)) { return ,@() }
    return ,@($lines)
}

function Publish-GamePlan {
    param([string]$Status = 'ok')
    Publish-Record -JsonPath $script:planMeta -Kind 'plan' -Status $Status -Text $script:planText -ErrorText '' -ObservedGameTime $script:planGameTime -Seq $script:seq -Extra @{ lines = @($script:planLines); role = $script:myPosition }
}

function Restore-GamePlan {
    # AutoCoach can restart during a game. Do not pay for the same plan twice.
    try { $saved = Get-Content -LiteralPath $script:planMeta -Raw -Encoding UTF8 -ErrorAction Stop | ConvertFrom-Json } catch { return }
    if (($saved.status -ne 'ok') -or ("$($saved.sessionId)" -ne $script:sessionId) -or -not "$($saved.text)") { return }
    $script:planText = "$($saved.text)"
    $script:planLines = @($saved.lines)
    try { $script:planGameTime = [double]$saved.observedGameTime } catch { $script:planGameTime = 0.0 }
}

function Test-GamePlanWanted {
    # One plan per game, when all ten champions are known and it is still a plan.
    param($Data, [double]$GameTime)
    if ($script:planText -or $script:planProc -or ($script:planAttempts -ge 2) -or ($GameTime -gt 900)) { return $false }
    $named = @($Data.allPlayers | Where-Object { "$($_.championName)" -and "$($_.team)" })
    return ($named.Count -ge 10)
}

function Start-PlanWorker {
    $script:planAttempts++
    $planPrompt = "GAME PLAN REQUEST. The game is starting. Read all ten champions, roles and the champion pack, and decide how this player wins this game. The player is a skilled ranked solo-queue player who wants to carry: be specific to these champions and skip generic advice. This replaces the normal ===COACH=== output. Output only the line ===PLAN=== and then exactly these six lines, each at most 18 words:`r`nWIN: how this team wins this exact matchup, and when it is strongest`r`nPLAY THROUGH: the ally champion to invest in, or YOU, and why`r`nSHUT DOWN: the enemy champion to deny, and how`r`nEARLY: the player's most valuable plan before 14:00`r`nSWING PLAY: the one play that can swing this game, with its trigger`r`nAVOID: the mistake that loses this matchup`r`nUse champion names exactly as written in the game data. This is a prediction from champion identity, so do not claim positions, vision, cooldowns or camp states."
    $prep = New-CoachPrompt -BasePrompt $planPrompt -Champ $script:sessionChamp -Role $script:myPosition -Kind 'plan'
    if (-not $prep.Ok) { Write-Host "[$script:ts] Game plan skipped ($($prep.Error))." -ForegroundColor DarkGray; return }
    $rid = Request-InferenceSlot -Kind 'plan' -IgnoreCooldown
    if (-not $rid) { return }
    $script:planRequestId = $rid
    $script:planGameTime = $script:lastGameTime
    $p = $null
    try { $p = Start-CoachRun -ArgLine $prep.ArgLine -OutFile $script:planOut -ErrFile $script:planErr } catch { $p = $null }
    if (-not $p) {
        $script:inferencesThisGame = [math]::Max(0, $script:inferencesThisGame - 1)
        Complete-Inference -RequestId $rid -Status 'failed' -Data @{ reason = 'could not start inference worker' }
        $script:planRequestId = ''
        return
    }
    Write-Host "[$script:ts] Making a game plan..." -ForegroundColor Cyan
    $script:planProc = $p
    $script:planWatch = [System.Diagnostics.Stopwatch]::StartNew()
}

function Update-PlanWorker {
    param($Data, [string]$MyTeam)
    if (-not $script:planProc) { return }
    $exited = $true
    try { $exited = $script:planProc.HasExited } catch { }
    if (-not $exited) {
        if ($script:planWatch.Elapsed.TotalSeconds -le $PlanTimeoutSeconds) { return }
        Stop-PlanWorker -Status 'timeout'
        return
    }
    $code = -1
    try { $code = [int]$script:planProc.ExitCode } catch { }
    $script:planProc = $null
    $script:planWatch = $null
    $lines = @()
    if (($code -eq 0) -and ((Read-FileText $script:planOut) -match '(?s)===PLAN===\s*(.*)$')) { $lines = ConvertFrom-GamePlan -Text $matches[1] -Data $Data -MyTeam $MyTeam }
    $rid = $script:planRequestId
    $script:planRequestId = ''
    if (-not $lines.Count) {
        $reason = 'incomplete plan'
        if ($code -ne 0) { $reason = "exit code $code" }
        Complete-Inference -RequestId $rid -Status 'failed' -Data @{ reason = $reason }
        Write-Host "[$script:ts] Game plan failed ($reason)." -ForegroundColor Red
        return
    }
    Complete-Inference -RequestId $rid -Status 'ok'
    $script:planLines = $lines
    $script:planText = (($lines | ForEach-Object { "$($_.label): $($_.text)" }) -join "`r`n")
    Publish-GamePlan
    $null = Send-TimelineEvent -Kind 'advice' -AdviceKind 'note' -Text $script:planText -RequestId $rid -GameTime $script:planGameTime -Data @{ type = 'game_plan'; role = $script:myPosition }
    Write-Host $script:planText -ForegroundColor Green
}

function Stop-PlanWorker {
    param([string]$Status = 'cancelled')
    if (-not $script:planProc) { return }
    Complete-Inference -RequestId $script:planRequestId -Status $Status -Data @{ reason = $Status }
    $script:planRequestId = ''
    Stop-ProcessTree $script:planProc
    $script:planProc = $null
    $script:planWatch = $null
}

function Get-LocalAlertCandidates {
    param($Data, $ActivePlayer, $Me, [double]$GameTime, $NextObjective)
    $candidates = New-Object 'System.Collections.Generic.List[object]'
    $myTeam = ''
    if ($Me) { $myTeam = "$($Me.team)" }
    if (-not $myTeam) { $myTeam = "$($ActivePlayer.team)" }

    # Teamfight burst: only actual ChampionKill events from the current 10s window.
    $recentKills = @()
    if ($Data.events -and $Data.events.Events) {
        foreach ($event in $Data.events.Events) {
            if ("$($event.EventName)" -ne 'ChampionKill') { continue }
            try { $eventTime = [double]$event.EventTime } catch { continue }
            if (($eventTime -le $GameTime) -and (($GameTime - $eventTime) -le 10.0)) {
                $recentKills += $event
            }
        }
    }
    if ($recentKills.Count -ge 3) {
        # Count losses by victim: towers and monsters can also be the killer.
        $ourLosses = 0
        $enemyLosses = 0
        foreach ($event in $recentKills) {
            foreach ($player in $Data.allPlayers) {
                if (Test-AlertPlayerName -Player $player -Name "$($event.VictimName)") {
                    if ($myTeam -and ("$($player.team)" -eq $myTeam)) { $ourLosses++ }
                    elseif ($myTeam) { $enemyLosses++ }
                    break
                }
            }
        }
        $fightText = 'even fight - check who is still alive before you commit again.'
        if ($enemyLosses -gt $ourLosses) { $fightText = 'you have the numbers - take an objective or tower before they respawn.' }
        elseif ($ourLosses -gt $enemyLosses) { $fightText = 'you are outnumbered - avoid the next fight until allies respawn.' }
        $candidates.Add([pscustomobject]@{
            Detector = 'teamfight_burst'; BasePriority = 90; Category = 'macro'
            Text = ("[DERIVED] {0} enemies and {1} allies died in 10s: {2}" -f $enemyLosses, $ourLosses, $fightText)
        })
    }

    # Objective spawn window is derived from the existing objective model.
    # Show the spawn clock, not seconds left: the alert stays visible for 30s.
    if ($NextObjective -and ([double]$NextObjective.SecondsLeft -ge 0) -and ([double]$NextObjective.SecondsLeft -le 45)) {
        $spawnClock = Format-GameClock ($GameTime + [double]$NextObjective.SecondsLeft)
        if ("$($NextObjective.Kind)" -eq 'baron') {
            $candidates.Add([pscustomobject]@{
                Detector = 'baron_spawn'; BasePriority = 88; Category = 'objectives'
                Text = ("[DERIVED] Baron spawns at {0} - get in position now or trade elsewhere on the map." -f $spawnClock)
            })
        } elseif (("$($NextObjective.Kind)" -eq 'dragon') -or ("$($NextObjective.Kind)" -eq 'elder')) {
            $objectiveName = 'Dragon'
            $soulNote = ''
            if ("$($NextObjective.Kind)" -eq 'elder') { $objectiveName = 'Elder Dragon' }
            elseif ($myTeam) {
                $drakes = Get-DragonObjectiveState -Data $Data
                $mine = $drakes.OrderElems; $theirs = $drakes.ChaosElems
                if ($myTeam -eq 'CHAOS') { $mine = $drakes.ChaosElems; $theirs = $drakes.OrderElems }
                $point = 3
                if (($mine -eq $point) -and ($theirs -eq $point)) { $soulNote = ' and gives Dragon Soul to either team' }
                elseif ($theirs -eq $point) { $soulNote = ' and would give the enemy Dragon Soul' }
                elseif ($mine -eq $point) { $soulNote = ' and would give your team Dragon Soul' }
            }
            $candidates.Add([pscustomobject]@{
                Detector = 'dragon_spawn'; BasePriority = 82; Category = 'objectives'
                Text = ("[DERIVED] {0} spawns at {1}{2} - get in position now or trade elsewhere on the map." -f $objectiveName, $spawnClock, $soulNote)
            })
        }
    }

    # Current unspent gold is directly exposed by activePlayer.
    $gold = $null
    if ($ActivePlayer -and ($null -ne $ActivePlayer.currentGold)) {
        try { $gold = [int][math]::Floor([double]$ActivePlayer.currentGold) } catch { $gold = $null }
    }
    $meDead = ($Me -and ($Me.isDead -eq $true))
    if ($null -ne $gold) {
        if ($meDead -and ($gold -ge 1300)) {
            $candidates.Add([pscustomobject]@{
                Detector = 'unspent_gold'; BasePriority = 75; Category = 'reset_timing'
                Text = ("[DERIVED] {0}g unspent - buy before you respawn." -f $gold)
            })
        } elseif ($gold -ge 2500) {
            $candidates.Add([pscustomobject]@{
                Detector = 'unspent_gold'; BasePriority = 75; Category = 'reset_timing'
                Text = ("[DERIVED] {0}g unspent - recall window for a major buy." -f $gold)
            })
        } elseif ($gold -ge 1300) {
            $candidates.Add([pscustomobject]@{
                Detector = 'unspent_gold'; BasePriority = 75; Category = 'reset_timing'
                Text = ("[DERIVED] {0}g unspent - recall window for a component buy." -f $gold)
            })
        }
    }

    # Find the direct role opponent only when both teams and positions are observed.
    $opponent = $null
    if ($Me -and $script:myPosition) {
        foreach ($player in $Data.allPlayers) {
            if (($player.position -ieq $script:myPosition) -and $myTeam -and ("$($player.team)" -ne $myTeam)) {
                $opponent = $player
                break
            }
        }
    }

    # Level alert fires only on an observed transition, never on first attachment.
    $level = $null
    if ($Me -and ($null -ne $Me.level)) { try { $level = [int]$Me.level } catch { } }
    if (($null -eq $level) -and $ActivePlayer -and ($null -ne $ActivePlayer.level)) {
        try { $level = [int]$ActivePlayer.level } catch { }
    }
    $keyLevels = @(2, 3, 6, 9, 11, 16)
    if (($null -ne $level) -and ($level -gt [int]$script:lastAlertLevel) -and ($keyLevels -contains [int]$level)) {
        # Only a level lead is actionable. Equal or lower levels are not a window.
        $theirLevel = $null
        if ($opponent -and ($null -ne $opponent.level)) { try { $theirLevel = [int]$opponent.level } catch { } }
        $levelText = ("[DERIVED] Level {0} reached - your level-spike timing is live." -f $level)
        if ($null -ne $theirLevel) { $levelText = ("[DERIVED] You are level {0} and {1} is level {2} - short window to trade or contest before they catch up." -f $level, $opponent.championName, $theirLevel) }
        if (($null -eq $theirLevel) -or ($theirLevel -lt $level)) {
            $candidates.Add([pscustomobject]@{
                Detector = 'level_spike'; BasePriority = 72; Category = 'trading'; Text = $levelText
            })
        }
    }
    if ($null -ne $level) { $script:lastAlertLevel = [int]$level }

    # The same the other way round, for the levels that unlock or improve an ultimate.
    $foeLevel = $null
    if ($opponent -and ($null -ne $opponent.level)) { try { $foeLevel = [int]$opponent.level } catch { } }
    if (($null -ne $foeLevel) -and ($null -ne $level)) {
        if (($script:lastOpponentLevel -gt 0) -and ($foeLevel -gt $script:lastOpponentLevel) -and ($foeLevel -gt $level) -and (@(6, 11, 16) -contains $foeLevel)) {
            $candidates.Add([pscustomobject]@{
                Detector = 'level_spike'; BasePriority = 72; Category = 'trading'; Cooldown = 60.0
                Text = ("[DERIVED] {0} is level {1} first and you are level {2}: avoid an even 1v1 until you catch up." -f $opponent.championName, $foeLevel, $level)
            })
        }
        $script:lastOpponentLevel = $foeLevel
    }

    $spike = Get-SpikeCandidate -Me $Me -Opponent $opponent -GameTime $GameTime
    if ($spike) { $candidates.Add($spike) }

    # Enemy item completions: new scoreboard inventory entries with an observed price.
    foreach ($player in $Data.allPlayers) {
        if (-not $myTeam -or ("$($player.team)" -eq $myTeam) -or -not $player.items) { continue }
        foreach ($item in $player.items) {
            $identity = Get-AlertItemIdentity -Player $player -Item $item
            if (-not $identity -or $script:seenEnemyItemKeys.ContainsKey($identity)) { continue }
            $script:seenEnemyItemKeys[$identity] = $true
            $price = $null
            if ($null -ne $item.price) { try { $price = [double]$item.price } catch { } }
            elseif ($null -ne $item.totalGold) { try { $price = [double]$item.totalGold } catch { } }
            if (($null -ne $price) -and ($price -ge 2500)) {
                $itemName = "$($item.displayName)"
                if (-not $itemName) { $itemName = "item $($item.itemID)" }
                $enemyName = "$($player.championName)"
                $candidates.Add([pscustomobject]@{
                    Detector = 'enemy_item_completed'; BasePriority = 70; Category = 'trading'
                    Text = ("[DERIVED] {0} completed {1} (at least 2,500g)." -f $enemyName, $itemName)
                })
            }
        }
    }

    # Direct role-opponent death is event-based; self-death remains New-DeathRecord's job.
    # Only a death from the last 20s counts; older kills stay in the event list all game.
    if ($opponent -and $Data.events -and $Data.events.Events) {
        $opponentDeath = -1.0
        foreach ($event in $Data.events.Events) {
            if ("$($event.EventName)" -ne 'ChampionKill') { continue }
            try { $eventTime = [double]$event.EventTime } catch { continue }
            if (($eventTime -gt $GameTime) -or (($GameTime - $eventTime) -gt 20.0)) { continue }
            $victim = "$($event.VictimName)"
            if ((Test-AlertPlayerName -Player $opponent -Name $victim) -and (-not (Test-IsVictimMe $victim))) {
                if ($eventTime -gt $opponentDeath) { $opponentDeath = $eventTime }
            }
        }
        if ($opponentDeath -ge 0) {
            $back = ''
            $respawn = 0.0
            if ($null -ne $opponent.respawnTimer) { try { $respawn = [double]$opponent.respawnTimer } catch { $respawn = 0.0 } }
            if (($opponent.isDead -eq $true) -and ($respawn -gt 0)) { $back = (", back at {0}" -f (Format-GameClock ($GameTime + $respawn))) }
            $who = 'Your lane opponent'
            $use = 'push, roam or reset before they return.'
            if ($script:myPosition -ieq 'JUNGLE') {
                $who = 'Enemy jungler'
                $use = 'look for an objective or gank; invade only if the camp is visibly up and your exit is safe.'
            }
            $candidates.Add([pscustomobject]@{
                Detector = 'role_opponent_died'; BasePriority = 70; Category = 'macro'
                Text = ("[DERIVED] {0} {1} died at {2}{3} - {4}" -f $who, $opponent.championName, (Format-GameClock $opponentDeath), $back, $use)
            })
        }
    }

    # CS comparison requires a confirmed direct role opponent and observed scoreboard values.
    if ($opponent -and ($GameTime -ge 120) -and $Me.scores -and $opponent.scores) {
        $myCs = $null
        $enemyCs = $null
        # Smaller gaps are timing noise: one camp is 4 CS and one wave is 6 or 7.
        $csGap = 10
        if ($script:myPosition -ieq 'JUNGLE') { $csGap = 12 }
        try { $myCs = [int]$Me.scores.creepScore; $enemyCs = [int]$opponent.scores.creepScore } catch { }
        if (($null -ne $myCs) -and ($null -ne $enemyCs) -and (($enemyCs - $myCs) -ge $csGap) -and ($script:myPosition -ine 'UTILITY')) {
            $csUse = 'collect the next wave before you roam.'
            if ($script:myPosition -ieq 'JUNGLE') { $csUse = 'clear your next camps before you force a gank.' }
            $candidates.Add([pscustomobject]@{
                Detector = 'cs_behind_opponent'; BasePriority = 45; Category = 'wave_management'
                Text = ("[DERIVED] CS {0} vs {1} ({2}), {3} behind - {4}" -f $myCs, $enemyCs, $opponent.championName, ($enemyCs - $myCs), $csUse)
            })
        }
    }

    foreach ($situation in (Get-SituationCandidates -Data $Data -ActivePlayer $ActivePlayer -Me $Me -GameTime $GameTime)) { $candidates.Add($situation) }
    $deadNow = ($Me -and ($Me.isDead -eq $true))
    if ($script:wasDead -and $Me -and -not $deadNow) {
        $call = Get-RespawnCall -Data $Data -Me $Me -GameTime $GameTime
        if ($call) { $candidates.Add($call) }
    }
    $script:wasDead = $deadNow
    $kept = Remove-ConflictingAlerts -Candidates $candidates.ToArray() -Me $Me -NextObjective $NextObjective
    return ,@($kept)
}

function Test-QuietAlert {
    # Quiet mode keeps only calls that can change the next minute.
    param($Candidate)
    if ($Candidate.Detector -in @('respawn_call', 'numbers_advantage', 'outnumbered', 'objective_uncontested_smite', 'objective_prep', 'baron_buff', 'baron_spawn', 'dragon_spawn')) { return $true }
    return (($Candidate.Detector -eq 'unspent_gold') -and ("$($Candidate.Text)" -match 'major buy|before you respawn'))
}

function Select-LocalAlert {
    param($Candidates, [double]$GameTime, [switch]$Quiet)
    $now = Get-ElapsedSeconds
    $sinceLast = $now - [double]$script:lastAlertAtSec
    if ($Quiet -and ($sinceLast -lt 40)) { return $null }
    $eligible = @()
    foreach ($candidate in $Candidates) {
        if ($Quiet -and -not (Test-QuietAlert $candidate)) { continue }
        $cooling = $false
        $cooldown = $script:AlertCooldownSeconds
        if ($null -ne $candidate.Cooldown) { $cooldown = [double]$candidate.Cooldown }
        foreach ($entry in $script:alertHistory) {
            if (($entry.Detector -eq $candidate.Detector) -and (($now - [double]$entry.FiredAtSec) -lt $cooldown)) {
                $cooling = $true
                break
            }
        }
        if ($cooling) { continue }
        $profile = Get-AlertPhaseProfile -GameTime $GameTime -Category $candidate.Category
        $candidate | Add-Member -NotePropertyName Phase -NotePropertyValue $profile.Phase -Force
        $candidate | Add-Member -NotePropertyName PhaseMultiplier -NotePropertyValue $profile.Weight -Force
        $candidate | Add-Member -NotePropertyName PriorityScore -NotePropertyValue ([math]::Round(([double]$candidate.BasePriority * [double]$profile.Weight), 2)) -Force
        $eligible += $candidate
    }
    if ($eligible.Count -eq 0) { return $null }
    $winner = $eligible | Sort-Object -Property @{ Expression = 'PriorityScore'; Descending = $true }, @{ Expression = 'BasePriority'; Descending = $true }, @{ Expression = 'Detector'; Descending = $false } | Select-Object -First 1
    # Give the current alert time to be read unless the new one matters more.
    if (($sinceLast -lt 12) -and ([double]$winner.PriorityScore -le [double]$script:lastAlertScore)) { return $null }
    $script:lastAlertAtSec = $now
    $script:lastAlertScore = [double]$winner.PriorityScore
    $script:alertHistory.Add([pscustomobject]@{ Detector = $winner.Detector; FiredAtSec = $now; GameTime = $GameTime })
    if ($winner.Detector -eq 'respawn_call') {
        # It already says who is missing, so the plain numbers alerts would repeat it.
        foreach ($same in @('numbers_advantage', 'outnumbered')) { $script:alertHistory.Add([pscustomobject]@{ Detector = $same; FiredAtSec = $now; GameTime = $GameTime }) }
    }
    while ($script:alertHistory.Count -gt $script:AlertHistoryLimit) { $script:alertHistory.RemoveAt(0) }
    return $winner
}

function Test-SamePlayer {
    param($A, $B)
    if (-not $A -or -not $B) { return $false }
    $aFull = "$($A.riotId)"; $bFull = "$($B.riotId)"
    if ($aFull -and $bFull) { return ($aFull -ieq $bFull) }
    if ($A.riotIdGameName -and $B.riotIdGameName) {
        if ($A.riotIdTagLine -and $B.riotIdTagLine) {
            return (($A.riotIdGameName -ieq $B.riotIdGameName) -and ($A.riotIdTagLine -ieq $B.riotIdTagLine))
        }
        return ($A.riotIdGameName -ieq $B.riotIdGameName)
    }
    $aS = "$($A.summonerName)"; $bS = "$($B.summonerName)"
    if ($aS -and $bS) { return ($aS -ieq $bS) }
    return $false
}

function Test-IsVictimMe {
    param([string]$Victim)
    if (-not $Victim) { return $false }
    if ($script:myName -and ($Victim -ieq $script:myName)) { return $true }
    if ($script:myGameName -and ($Victim -ieq $script:myGameName)) { return $true }
    if ($script:myGameName -and $script:myTagLine -and ($Victim -ieq ("{0}#{1}" -f $script:myGameName, $script:myTagLine))) { return $true }
    if ($script:myGameName -and ($Victim -like ($script:myGameName + '#*'))) { return $true }
    if ($script:myName -and ($script:myName -notlike '*#*') -and ($Victim -like ($script:myName + '#*'))) { return $true }
    return $false
}

function Get-EventKey {
    param($E)
    if ($null -ne $E.EventID -and "$($E.EventID)" -ne '') { return "id:$($E.EventID)" }
    return ("t:{0}|k:{1}|v:{2}" -f $E.EventTime, $E.KillerName, $E.VictimName)
}

function Format-GameClock {
    param([double]$Time)
    $total = [int][math]::Floor($Time)
    if ($total -lt 0) { $total = 0 }
    return ('{0}:{1:00}' -f [int][math]::Floor($total / 60), ($total % 60))
}

function Get-PlayerLabel {
    param($P)
    $full = "$($P.riotId)"
    if (-not $full) {
        if ($P.riotIdGameName -and $P.riotIdTagLine) { $full = "$($P.riotIdGameName)#$($P.riotIdTagLine)" }
        elseif ($P.riotIdGameName) { $full = "$($P.riotIdGameName)" }
        elseif ($P.summonerName) { $full = "$($P.summonerName)" }
    }
    return $full
}

function Test-KillerIsChampion {
    param($Data, [string]$Killer)
    if (-not $Killer) { return $false }
    if (-not $Data -or -not $Data.allPlayers) { return $false }
    foreach ($p in $Data.allPlayers) {
        foreach ($n in @((Get-PlayerLabel $p), "$($p.riotIdGameName)", "$($p.summonerName)")) {
            $n = "$n"
            if ($n -and ($n -ieq $Killer)) { return $true }
        }
    }
    return $false
}

function Get-EventText {
    param($Event)
    if (-not $Event) { return '' }
    $t = Format-GameClock ([double]$Event.EventTime)
    switch ("$($Event.EventName)") {
        'ChampionKill' { return ("{0} K {1}>{2}" -f $t, $Event.KillerName, $Event.VictimName) }
        'DragonKill' { return ("{0} Drg {1} {2}" -f $t, $Event.DragonType, $Event.KillerName) }
        'BaronKill' { return ("{0} Baron {1}" -f $t, $Event.KillerName) }
        'HeraldKill' { return ("{0} Herald {1}" -f $t, $Event.KillerName) }
        'HordeKill' { return ("{0} Grubs {1}" -f $t, $Event.KillerName) }
        'FirstBlood' { return ("{0} FirstBlood {1}" -f $t, $Event.Recipient) }
        'TurretKilled' {
            $side = '?'
            $tk = "$($Event.TurretKilled)"
            if ($tk -like '*TOrder*') { $side = 'O' } elseif ($tk -like '*TChaos*') { $side = 'C' }
            return ("{0} Turret {1} {2}" -f $t, $side, $Event.KillerName)
        }
        'InhibKilled' {
            $side = '?'
            $ik = "$($Event.InhibKilled)"
            if ($ik -like '*TOrder*') { $side = 'O' } elseif ($ik -like '*TChaos*') { $side = 'C' }
            return ("{0} Inhib {1} {2}" -f $t, $side, $Event.KillerName)
        }
        default { return '' }
    }
}

function Get-ChampionOf {
    param([string]$Name)
    $row = $script:roster[$Name.ToLowerInvariant()]
    if ($row -and $row.Champ) { return $row.Champ }
    return $Name
}

function Update-Roster {
    # Player name to champion and team, so stored events can say who gained what.
    param($Data)
    $script:roster = @{}
    $script:rosterTeam = ''
    foreach ($p in $Data.allPlayers) {
        foreach ($name in @((Get-PlayerLabel $p), "$($p.riotId)", "$($p.riotIdGameName)", "$($p.summonerName)")) {
            if ($name) { $script:roster[$name.ToLowerInvariant()] = @{ Champ = "$($p.championName)"; Team = "$($p.team)" } }
        }
        if (Test-SamePlayer $p $Data.activePlayer) { $script:rosterTeam = "$($p.team)" }
    }
}

function Get-EventFacts {
    # Champion names and the side that gained. Empty values mean unknown.
    param($Event)
    $facts = @{ side = ''; actor = ''; target = '' }
    $actor = $script:roster["$($Event.KillerName)".ToLowerInvariant()]
    $target = $script:roster["$($Event.VictimName)".ToLowerInvariant()]
    $winner = ''
    if ($actor) { $facts.actor = $actor.Champ; $winner = $actor.Team }
    if ($target) {
        $facts.target = $target.Champ
        # A tower or monster can also be the killer, so the victim decides the side.
        if ($target.Team -eq 'ORDER') { $winner = 'CHAOS' } elseif ($target.Team -eq 'CHAOS') { $winner = 'ORDER' }
    }
    $structure = "$($Event.TurretKilled)$($Event.InhibKilled)"
    if ($structure -match 'TOrder|_T1_') { $winner = 'CHAOS' } elseif ($structure -match 'TChaos|_T2_') { $winner = 'ORDER' }
    if ($winner -and $script:rosterTeam) { if ($winner -eq $script:rosterTeam) { $facts.side = 'mine' } else { $facts.side = 'enemy' } }
    return $facts
}

function Add-GameEvent {
    param($Event)
    if (-not $Event) { return }
    if (-not "$($Event.EventName)") { return }
    if (("$($Event.EventName)" -eq 'GameEnd') -and ("$($Event.Result)" -in @('Win', 'Lose'))) { $script:gameResult = "$($Event.Result)".ToLowerInvariant() }
    $key = Get-EventKey $Event
    if ($script:eventKeys.ContainsKey($key)) { return }
    $script:eventKeys[$key] = $true
    $text = Get-EventText $Event
    if (-not $text) { return }
    # The AI gets champions, not player names: names mean nothing without a lookup.
    $named = $Event | Select-Object *
    foreach ($field in @('KillerName', 'VictimName', 'Recipient')) { if ("$($named.$field)") { $named.$field = Get-ChampionOf "$($named.$field)" } }
    $script:eventHistory.Add([pscustomobject]@{ Key = $key; Time = [double]$Event.EventTime; Text = (Get-EventText $named) })
    $eventName = "$($Event.EventName)"
    $facts = Get-EventFacts $Event
    if ($eventName -eq 'ChampionKill') {
        $script:forceTick = $true
        $null = Send-TimelineEvent -Kind 'kill' -Label $text -Data @{ killer = "$($Event.KillerName)"; victim = "$($Event.VictimName)"; eventTime = [double]$Event.EventTime; side = $facts.side; actor = $facts.actor; target = $facts.target } -GameTime ([double]$Event.EventTime)
    } elseif ($eventName -in @('DragonKill', 'BaronKill', 'HeraldKill', 'HordeKill')) {
        $script:forceTick = $true
        $null = Send-TimelineEvent -Kind 'objective_taken' -Label $text -Data @{ eventName = $eventName; killer = "$($Event.KillerName)"; eventTime = [double]$Event.EventTime; side = $facts.side; actor = $facts.actor; dragonType = "$($Event.DragonType)" } -GameTime ([double]$Event.EventTime)
    } elseif ($eventName -in @('TurretKilled', 'InhibKilled')) {
        $script:forceTick = $true
        $structureName = "$($Event.TurretKilled)"
        if ($eventName -eq 'InhibKilled') { $structureName = "$($Event.InhibKilled)" }
        $null = Send-TimelineEvent -Kind 'structure_taken' -Label $text -Data @{ eventName = $eventName; structure = $structureName; eventTime = [double]$Event.EventTime; side = $facts.side; actor = $facts.actor; target = $facts.target } -GameTime ([double]$Event.EventTime)
    }
    while ($script:eventHistory.Count -gt $script:EventHistoryLimit) { $script:eventHistory.RemoveAt(0) }
}

function Add-GameEvents {
    param($Data)
    if (-not $Data.events -or -not $Data.events.Events) { return }
    Update-Roster -Data $Data
    foreach ($e in $Data.events.Events) { Add-GameEvent -Event $e }
}

function Get-ItemCounts {
    param($Ids)
    $counts = @{}
    foreach ($id in @($Ids)) {
        $k = "$id"
        if ($k -eq '' -or $k -eq '0') { continue }
        if ($counts.ContainsKey($k)) { $counts[$k] = [int]$counts[$k] + 1 } else { $counts[$k] = 1 }
    }
    return $counts
}

function Format-SnapshotLine {
    param($S)
    $level = '?'
    if ($null -ne $S.Level) { $level = "L$($S.Level)" }
    $k = '?'; if ($null -ne $S.K) { $k = "$($S.K)" }
    $d = '?'; if ($null -ne $S.D) { $d = "$($S.D)" }
    $a = '?'; if ($null -ne $S.A) { $a = "$($S.A)" }
    $cs = '?'; if ($null -ne $S.CS) { $cs = "CS$($S.CS)" }
    $gold = '?g'; if ($null -ne $S.Gold) { $gold = "$($S.Gold)g" }
    $items = '-'
    $counts = Get-ItemCounts $S.Items
    if ($counts.Count) {
        $items = (($counts.Keys | Sort-Object { [int]$_ } | ForEach-Object { "$($_)x$($counts[$_])" }) -join ',')
    }
    return ("t={0} {1} {2}/{3}/{4} {5} {6} items:{7}" -f (Format-GameClock ([double]$S.GameTime)), $level, $k, $d, $a, $cs, $gold, $items)
}

function Add-GameSnapshot {
    param($Data, [double]$GameTime, [int]$Seq)
    $ap = $Data.activePlayer
    $me = $null
    foreach ($p in $Data.allPlayers) { if (Test-SamePlayer $p $ap) { $me = $p; break } }
    $gold = $null
    if ($ap -and ($null -ne $ap.currentGold)) {
        try { $gold = [int][math]::Round([double]$ap.currentGold) } catch { $gold = $null }
    }
    $level = $null
    if ($me -and ($null -ne $me.level)) { try { $level = [int]$me.level } catch { $level = $null } }
    if (($null -eq $level) -and $ap -and ($null -ne $ap.level)) { try { $level = [int]$ap.level } catch { } }
    $k = Get-PStat $me 'kills'
    $d = Get-PStat $me 'deaths'
    $a = Get-PStat $me 'assists'
    $cs = Get-PStat $me 'creepScore'
    $itemIds = @()
    if ($me -and $me.items) {
        foreach ($it in $me.items) {
            $id = 0
            if ($null -ne $it.itemID) { try { $id = [int]$it.itemID } catch { $id = 0 } }
            if ($id -gt 0) { $itemIds += $id }
        }
    }
    $snap = [pscustomobject]@{
        GameTime = [double]$GameTime
        Seq = [int]$Seq
        Gold = $gold
        Level = $level
        K = $k
        D = $d
        A = $a
        CS = $cs
        Items = @($itemIds)
    }
    $script:snapHistory.Add($snap)
    while ($script:snapHistory.Count -gt $script:SnapHistoryLimit) { $script:snapHistory.RemoveAt(0) }
    if ($script:snapHistory.Count -ge 2) {
        $priorSnapshot = $script:snapHistory[$script:snapHistory.Count - 2]
        if (($null -ne $priorSnapshot.Level) -and ($null -ne $level) -and ([int]$level -gt [int]$priorSnapshot.Level)) {
            $levelDelta = [int]$level - [int]$priorSnapshot.Level
            $script:forceTick = $true
            $null = Send-TimelineEvent -Kind 'level_up' -Label ("level increased to {0}" -f $level) -Data @{ previousLevel = [int]$priorSnapshot.Level; currentLevel = [int]$level; delta = $levelDelta } -GameTime $GameTime
        }
        $priorGold = $script:snapHistory[$script:snapHistory.Count - 2].Gold
        if (($null -ne $priorGold) -and ($null -ne $gold) -and (([int]$gold - [int]$priorGold) -ge 250)) {
            $deltaGold = [int]$gold - [int]$priorGold
            $script:forceTick = $true
            $null = Send-TimelineEvent -Kind 'gold_spike' -Label ("spendable gold +{0}" -f $deltaGold) -Data @{ delta = $deltaGold; currentGold = [int]$gold } -GameTime $GameTime
        }
    }
}

function Add-JungleSnapshot {
    param($Data, [double]$GameTime)
    $myTeam = ''
    foreach ($p in $Data.allPlayers) { if (Test-SamePlayer $p $Data.activePlayer) { $myTeam = "$($p.team)"; break } }
    if (-not $myTeam) { return }
    foreach ($p in $Data.allPlayers) {
        if (("$($p.position)" -ne 'JUNGLE') -or ("$($p.team)" -eq $myTeam)) { continue }
        # The Live Client reports CS under player.scores, which Get-PStat handles.
        $cs = $null
        $rawCs = Get-PStat $p 'creepScore'
        if ($null -ne $rawCs) { try { $cs = [int]$rawCs } catch { } }
        $level = $null
        if ($null -ne $p.level) { try { $level = [int]$p.level } catch { } }
        $script:jungleHistory.Add([pscustomobject]@{ Time = [double]$GameTime; Champion = "$($p.championName)"; CS = $cs; Level = $level })
        while ($script:jungleHistory.Count -gt 36) { $script:jungleHistory.RemoveAt(0) }
        break
    }
}

function Get-JunglerLastSeen {
    # Last kill, tower or objective the enemy jungler took part in. This is not a
    # position. Mirrors jungler_last_seen in ui/server.py.
    param($Data, [double]$GameTime)
    $team = ''
    foreach ($p in $Data.allPlayers) { if (Test-SamePlayer $p $Data.activePlayer) { $team = "$($p.team)"; break } }
    $found = @($Data.allPlayers | Where-Object { ("$($_.position)" -eq 'JUNGLE') -and $team -and ("$($_.team)" -ne $team) })
    if (($found.Count -ne 1) -or -not $Data.events) { return $null }
    $jungler = $found[0]
    $seen = $null
    foreach ($e in $Data.events.Events) {
        try { $t = [double]$e.EventTime } catch { continue }
        if (($t -gt $GameTime) -or ($seen -and ($t -lt $seen.Time))) { continue }
        $tookPart = $false
        foreach ($n in (@("$($e.KillerName)") + @($e.Assisters))) { if (Test-AlertPlayerName -Player $jungler -Name "$n") { $tookPart = $true } }
        $what = ''
        switch ("$($e.EventName)") {
            'ChampionKill' {
                if (Test-AlertPlayerName -Player $jungler -Name "$($e.VictimName)") { $what = 'died' }
                elseif ($tookPart) {
                    $what = 'kill on an ally'
                    foreach ($p in $Data.allPlayers) { if (Test-AlertPlayerName -Player $p -Name "$($e.VictimName)") { $what = "kill on $($p.championName)"; break } }
                }
            }
            'DragonKill' { if ($tookPart) { $what = 'Dragon' } }
            'BaronKill' { if ($tookPart) { $what = 'Baron' } }
            'HeraldKill' { if ($tookPart) { $what = 'Herald' } }
            'HordeKill' { if ($tookPart) { $what = 'Grubs' } }
            { $_ -in @('TurretKilled', 'InhibKilled') } {
                if ($tookPart) {
                    $what = 'side lane '
                    if ("$($e.TurretKilled)$($e.InhibKilled)" -cmatch '_C_|_L1_') { $what = 'mid ' }
                    if ("$($e.EventName)" -eq 'TurretKilled') { $what += 'tower' } else { $what += 'inhibitor' }
                }
            }
        }
        if ($what) { $seen = @{ Time = $t; What = $what } }
    }
    return $seen
}

function Get-JungleTempoBlock {
    $latest = $null
    if ($script:jungleHistory.Count) { $latest = $script:jungleHistory[$script:jungleHistory.Count - 1] }
    if (-not $latest) { return '' }
    $prior = $null
    for ($i = $script:jungleHistory.Count - 2; $i -ge 0; $i--) {
        $candidate = $script:jungleHistory[$i]
        if (($candidate.Champion -eq $latest.Champion) -and (([double]$latest.Time - [double]$candidate.Time) -ge 20)) { $prior = $candidate; break }
    }
    $line = "Enemy jungler observed: $($latest.Champion)"
    if (($null -ne $latest.Level) -and ($null -ne $latest.CS)) { $line += " L$($latest.Level), CS$($latest.CS)" }
    if ($prior) {
        $delta = @()
        if (($null -ne $prior.CS) -and ($null -ne $latest.CS)) { $delta += ("CS {0:+0;-0;0}" -f ([int]$latest.CS - [int]$prior.CS)) }
        if (($null -ne $prior.Level) -and ($null -ne $latest.Level)) { $delta += ("level {0:+0;-0;0}" -f ([int]$latest.Level - [int]$prior.Level)) }
        if ($delta.Count) { $line += ("; observed delta over {0}s: {1}" -f [int]([double]$latest.Time - [double]$prior.Time), ($delta -join ', ')) }
    }
    $seen = $script:junglerSeen
    if ($seen) { $line += ("; last seen at {0} ({1}s before this data): {2}. Position since then is unknown" -f (Format-GameClock $seen.Time), [int]([double]$latest.Time - $seen.Time), $seen.What) }
    return ([Environment]::NewLine + '=== ENEMY JUNGLE TRACKING (observed data only) ===' + [Environment]::NewLine + $line + [Environment]::NewLine + 'CS is not camp count and does not reveal side/position. Treat route or next-play conclusions as PREDICTION with confidence and evidence; never infer confirmed camp clears or vision.')
}

function Get-PreDeathWindow {
    param([double]$Time)
    $start = $Time - $script:PreDeathWindowSeconds
    $snaps = @($script:snapHistory | Where-Object { ([double]$_.GameTime -ge $start) -and ([double]$_.GameTime -le ($Time + 0.001)) })
    if (-not $snaps.Count) { $snaps = @($script:snapHistory | Select-Object -Last 1) }
    if (-not $snaps.Count) { return '' }
    $lines = @()
    foreach ($s in $snaps) { $lines += (Format-SnapshotLine $s) }
    if ($snaps.Count -ge 2) {
        $first = $snaps[0]
        $last = $snaps[$snaps.Count - 1]
        $delta = @()
        if (($null -ne $first.Level) -and ($null -ne $last.Level)) { $delta += ("level {0:+0;-0;0}" -f ([int]$last.Level - [int]$first.Level)) }
        if (($null -ne $first.Gold) -and ($null -ne $last.Gold)) { $delta += ("gold {0:+0;-0;0}" -f ([int]$last.Gold - [int]$first.Gold)) }
        if (($null -ne $first.CS) -and ($null -ne $last.CS)) { $delta += ("CS {0:+0;-0;0}" -f ([int]$last.CS - [int]$first.CS)) }
        $fk = 0; if ($null -ne $first.K) { $fk = [int]$first.K }
        $fd = 0; if ($null -ne $first.D) { $fd = [int]$first.D }
        $fa = 0; if ($null -ne $first.A) { $fa = [int]$first.A }
        $lk = 0; if ($null -ne $last.K) { $lk = [int]$last.K }
        $ld = 0; if ($null -ne $last.D) { $ld = [int]$last.D }
        $la = 0; if ($null -ne $last.A) { $la = [int]$last.A }
        $delta += ("KDA {0:+0;-0;0}/{1:+0;-0;0}/{2:+0;-0;0}" -f ($lk - $fk), ($ld - $fd), ($la - $fa))
        $firstCounts = Get-ItemCounts $first.Items
        $lastCounts = Get-ItemCounts $last.Items
        $itemKeys = @{}
        foreach ($key in $firstCounts.Keys) { $itemKeys[$key] = $true }
        foreach ($key in $lastCounts.Keys) { $itemKeys[$key] = $true }
        $itemDelta = @()
        foreach ($key in ($itemKeys.Keys | Sort-Object { [int]$_ })) {
            $was = 0; if ($firstCounts.ContainsKey($key)) { $was = [int]$firstCounts[$key] }
            $now = 0; if ($lastCounts.ContainsKey($key)) { $now = [int]$lastCounts[$key] }
            $diff = $now - $was
            if ($diff -gt 0) { $itemDelta += ("$key+$diff") } elseif ($diff -lt 0) { $itemDelta += ("$key$diff") }
        }
        if ($itemDelta.Count) { $delta += ("items " + ($itemDelta -join ',')) }
        $lines += ("DELTA(" + (Format-GameClock ([double]$first.GameTime)) + "->" + (Format-GameClock ([double]$last.GameTime)) + "): " + ($delta -join ', '))
    }
    $evLines = @()
    foreach ($ev in ($script:eventHistory | Where-Object { [double]$_.Time -le ($Time + 0.001) } | Select-Object -Last $script:PreDeathEventLimit)) {
        $evLines += $ev.Text
    }
    if ($evLines.Count) { $lines += ("EVENTS: " + ($evLines -join ' | ')) }
    return (($lines -join "`r`n"))
}

function ConvertFrom-DeathReport {
    param([string]$Text)
    $facts = New-Object 'System.Collections.Generic.List[string]'
    $hypotheses = New-Object 'System.Collections.Generic.List[string]'
    $now = ''
    $next = ''
    $doNow = ''
    $died = ''
    $bucket = ''
    foreach ($rawLine in ($Text -split "`r?`n")) {
        $l = "$rawLine".Trim()
        if (-not $l) { continue }
        if ($l -match '^OBSERVED\s*:\s*(.*)$') {
            $v = "$($matches[1])".Trim()
            if ($v) { $facts.Add($v) }
            $bucket = 'facts'
        } elseif ($l -match '^HYPOTHES(?:IS|ES)\s*:\s*(.*)$') {
            $v = "$($matches[1])".Trim()
            if ($v) { $hypotheses.Add($v) }
            $bucket = 'hypotheses'
        } elseif ($l -match '^WHY\s*:\s*(.*)$') {
            $v = "$($matches[1])".Trim()
            if ($v) { $hypotheses.Add($v) }
            $bucket = 'hypotheses'
        } elseif ($l -match '^NOW\s*:\s*(.*)$') {
            $now = "$($matches[1])".Trim()
            $bucket = 'now'
        } elseif ($l -match '^NEXT\s*:\s*(.*)$') {
            $next = "$($matches[1])".Trim()
            $bucket = 'next'
        } elseif ($l -match '^DO NOW\s*:\s*(.*)$') {
            $doNow = "$($matches[1])".Trim()
            $bucket = 'doNow'
        } elseif ($l -match '^DIED\s*:\s*(.*)$') {
            $died = "$($matches[1])".Trim()
            $bucket = ''
        } else {
            switch ($bucket) {
                'facts' { if ($facts.Count) { $facts[$facts.Count - 1] = $facts[$facts.Count - 1] + ' ' + $l } else { $facts.Add($l) } }
                'hypotheses' { if ($hypotheses.Count) { $hypotheses[$hypotheses.Count - 1] = $hypotheses[$hypotheses.Count - 1] + ' ' + $l } else { $hypotheses.Add($l) } }
                'now' { if ($now) { $now = $now + ' ' + $l } else { $now = $l } }
                'next' { if ($next) { $next = $next + ' ' + $l } else { $next = $l } }
                'doNow' { if ($doNow) { $doNow = $doNow + ' ' + $l } else { $doNow = $l } }
            }
        }
    }
    return [pscustomobject]@{
        Facts = @($facts)
        Hypotheses = @($hypotheses)
        Now = $now
        Next = $next
        DoNow = $doNow
        Died = $died
    }
}

function Stop-Workers {
    param([string]$DeadReason = 'cancelled')
    Stop-PlanWorker -Status $DeadReason
    if ($script:tickProc) {
        Complete-Inference -RequestId $script:tickRequestId -Status $DeadReason -Data @{ reason = $DeadReason }
        $script:tickRequestId = ''
        Stop-ProcessTree $script:tickProc
        $script:tickProc = $null
        $script:tickWatch = $null
        $script:tickSnapshot = $null
    }
    if ($script:deathProc) {
        Complete-Inference -RequestId $script:deathRequestId -Status $DeadReason -Data @{ reason = $DeadReason }
        $script:deathRequestId = ''
        Stop-ProcessTree $script:deathProc
        $script:deathProc = $null
        $script:deathWatch = $null
    }
}

function Start-Session {
    param($Data, [string]$Champ, [string]$Reason = 'new_game')
    if ($script:sessionActive) { Close-Session -Reason $Reason }
    Stop-Workers -DeadReason 'superseded'
    $g = $Data.gameData
    $script:sessionActive = $true
    $script:sessionChamp = $Champ
    $script:sessionPlayer = $script:myName
    $script:sessionMode = "$($g.gameMode)"
    $script:sessionMap = "$($g.mapNumber)"
    $script:lastGameTime = [double]$g.gameTime
    $sid = Get-ServerSessionId
    if ($sid) {
        $script:sessionId = $sid
        $script:sessionIdSource = 'server'
    } else {
        $script:sessionId = ('ps|{0}|{1}|{2}' -f $g.gameMode, $g.mapNumber, [guid]::NewGuid().ToString('N'))
        $script:sessionIdSource = 'generated'
    }
    $script:gameStartAcked = $false
    $script:gameStartAttempts = 0
    $script:gameStartNextTrySec = 0.0
    $script:nextSessionProbeSec = (Get-ElapsedSeconds) + 10
    $script:processedDeathKeys = @{}
    $script:lastDeathT = -1.0
    $script:activeDeath = $null
    $script:deathRetryAtSec = 0.0
    $script:deathState = 'idle'
    $script:tickFails = 0
    $script:nextTickAtSec = 0.0
    $script:coachSessionId = ''
    $script:planAttempts = 0
    $script:planText = ''
    $script:planLines = @()
    $script:planGameTime = 0.0
    $script:wasDead = $false
    $script:gameResult = ''
    Restore-GamePlan
    Update-Roster -Data $Data
    $script:seq = 0
    $script:snapHistory = New-Object 'System.Collections.Generic.List[object]'
    $script:eventHistory = New-Object 'System.Collections.Generic.List[object]'
    $script:jungleHistory = New-Object 'System.Collections.Generic.List[object]'
    $script:eventKeys = @{}
    $script:inferencesThisGame = 0
    $script:lastInferenceAtSec = -100000.0
    $script:tickRequestId = ''
    $script:deathRequestId = ''
    $script:lastItemSignature = ''
    $script:lastGearSignature = ''
    $script:lastObjectiveKey = ''
    $script:alertHistory = New-Object 'System.Collections.Generic.List[object]'
    $script:lastAlertLevel = 0
    $script:lastAlertAtSec = -100000.0
    $script:lastAlertScore = 0.0
    $script:lastSampleTime = -100000.0
    $script:workerMode = ''
    $script:seenEnemyItemKeys = @{}
    $script:lastOpponentLevel = 0
    $script:fullItems = $null
    $script:itemSpike = $null
    $script:junglerSeen = $null
    $script:forceTick = $false
    $script:budgetExhausted = $false
    $script:lastGoodPollAtSec = Get-ElapsedSeconds
    $myTeamForAlerts = ''
    foreach ($player in $Data.allPlayers) {
        if (Test-SamePlayer $player $Data.activePlayer) {
            $myTeamForAlerts = "$($player.team)"
            if ($null -ne $player.level) { try { $script:lastAlertLevel = [int]$player.level } catch { } }
            break
        }
    }
    if (($script:lastAlertLevel -le 0) -and $Data.activePlayer -and ($null -ne $Data.activePlayer.level)) {
        try { $script:lastAlertLevel = [int]$Data.activePlayer.level } catch { }
    }
    if (-not $myTeamForAlerts -and $Data.activePlayer -and $Data.activePlayer.team) {
        $myTeamForAlerts = "$($Data.activePlayer.team)"
    }
    if ($myTeamForAlerts) {
        foreach ($player in $Data.allPlayers) {
            if ("$($player.team)" -eq $myTeamForAlerts -or -not $player.items) { continue }
            foreach ($item in $player.items) {
                $identity = Get-AlertItemIdentity -Player $player -Item $item
                if ($identity) { $script:seenEnemyItemKeys[$identity] = $true }
            }
        }
    }
    if ($Data.events -and $Data.events.Events) {
        foreach ($e in $Data.events.Events) {
            Add-GameEvent -Event $e
            if ("$($e.EventName)" -ne 'ChampionKill') { continue }
            $script:processedDeathKeys[(Get-EventKey $e)] = $true
            if (Test-IsVictimMe "$($e.VictimName)") {
                $et = [double]$e.EventTime
                if ($et -gt $script:lastDeathT) { $script:lastDeathT = $et }
            }
        }
    }
    Publish-Record -JsonPath $script:coachMeta -TextPath $script:coachFile -Kind 'coach' -Status 'starting' -Text '' -ErrorText '' -ObservedGameTime $g.gameTime -Seq 0
    Publish-Record -JsonPath $script:deathMeta -TextPath $script:deathFile -Kind 'death' -Status 'idle' -Text '' -ErrorText '' -ObservedGameTime $g.gameTime -Seq 0
    Publish-Record -JsonPath $script:alertMeta -Kind 'alert' -Status 'idle' -Text '' -ErrorText '' -ObservedGameTime $g.gameTime -Seq 0
    if (-not $script:planText) { Publish-GamePlan -Status 'idle' }
    Send-Coverage -Action 'start' -Reason $Reason
    $null = Send-GameStart
}

function Close-Session {
    param([string]$Reason = 'collector_stopped')
    $wasActive = $script:sessionActive
    Stop-Workers -DeadReason 'cancelled'
    if ($wasActive) {
        $null = Send-TimelineEvent -Kind 'game_end' -Label ("game end ({0})" -f $Reason) -Data @{ reason = $Reason; lastGameTime = [double]$script:lastGameTime; result = $script:gameResult } -GameTime $script:lastGameTime
        Send-Coverage -Action 'stop' -Reason $Reason
    }
    $script:activeDeath = $null
    $script:deathState = 'idle'
    $script:sessionActive = $false
    $script:disconnected = $false
    $script:coverageOpen = $false
    Publish-Record -JsonPath $script:coachMeta -TextPath $script:coachFile -Kind 'coach' -Status 'no_game' -Text 'OUT OF GAME' -ErrorText '' -ObservedGameTime $null -Seq $script:seq
    Publish-Record -JsonPath $script:deathMeta -TextPath $script:deathFile -Kind 'death' -Status 'no_game' -Text '' -ErrorText '' -ObservedGameTime $null -Seq $script:seq
    Publish-Record -JsonPath $script:alertMeta -Kind 'alert' -Status 'no_game' -Text '' -ErrorText '' -ObservedGameTime $null -Seq $script:seq
    $script:alertHistory = New-Object 'System.Collections.Generic.List[object]'
    $script:lastAlertLevel = 0
    $script:seenEnemyItemKeys = @{}
    $script:lastOpponentLevel = 0
    $script:fullItems = $null
    $script:itemSpike = $null
    $script:junglerSeen = $null
}

function New-DeathRecord {
    param([string]$Key, [double]$Time, [string]$Killer, [bool]$KilledByChampion, [hashtable]$Context = @{})
    $clock = Format-GameClock $Time
    $script:activeDeath = [pscustomobject]@{
        Key = $Key
        Time = $Time
        Killer = $Killer
        Clock = $clock
        KilledByChampion = $KilledByChampion
        Window = (Get-PreDeathWindow -Time $Time)
        Attempts = 0
        Context = $Context
        LocalShown = $false
        State = 'detected'
        Session = $script:sessionId
        Seq = $script:seq
        GameTime = $script:lastGameTime
        DetectedAtSec = Get-ElapsedSeconds
        DetectedAtUtc = (Get-Date).ToUniversalTime().ToString('o')
    }
    $script:deathState = 'detected'
    $script:deathRetryAtSec = 0.0
    $null = Send-TimelineEvent -Kind 'death' -Label ("died {0} to {1}" -f $clock, $Killer) -Data @{ clock = $clock; killer = $Killer; killedByChampion = [bool]$KilledByChampion; sessionSource = $script:sessionIdSource; gold = $Context.gold; objective = $Context.objective; objectiveIn = $Context.objectiveIn } -GameTime $Time
}

function Publish-DeathFailure {
    # The player still gets the observed facts when the AI report fails.
    param($Death, [string]$Reason)
    if ($Death.LocalShown) { return }
    $age = (Get-ElapsedSeconds) - [double]$Death.DetectedAtSec
    if ($Death.Context -and ($Death.Context.Count -gt 0) -and ($age -le $MaxSourceAgeSeconds)) {
        Publish-LocalDeathReport -Death $Death -Context $Death.Context -AiError $Reason
        $Death.LocalShown = $true
        return
    }
    $failText = ("DIED: {0} to {1} - report unavailable ({2})" -f $Death.Clock, $Death.Killer, $Reason)
    Publish-Record -JsonPath $script:deathMeta -TextPath $script:deathFile -Kind 'death' -Status 'failed' -Text $failText -ErrorText $Reason -ObservedGameTime $Death.GameTime -Seq $Death.Seq -SourceAgeSec $age -Extra @{ eventId = $Death.Key; clock = $Death.Clock; killer = $Death.Killer; eventTime = $Death.Time; killedByChampion = [bool]$Death.KilledByChampion; role = $script:myPosition }
}

function Handle-DeathFailure {
    param([string]$Reason, [switch]$Permanent)
    Complete-Inference -RequestId $script:deathRequestId -Status 'failed' -Data @{ reason = $Reason }
    $script:deathRequestId = ''
    $script:deathProc = $null
    $script:deathWatch = $null
    $script:deathState = 'failed'
    $ad = $script:activeDeath
    if (-not $ad) { return }
    $ad.State = 'failed'
    Publish-DeathFailure -Death $ad -Reason $Reason
    Write-Host "[$script:ts] Death report failed ($Reason)." -ForegroundColor Red
    if ($Permanent -or ([int]$ad.Attempts -ge 3)) {
        $script:processedDeathKeys[$ad.Key] = $true
        $script:lastDeathT = [math]::Max([double]$script:lastDeathT, [double]$ad.Time)
        $script:activeDeath = $null
    } else {
        $script:deathRetryAtSec = (Get-ElapsedSeconds) + 30
    }
}

function Start-DeathWorker {
    $ad = $script:activeDeath
    if (-not $ad) { return }
    $age = (Get-ElapsedSeconds) - [double]$ad.DetectedAtSec
    if ($age -gt $MaxSourceAgeSeconds) {
        Handle-DeathFailure -Reason ("source snapshot too old ({0:0}s)" -f $age) -Permanent
        return
    }
    $windowBlock = "PRE-DEATH WINDOW (observed snapshots and events from your own game data; use these for OBSERVED lines):`r`n" + "$($ad.Window)"
    if (-not ("$($ad.Window)").Trim()) { $windowBlock = 'PRE-DEATH WINDOW: unavailable.' }
    $deathPrompt = "DEATH REPORT. You just died at $($ad.Clock) to $(Get-ChampionOf $ad.Killer). The live game data, pre-death window, and your build intent are included below - answer directly from them. Do not output private chain-of-thought. This report replaces the normal ===COACH=== output. Output only this block: the line ===DEATH===, then one line each for DIED: (clock and killer), up to three OBSERVED: lines (facts only, from supplied data), up to two HYPOTHESIS: lines (possible explanations), NOW: (what to do while dead), NEXT: (the first play after respawn), DO NOW: (one action). Say insufficient evidence if the data cannot support a cause. Max 12 lines total."
    $prep = New-CoachPrompt -BasePrompt $deathPrompt -Champ $script:sessionChamp -Role $script:myPosition -Kind 'death'
    if (-not $prep.Ok) {
        if ("$($prep.Error)" -like 'prompt too large*') {
            Handle-DeathFailure -Reason $prep.Error -Permanent
        } else {
            Handle-DeathFailure -Reason ("live snapshot unusable: {0}" -f $prep.Error)
        }
        return
    }
    $rid = Request-InferenceSlot -Kind 'death' -IgnoreCooldown
    if (-not $rid) {
        Write-Host "[$script:ts] Inference budget exhausted - death report for $($ad.Clock) unavailable." -ForegroundColor Yellow
        $script:deathState = 'failed'
        $ad.State = 'failed'
        Publish-DeathFailure -Death $ad -Reason 'inference budget exhausted'
        $script:processedDeathKeys[$ad.Key] = $true
        $script:lastDeathT = [math]::Max([double]$script:lastDeathT, [double]$ad.Time)
        $script:activeDeath = $null
        return
    }
    $script:deathRequestId = $rid
    $ad.Attempts = [int]$ad.Attempts + 1
    $ad.State = 'queued'
    $script:deathState = 'queued'
    $script:deathRetryAtSec = 0.0
    $pending = ("PENDING|" + $ad.Clock + "|" + $ad.Killer)
    $pendingUntil = (Get-Date).ToUniversalTime().AddSeconds($DeathTimeoutSeconds).ToString('o')
    # A retry must not replace the facts on screen with "analyzing".
    if (-not $ad.LocalShown) { Publish-Record -JsonPath $script:deathMeta -TextPath $script:deathFile -Kind 'death' -Status 'pending' -Text $pending -ErrorText '' -ObservedGameTime $ad.GameTime -Seq $ad.Seq -SourceAgeSec $age -Extra @{ requestId = $rid; eventId = $ad.Key; clock = $ad.Clock; killer = $ad.Killer; eventTime = $ad.Time; killedByChampion = [bool]$ad.KilledByChampion; pendingUntil = $pendingUntil; role = $script:myPosition } }
    Write-Host "[$script:ts] Death detected at $($ad.Clock) (to $($ad.Killer)) - generating report... (attempt $($ad.Attempts))" -ForegroundColor Red
    $p = $null
    try { $p = Start-CoachRun -ArgLine $prep.ArgLine -OutFile $script:deathOut -ErrFile $script:deathErr } catch { $p = $null }
    if (-not $p) {
        $script:inferencesThisGame = [math]::Max(0, $script:inferencesThisGame - 1)
        Handle-DeathFailure -Reason 'could not start inference worker'
        return
    }
    $script:deathProc = $p
    $script:deathWatch = [System.Diagnostics.Stopwatch]::StartNew()
    $ad.State = 'running'
    $script:deathState = 'running'
}

function Handle-TickFailure {
    param([string]$Reason)
    Complete-Inference -RequestId $script:tickRequestId -Status 'failed' -Data @{ reason = $Reason }
    $script:tickRequestId = ''
    $lastGood = Read-FileText $script:coachFile
    if (-not $lastGood.Trim()) {
        $lastGood = ("(coach tick failed: {0})" -f $Reason)
    }
    Publish-Record -JsonPath $script:coachMeta -TextPath $script:coachFile -Kind 'coach' -Status 'failed' -Text $lastGood -ErrorText $Reason -ObservedGameTime $script:lastGameTime -Seq $script:seq -Extra @{ role = $script:myPosition }
    Write-Host "[$script:ts] Coach run failed ($Reason)." -ForegroundColor Red
    $script:tickFails++
    if ($script:tickFails -le 2) {
        Write-Host "[$script:ts] Retrying immediately ($($script:tickFails)/2)." -ForegroundColor Red
        $script:nextTickAtSec = 0.0
    } else {
        Write-Host "[$script:ts] Coach run failed repeatedly - waiting 60s." -ForegroundColor Red
        $script:nextTickAtSec = (Get-ElapsedSeconds) + 60
    }
    $script:tickProc = $null
    $script:tickWatch = $null
    $script:tickSnapshot = $null
}

function Start-TickWorker {
    $tickPrompt = 'Live tick. The live game data and your build intent are included below. Output exactly two blocks in this order: ===DECISION=== followed by one compact JSON object shaped like {"selected":"...","alternatives":[{"option":"...","status":"rejected","reason":"...","evidence":["..."]}],"evidence":["..."],"risks":["..."],"unknowns":["..."],"confidence":"high|medium|low"}; then ===COACH=== followed by the normal readout exactly per your format. Include up to 2 real alternatives, not invented options. Confidence: high when observed facts alone support the call, medium when it needs something you cannot see, low when it is mostly a guess. Keep the decision JSON concise (under 1500 characters). This is a brief evidence summary, NOT private chain-of-thought. Never invent missing state.'
    $prep = New-CoachPrompt -BasePrompt $tickPrompt -Champ $script:sessionChamp -Role $script:myPosition
    if (-not $prep.Ok) {
        Handle-TickFailure -Reason ("live snapshot unusable: {0}" -f $prep.Error)
        if ("$($prep.Error)" -like 'prompt too large*') {
            $script:nextTickAtSec = (Get-ElapsedSeconds) + 300
        }
        return
    }
    $rid = Request-InferenceSlot -Kind 'tick'
    if (-not $rid) {
        if ((Get-InferenceBudget).Remaining -le 0) {
            $script:nextTickAtSec = (Get-ElapsedSeconds) + 3600
        } else {
            $script:nextTickAtSec = (Get-ElapsedSeconds) + [math]::Max(5, $MinSecondsBetweenInferences)
        }
        return
    }
    $script:tickRequestId = $rid
    $script:tickSnapshot = [pscustomobject]@{ Session = $script:sessionId; Seq = $script:seq; GameTime = $script:lastGameTime; CapturedAtSec = Get-ElapsedSeconds; DecisionContext = $prep.DecisionContext }
    Write-Host "[$script:ts] Tick started..." -ForegroundColor Cyan
    $p = $null
    try { $p = Start-CoachRun -ArgLine $prep.ArgLine -OutFile $script:tickOut -ErrFile $script:tickErr } catch { $p = $null }
    if (-not $p) {
        $script:inferencesThisGame = [math]::Max(0, $script:inferencesThisGame - 1)
        Handle-TickFailure -Reason 'could not start inference worker'
        return
    }
    $script:tickProc = $p
    $script:tickWatch = [System.Diagnostics.Stopwatch]::StartNew()
}

function Update-Workers {
    if ($script:tickProc) {
        $exited = $false
        try { $exited = $script:tickProc.HasExited } catch { $exited = $true }
        if (-not $exited) {
            if ($script:tickWatch -and ($script:tickWatch.Elapsed.TotalSeconds -gt $TickTimeoutSeconds)) {
                Stop-ProcessTree $script:tickProc
                $script:tickProc = $null
                $script:tickWatch = $null
                $script:tickSnapshot = $null
                Complete-Inference -RequestId $script:tickRequestId -Status 'timeout'
                $script:tickRequestId = ''
                Handle-TickFailure -Reason ("timed out after {0}s" -f $TickTimeoutSeconds)
            }
        } else {
            $code = -1
            try { $code = [int]$script:tickProc.ExitCode } catch { $code = -1 }
            $out = Read-FileText $script:tickOut
            $body = ''
            $valid = $false
            $decisionRecord = $null
            if ($code -eq 0) {
                if ($out -match '(?s)===DECISION===\s*(.*?)\s*===COACH===') {
                    try { $decisionRecord = Normalize-DecisionRecord ($matches[1].Trim() | ConvertFrom-Json) } catch { $decisionRecord = $null }
                }
                if ($out -match '(?s)===COACH===\s*(.*)$') {
                    $body = "$($matches[1])".Trim()
                    if ($body) { $valid = $true }
                }
            }
            $snap = $script:tickSnapshot
            $sameSession = ($snap -and ("$($snap.Session)" -eq $script:sessionId))
            $snapAge = $null
            if ($snap -and ($null -ne $snap.CapturedAtSec)) { $snapAge = (Get-ElapsedSeconds) - [double]$snap.CapturedAtSec }
            if ($valid -and $sameSession -and ($null -ne $snapAge) -and ($snapAge -le $MaxSourceAgeSeconds)) {
                $rid = $script:tickRequestId
                Complete-Inference -RequestId $rid -Status 'ok'
                $script:tickRequestId = ''
                $adviceMeta = @{ seq = [int]$snap.Seq; sourceAgeSec = [math]::Round($snapAge, 3); role = $script:myPosition }
                if ($snap.DecisionContext) { $adviceMeta.decisionContext = $snap.DecisionContext }
                if ($decisionRecord) { $adviceMeta.decision = $decisionRecord }
                $null = Send-TimelineEvent -Kind 'advice' -AdviceKind 'coach' -Text $body -RequestId $rid -GameTime ([double]$snap.GameTime) -Data $adviceMeta
                Publish-Record -JsonPath $script:coachMeta -TextPath $script:coachFile -Kind 'coach' -Status 'ok' -Text $body -ErrorText '' -ObservedGameTime $snap.GameTime -Seq $snap.Seq -SourceAgeSec $snapAge -Extra @{ requestId = $rid; role = $script:myPosition; confidence = $(if ($decisionRecord) { "$($decisionRecord.confidence)" } else { 'unknown' }) }
                $script:coachSessionId = $script:sessionId
                Write-Host $body
                Write-Host ''
                $script:tickFails = 0
                $script:nextTickAtSec = (Get-ElapsedSeconds) + $TickSeconds
                $script:tickProc = $null
                $script:tickWatch = $null
                $script:tickSnapshot = $null
            } else {
                $reason = 'invalid or empty output'
                if ($code -ne 0) { $reason = "exit code $code" }
                elseif (-not $body) { $reason = 'missing or empty ===COACH=== block' }
                elseif (-not $sameSession) { $reason = 'stale result from a previous session' }
                elseif (($null -ne $snapAge) -and ($snapAge -gt $MaxSourceAgeSeconds)) { $reason = ("source snapshot too old ({0:0}s)" -f $snapAge) }
                Complete-Inference -RequestId $script:tickRequestId -Status 'failed' -Data @{ reason = $reason }
                $script:tickRequestId = ''
                Handle-TickFailure -Reason $reason
            }
        }
    }

    if ($script:deathProc) {
        $exited = $false
        try { $exited = $script:deathProc.HasExited } catch { $exited = $true }
        if (-not $exited) {
            if ($script:deathWatch -and ($script:deathWatch.Elapsed.TotalSeconds -gt $DeathTimeoutSeconds)) {
                Stop-ProcessTree $script:deathProc
                $script:deathProc = $null
                $script:deathWatch = $null
                Complete-Inference -RequestId $script:deathRequestId -Status 'timeout'
                $script:deathRequestId = ''
                Handle-DeathFailure -Reason ("timed out after {0}s" -f $DeathTimeoutSeconds)
            }
        } else {
            $code = -1
            try { $code = [int]$script:deathProc.ExitCode } catch { $code = -1 }
            $out = Read-FileText $script:deathOut
            $body = ''
            $valid = $false
            if ($code -eq 0) {
                if ($out -match '(?s)===DEATH===\s*(.*)$') {
                    $body = "$($matches[1])".Trim()
                    if ($body) { $valid = $true }
                }
            }
            $ad = $script:activeDeath
            $sameSession = ($ad -and ("$($ad.Session)" -eq $script:sessionId))
            $deathAge = $null
            if ($ad) { $deathAge = (Get-ElapsedSeconds) - [double]$ad.DetectedAtSec }
            $script:deathProc = $null
            $script:deathWatch = $null
            if ($valid -and $sameSession -and ($null -ne $deathAge) -and ($deathAge -le $MaxSourceAgeSeconds)) {
                $rid = $script:deathRequestId
                Complete-Inference -RequestId $rid -Status 'ok'
                $script:deathRequestId = ''
                $parsed = ConvertFrom-DeathReport -Text $body
                $null = Send-TimelineEvent -Kind 'advice' -AdviceKind 'death' -Text $body -RequestId $rid -GameTime ([double]$ad.GameTime) -Data @{ clock = $ad.Clock; eventId = $ad.Key; sourceAgeSec = [math]::Round($deathAge, 3) }
                $observedAt = (Get-Date).ToUniversalTime().ToString('o')
                Publish-Record -JsonPath $script:deathMeta -TextPath $script:deathFile -Kind 'death' -Status 'ok' -Text $body -ErrorText '' -ObservedGameTime $ad.GameTime -Seq $ad.Seq -SourceAgeSec $deathAge -Extra @{
                    requestId = $rid
                    eventId = $ad.Key
                    clock = $ad.Clock
                    gameClock = $ad.Clock
                    killer = $ad.Killer
                    killedByChampion = [bool]$ad.KilledByChampion
                    eventTime = $ad.Time
                    detectedAt = $ad.DetectedAtUtc
                    observedAt = $observedAt
                    died = $parsed.Died
                    facts = @($parsed.Facts)
                    hypotheses = @($parsed.Hypotheses)
                    now = $parsed.Now
                    next = $parsed.Next
                    doNow = $parsed.DoNow
                    role = $script:myPosition
                    raw = $out
                }
                $script:processedDeathKeys[$ad.Key] = $true
                $script:lastDeathT = [math]::Max([double]$script:lastDeathT, [double]$ad.Time)
                $script:deathState = 'completed'
                $script:activeDeath = $null
                Write-Host $body -ForegroundColor Red
                Write-Host ''
            } else {
                $reason = 'invalid or empty output'
                if ($code -ne 0) { $reason = "exit code $code" }
                elseif (-not $body) { $reason = 'missing or empty ===DEATH=== block' }
                elseif (-not $sameSession) { $reason = 'stale result from a previous session' }
                elseif (($null -ne $deathAge) -and ($deathAge -gt $MaxSourceAgeSeconds)) { $reason = ("source snapshot too old ({0:0}s)" -f $deathAge) }
                Complete-Inference -RequestId $script:deathRequestId -Status 'failed' -Data @{ reason = $reason }
                $script:deathRequestId = ''
                if (($null -ne $deathAge) -and ($deathAge -gt $MaxSourceAgeSeconds)) {
                    Handle-DeathFailure -Reason $reason -Permanent
                } else {
                    Handle-DeathFailure -Reason $reason
                }
            }
        }
    }
}

function Get-LiveText {
    param([string]$SourceFile)
    if (Test-Path -LiteralPath $script:scriptOut) { Remove-Item -LiteralPath $script:scriptOut -Force -ErrorAction SilentlyContinue }
    $scriptArgs = '-NoProfile -ExecutionPolicy Bypass -File "' + (Join-Path $script:dir 'Get-LiveGame.ps1') + '"'
    if ($SourceFile) { $scriptArgs += ' -Source "' + $SourceFile + '"' }
    $p = $null
    try {
        $p = Start-Process -FilePath 'powershell' -ArgumentList $scriptArgs -RedirectStandardOutput $script:scriptOut -RedirectStandardError ($script:scriptOut + '.err') -NoNewWindow -PassThru
    } catch { return '' }
    $done = $false
    try { $done = $p.WaitForExit(20000) } catch { $done = $false }
    if (-not $done) {
        Stop-ProcessTree $p
        Write-Host "[$script:ts] Game-state formatter timed out - snapshot unavailable." -ForegroundColor Red
        return ''
    }
    $t = ''
    if (Test-Path -LiteralPath $script:scriptOut) { $t = Get-Content -LiteralPath $script:scriptOut -Raw -Encoding UTF8 }
    return $t
}

function Test-LiveDataAvailable {
    param([string]$Text)
    if (-not $Text) { return $false }
    $t = "$Text".Trim()
    if (-not $t) { return $false }
    if ($t -match '^Not in a live game') { return $false }
    if ($t -notmatch '(?m)^GAME ') { return $false }
    return $true
}

function Limit-DecisionValue {
    param($Value, [int]$Max = 180)
    if ($null -eq $Value) { return '' }
    $text = "$Value".Trim()
    if ($text.Length -gt $Max) { $text = $text.Substring(0, $Max) }
    return $text
}

function Normalize-DecisionRecord {
    param($Value)
    if (-not $Value) { return $null }
    $selected = Limit-DecisionValue $Value.selected 220
    if (-not $selected) { return $null }
    $alternatives = @()
    foreach ($alt in (@($Value.alternatives) | Select-Object -First 3)) {
        $option = Limit-DecisionValue $alt.option 120
        if (-not $option) { continue }
        $altEvidence = @()
        foreach ($item in (@($alt.evidence) | Select-Object -First 3)) {
            $line = Limit-DecisionValue $item 140
            if ($line) { $altEvidence += $line }
        }
        $alternatives += [pscustomobject]@{
            option = $option
            status = Limit-DecisionValue $alt.status 24
            reason = Limit-DecisionValue $alt.reason 180
            evidence = @($altEvidence)
        }
    }
    $evidence = @()
    foreach ($item in (@($Value.evidence) | Select-Object -First 6)) {
        $line = Limit-DecisionValue $item 160
        if ($line) { $evidence += $line }
    }
    $risks = @()
    foreach ($item in (@($Value.risks) | Select-Object -First 4)) {
        $line = Limit-DecisionValue $item 160
        if ($line) { $risks += $line }
    }
    $unknowns = @()
    foreach ($item in (@($Value.unknowns) | Select-Object -First 6)) {
        $line = Limit-DecisionValue $item 160
        if ($line) { $unknowns += $line }
    }
    $confidence = (Limit-DecisionValue $Value.confidence 16).ToLowerInvariant()
    if ($confidence -notin @('high', 'medium', 'low')) { $confidence = 'unknown' }
    return [pscustomobject]@{
        schemaVersion = 1
        selected = $selected
        alternatives = @($alternatives)
        evidence = @($evidence)
        risks = @($risks)
        unknowns = @($unknowns)
        confidence = $confidence
    }
}

function Get-DecisionSnapshot {
    param([string]$SourceFile)
    if (-not $SourceFile -or -not (Test-Path -LiteralPath $SourceFile)) { return $null }
    try {
        $rawText = Get-Content -LiteralPath $SourceFile -Raw -Encoding UTF8 -ErrorAction Stop
        $raw = $rawText | ConvertFrom-Json
    } catch { return $null }
    if (-not $raw -or -not $raw.gameData -or -not $raw.allPlayers) { return $null }

    $players = @()
    foreach ($p in @($raw.allPlayers)) {
        if (-not $p) { continue }
        $level = $null
        if ($null -ne $p.level) { try { $level = [int]$p.level } catch { } }
        $items = @()
        foreach ($it in (@($p.items) | Select-Object -First 6)) {
            $itemId = 0
            if ($null -ne $it.itemID) { try { $itemId = [int]$it.itemID } catch { } }
            if ($itemId -gt 0) { $items += $itemId }
        }
        $life = 'unknown'
        if ($p.PSObject.Properties.Name -contains 'isDead') {
            if ($p.isDead -eq $true) { $life = 'dead' } else { $life = 'up' }
        }
        $respawn = $null
        if ($p.PSObject.Properties.Name -contains 'respawnTimer') {
            try { $respawn = [math]::Round([double]$p.respawnTimer, 1) } catch { }
        }
        $players += [pscustomobject]@{
            team = "$($p.team)"
            role = "$($p.position)"
            champion = "$($p.championName)"
            level = $level
            kills = (Get-PStat $p 'kills')
            deaths = (Get-PStat $p 'deaths')
            assists = (Get-PStat $p 'assists')
            cs = (Get-PStat $p 'creepScore')
            life = $life
            respawnSec = $respawn
            items = @($items)
        }
    }

    $active = $raw.activePlayer
    $me = $null
    foreach ($p in @($raw.allPlayers)) {
        if (Test-SamePlayer $p $active) { $me = $p; break }
    }
    $activeItems = @()
    foreach ($it in (@($me.items) | Select-Object -First 6)) {
        $itemId = 0
        if ($null -ne $it.itemID) { try { $itemId = [int]$it.itemID } catch { } }
        if ($itemId -gt 0) { $activeItems += $itemId }
    }
    $abilityRanks = [ordered]@{}
    foreach ($slot in @('Q', 'W', 'E', 'R')) {
        $rank = $null
        if ($active -and $active.abilities) {
            if ($active.abilities.PSObject.Properties.Name -contains $slot) {
                try { $rank = [int]$active.abilities.$slot.abilityLevel } catch { }
            } else {
                foreach ($ability in @($active.abilities)) {
                    if ("$($ability.id)" -eq $slot) {
                        try { $rank = [int]$ability.abilityLevel } catch { }
                    }
                }
            }
        }
        $abilityRanks[$slot] = $rank
    }
    $gold = $null
    if ($active -and ($null -ne $active.currentGold)) {
        try { $gold = [int][math]::Round([double]$active.currentGold) } catch { }
    }
    $hp = $null
    $maxHp = $null
    if ($active -and $active.championStats) {
        try { $hp = [int][math]::Round([double]$active.championStats.currentHealth) } catch { }
        try { $maxHp = [int][math]::Round([double]$active.championStats.maxHealth) } catch { }
    }

    $events = @()
    $eventList = @($raw.events.Events)
    $startAt = [math]::Max(0, $eventList.Count - 6)
    for ($i = $startAt; $i -lt $eventList.Count; $i++) {
        $event = $eventList[$i]
        $eventName = "$($event.EventName)"
        if ($eventName -notin @('ChampionKill', 'DragonKill', 'BaronKill', 'HeraldKill', 'HordeKill', 'TurretKilled', 'InhibKilled')) { continue }
        $entry = [ordered]@{ time = [math]::Round([double]$event.EventTime, 1); type = $eventName }
        if ($eventName -eq 'ChampionKill') {
            foreach ($p in @($raw.allPlayers)) {
                $label = Get-PlayerLabel $p
                if ($label -and ($label -ieq "$($event.KillerName)")) { $entry['killerChampion'] = "$($p.championName)" }
                if ($label -and ($label -ieq "$($event.VictimName)")) { $entry['victimChampion'] = "$($p.championName)" }
            }
        } elseif ($eventName -eq 'DragonKill') {
            $entry['dragonType'] = "$($event.DragonType)"
        }
        $events += [pscustomobject]$entry
    }

    $objectives = $null
    try { $objectives = Get-DragonObjectiveState -Data $raw } catch { }
    $activeLevel = $null
    if ($me -and ($null -ne $me.level)) { try { $activeLevel = [int]$me.level } catch { } }
    return [pscustomobject]@{
        schemaVersion = 1
        gameTime = [math]::Round([double]$raw.gameData.gameTime, 1)
        mode = "$($raw.gameData.gameMode)"
        activePlayer = [pscustomobject]@{
            champion = "$($me.championName)"
            role = "$($me.position)"
            level = $activeLevel
            spendableGold = $gold
            health = $hp
            maxHealth = $maxHp
            abilityRanks = $abilityRanks
            items = @($activeItems)
        }
        players = @($players)
        recentEvents = @($events)
        objectiveState = $objectives
        limitations = @('no_live_champion_coordinates', 'no_jungle_camp_availability', 'no_ability_cooldowns')
    }
}

function Get-KnowledgeText {
    # Only what fits this moment: sections for the current phase, and matchup
    # lines for champions that are on the enemy team. No game time: every phase.
    param([string]$Path, $GameTime = $null, $Enemies = @())
    $file = Join-Path $script:dir $Path
    if (-not (Test-Path -LiteralPath $file)) { return '' }
    $phase = ''
    if ($null -ne $GameTime) {
        $phase = 'LATE'
        if ([double]$GameTime -lt 840) { $phase = 'EARLY' } elseif ([double]$GameTime -lt 1500) { $phase = 'MID' }
    }
    $keep = $false
    $out = @()
    foreach ($line in ((Get-Content -LiteralPath $file -Raw -Encoding UTF8) -split "`r?`n")) {
        if ($line -match '^##\s+(.+?)\s*$') {
            $name = $matches[1]
            $keep = (-not $phase) -or ($name -cnotin @('EARLY', 'MID', 'LATE')) -or ($name -ceq $phase)
        } elseif (-not $keep -or -not $line.Trim()) {
            continue
        } elseif ($line -match '^- \[(.+?)\]\s*(.+)$') {
            $note = $matches[2]
            $present = @($matches[1] -split ',\s*' | Where-Object { $Enemies -contains $_ })
            if (-not $present.Count) { continue }
            $line = ("- {0}: {1}" -f ($present -join ', '), $note)
        }
        if ($keep) { $out += $line }
    }
    # A heading without anything under it is noise.
    $text = @()
    for ($i = 0; $i -lt $out.Count; $i++) {
        if (($out[$i] -like '## *') -and (($i + 1 -ge $out.Count) -or ($out[$i + 1] -like '## *'))) { continue }
        $text += $out[$i]
    }
    return ($text -join [Environment]::NewLine)
}

function Get-CoachNotes {
    # Advice lines from build_intent.txt. Notes about the file format, and notes for
    # another champion, tell the AI nothing about this game.
    param($Lines, [string]$Champ)
    $keep = @()
    foreach ($line in $Lines) {
        if (-not $line.Trim() -or ($line -match '^PLAN\[') -or ($line -match '^\s*Notes for the coach:')) { continue }
        if ($line -match '^- (Plan syntax|The plan editor writes|Always use the PLAN line|If the recommended path truly changes)') { continue }
        if (($line -match '^- Nunu:') -and ($Champ -notlike 'Nunu*')) { continue }
        $keep += $line
    }
    return ($keep -join "`r`n")
}

function New-CoachPrompt {
    param([string]$BasePrompt, [string]$Champ, [string]$Role = '', [string]$Kind = 'tick')
    $data = Get-LiveText -SourceFile $script:liveTmp
    $decisionContext = Get-DecisionSnapshot -SourceFile $script:liveTmp
    if (-not (Test-LiveDataAvailable -Text $data)) {
        $why = 'empty formatter output'
        if ($data -and ("$data".Trim() -match '^Not in a live game')) { $why = 'not in a live game' }
        return [pscustomobject]@{ Ok = $false; Error = $why; Prompt = ''; ArgLine = '' }
    }
    $intent = ''
    $intentFile = Join-Path $script:dataDir 'build_intent.txt'
    if (Test-Path -LiteralPath $intentFile) {
        $lines = (Get-Content -LiteralPath $intentFile -Raw -Encoding UTF8) -split "`r?`n"
        $planLine = ''
        $defaultLine = ''
        foreach ($l in $lines) {
            if ($l -match '^PLAN\[([^\]]+)\]\s*:') {
                $name = $matches[1].Trim()
                if ($Champ -and ($name -ieq $Champ)) { $planLine = $l.Trim() }
                elseif ($name -ieq 'default') { $defaultLine = $l.Trim() }
            }
        }
        if (-not $planLine) { $planLine = $defaultLine }
        $notes = Get-CoachNotes -Lines $lines -Champ $Champ
        $intent = "$planLine`r`n$notes"
    }
    $prev = ''
    if ($script:coachSessionId -and ($script:coachSessionId -eq $script:sessionId)) {
        $prev = (Read-FileText $script:coachFile).Trim()
    }
    $nl = [Environment]::NewLine
    $gameTime = $null
    $enemies = @()
    $side = 'ME is the player'
    try {
        $live = Get-Content -LiteralPath $script:liveTmp -Raw -Encoding UTF8 | ConvertFrom-Json
        if ($Kind -ne 'plan') { $gameTime = [double]$live.gameData.gameTime }
        $mine = ''
        foreach ($p in $live.allPlayers) { if (Test-SamePlayer $p $live.activePlayer) { $mine = "$($p.team)"; break } }
        if ($mine) { $side = ("ME plays on team {0}" -f $mine.Substring(0, 1)) }
        $enemies = @($live.allPlayers | Where-Object { $mine -and ("$($_.team)" -ne $mine) } | ForEach-Object { "$($_.championName)" })
    } catch { }
    $decisionBlock = $nl + '=== DECISION RULES ===' + $nl + (Get-KnowledgeText 'knowledge/decision/DECISION_ENGINE.md')
    $playbookBlock = Get-KnowledgeText 'knowledge/tactical/TACTICAL_PLAYBOOK.md' -GameTime $gameTime -Enemies $enemies
    if ($playbookBlock) { $playbookBlock = $nl + '=== ENEMY CHAMPIONS IN THIS GAME (tendencies, not observed) ===' + $nl + $playbookBlock }
    $modeFile = Join-Path $script:dir 'coach_modes.txt'
    $modeText = ''
    if (Test-Path -LiteralPath $modeFile) { $modeText = Get-Content -LiteralPath $modeFile -Raw -Encoding UTF8 }
    $triageMode = ($modeText -match '(?im)^\s*TRIAGE\s*=\s*1\s*$')
    $experimentalMode = ($modeText -match '(?im)^\s*EXPERIMENTAL\s*=\s*1\s*$')
    $pressureMode = ($modeText -match '(?im)^\s*PRESSURE\s*=\s*1\s*$')
    $scoutNotes = ''
    $modeJsonFile = Join-Path $script:dataDir 'coach_modes.json'
    if (Test-Path -LiteralPath $modeJsonFile) {
        try {
            $modeConfig = Get-Content -LiteralPath $modeJsonFile -Raw -Encoding UTF8 | ConvertFrom-Json
            $triageMode = ($modeConfig.triage -eq $true)
            $experimentalMode = ($modeConfig.experimental -eq $true)
            $pressureMode = ($modeConfig.pressure -eq $true)
            if ($modeConfig.scoutNotes -is [string]) { $scoutNotes = $modeConfig.scoutNotes.Trim() }
        } catch { }
    }
    $modeBlock = ''
    if ($triageMode) { $modeBlock += $nl + 'TRIAGE is on. Add one line: TRIAGE: WIN PATH=... | LEVER=... | FLIP CHECK=<what would change the call>' }
    if ($experimentalMode) { $modeBlock += $nl + 'EXPERIMENTAL is on. You may add one line: EXPERIMENTAL: <unproven idea, its trigger and its risk>' }
    if ($pressureMode) { $modeBlock += $nl + 'PRESSURE is on. Prefer repeated pressure on a weakness shown by events. Never infer tilt or habits.' }
    if ($modeBlock) { $modeBlock = $nl + '=== COACH MODES ===' + $modeBlock + $nl + 'Modes never relax the rules on evidence.' }
    if ($scoutNotes) { $modeBlock += [Environment]::NewLine + '=== USER-SUPPLIED THIRD-PARTY SCOUTING (unverified unless source/sample stated) ===' + [Environment]::NewLine + $scoutNotes }
    $coachModel = "$env:LEAGUEHELPER_MODEL".Trim()
    if (-not $coachModel) {
        $modelFile = Join-Path $script:dir 'coach_model.txt'
        if (Test-Path -LiteralPath $modelFile) {
            $modelLines = Get-Content -LiteralPath $modelFile -Encoding UTF8
            foreach ($modelLine in $modelLines) {
                $candidateModel = "$modelLine".Trim()
                if ($candidateModel -and ($candidateModel -notmatch '^#')) { $coachModel = $candidateModel; break }
            }
        }
    }
    if (-not $coachModel) { $coachModel = 'opencode-go/deepseek-v4.1-flash' }
    if ($coachModel -notmatch '^[A-Za-z0-9][A-Za-z0-9._:/-]*(#[A-Za-z0-9_-]+)?$') {
        Write-Host "[$script:ts] Invalid LEAGUEHELPER_MODEL/coach_model.txt value; using default model." -ForegroundColor Yellow
        $coachModel = 'opencode-go/deepseek-v4.1-flash'
    }
    $packBlock = Get-ChampionPackBlock -Champ $Champ -Role $Role
    $macroBlock = $nl + '=== MAP PLAY NOW ===' + $nl + (Get-KnowledgeText 'knowledge/macro/SHARED_GAME_SENSE.md' -GameTime $gameTime)
    $roleBlock = ''
    if ($Role -eq 'JUNGLE') { $roleBlock = $nl + '=== JUNGLE ===' + $nl + (Get-KnowledgeText 'knowledge/jungle/ADVANCED_JUNGLE.md' -GameTime $gameTime) }
    elseif ($Role -in @('MIDDLE', 'MID')) { $roleBlock = $nl + '=== MID LANE ===' + $nl + (Get-KnowledgeText 'knowledge/mid/ADVANCED_MID_LANE.md' -GameTime $gameTime) }
    $tempoBlock = Get-JungleTempoBlock
    $planBlock = ''
    $keyBlock = ''
    if ($Kind -ne 'plan') {
        $planBlock = Get-PlanBlock
        $keyBlock = Get-KeyPlayersBlock
    }
    # Rules first, champion knowledge next, the live game last, then the request again.
    $full = $BasePrompt + $decisionBlock + $macroBlock + $roleBlock + $playbookBlock + $modeBlock + $packBlock + (Get-FocusBlock) + $planBlock + $tempoBlock + $keyBlock +
        "`r`n`r`n=== GAME DATA (live; rows start with the team, O or C; $side) ===`r`n" + $data +
        "`r`n=== BUILD INTENT (current champion only) ===`r`n" + $intent +
        "`r`n=== PREVIOUS READOUT ===`r`n" + $prev +
        "`r`n`r`nBased on the data above, answer now in the output format requested at the top."
    # The worker sends the prompt to the provider chosen in the dashboard (ui/ai.py).
    $workerExe = $env:LEAGUEHELPER_GEMINI_WORKER_EXE
    $worker = Join-Path $script:dir 'tools\gemini_worker.py'
    $pythonCmd = $null
    if (-not ($workerExe -and (Test-Path -LiteralPath $workerExe))) {
        $pythonCmd = Get-Command python -ErrorAction SilentlyContinue
        if (-not $pythonCmd) { $pythonCmd = Get-Command py -ErrorAction SilentlyContinue }
    }
    if (($workerExe -and -not (Test-Path -LiteralPath $workerExe)) -or
        (-not $workerExe -and (-not $pythonCmd -or -not (Test-Path -LiteralPath $worker)))) {
        return [pscustomobject]@{ Ok = $false; Error = 'The bundled AI worker or Python is unavailable.'; Prompt = ''; ArgLine = '' }
    }
    # One file per request kind: two workers can start in the same poll, and a
    # shared file gave the death worker the live-tick prompt.
    $promptFile = Join-Path $env:TEMP ('leaguehelper_gemini_' + $script:RunId + '_' + $Kind + '_prompt.txt')
    [System.IO.File]::WriteAllText($promptFile, $full, (New-Object System.Text.UTF8Encoding($false)))
    if ($workerExe -and (Test-Path -LiteralPath $workerExe)) {
        $script:coachExe = $workerExe
        $argLine = '--prompt-file "' + $promptFile + '" --model "' + $coachModel + '"'
    } else {
        $script:coachExe = $pythonCmd.Source
        $argLine = '"' + $worker + '" --prompt-file "' + $promptFile + '" --model "' + $coachModel + '"'
    }
    if ($argLine.Length -gt $MaxCommandLineChars) {
        return [pscustomobject]@{ Ok = $false; Error = ("prompt too large: {0} chars (limit {1})" -f $argLine.Length, $MaxCommandLineChars); Prompt = ''; ArgLine = '' }
    }
    return [pscustomobject]@{ Ok = $true; Error = ''; Prompt = $full; ArgLine = $argLine; DecisionContext = $decisionContext }
}

function Start-CoachRun {
    param([string]$ArgLine, [string]$OutFile, [string]$ErrFile)
    if (-not $ArgLine) { return $null }
    if (Test-Path -LiteralPath $OutFile) { Remove-Item -LiteralPath $OutFile -Force -ErrorAction SilentlyContinue }
    return Start-Process -FilePath $script:coachExe -ArgumentList $ArgLine -RedirectStandardOutput $OutFile -RedirectStandardError $ErrFile -NoNewWindow -PassThru
}

function Get-ChampionPackBlock {
    param([string]$Champ, [string]$Role = '', [int]$MaxChars = 3000)
    if (-not $Champ) { return '' }
    $packScript = Join-Path $script:dir 'ui\packs.py'
    $packsExe = $env:LEAGUEHELPER_PACKS_EXE
    $py = $null
    if ($packsExe -and (Test-Path -LiteralPath $packsExe)) {
        $packCommand = $packsExe
        $packArgs = @('--prompt', '--champ', "$Champ", '--max-chars', $MaxChars, '--json')
    } else {
        if (-not (Test-Path -LiteralPath $packScript)) { return '' }
        foreach ($cand in @('python', 'py')) {
            $cmd = Get-Command $cand -ErrorAction SilentlyContinue
            if ($cmd) { $py = $cmd.Source; break }
        }
        if (-not $py) { return '' }
        $packCommand = $py
        $packArgs = @($packScript, '--prompt', '--champ', "$Champ", '--max-chars', $MaxChars, '--json')
    }
    if ($Role) { $packArgs += @('--role', "$Role", '--require-role') }
    $packText = ''
    try {
        $out = & $packCommand @packArgs 2>$null
        if ($LASTEXITCODE -ne 0) { return '' }
        $raw = (($out | Out-String).Trim())
    } catch {
        return ''
    }
    if (-not $raw) { return '' }
    $parsed = $null
    try { $parsed = $raw | ConvertFrom-Json } catch { $parsed = $null }
    if ($parsed -and $parsed.ok -and $parsed.text) { $packText = "$($parsed.text)" }
    if (-not $packText) { return '' }
    return ([Environment]::NewLine + $packText)
}
try {
    Write-Host 'Checking Data Dragon assets...' -ForegroundColor DarkGray
    try { Update-DdragonAsset -Names @('item', 'champion') } catch { }
    Close-Session -Reason 'startup'
    if (-not (Test-InferenceProvider)) {
        Write-Host 'No AI provider is configured - running with built-in alerts only. Connect one in Dashboard > Setup to add AI advice.' -ForegroundColor Yellow
    }

    Write-Host 'LoL AutoCoach - ticks every ' -NoNewline -ForegroundColor Green
    Write-Host "$TickSeconds s" -NoNewline -ForegroundColor Yellow
    Write-Host ', instant death reports. Ctrl+C or close this window to stop.' -ForegroundColor Green

    # The first idle pass below performs the startup update check: the app only
    # knows it is not in a game after the first live-client poll, and an update
    # check must never run while a game is live.

    while ($true) {
        $script:ts = Get-Date -Format 'HH:mm:ss'

        if (Test-Path -LiteralPath $script:liveTmp) { Remove-Item -LiteralPath $script:liveTmp -Force -ErrorAction SilentlyContinue }
        $code = '000'
        $code = curl.exe -k -s -o $script:liveTmp -w '%{http_code}' --max-time 5 'https://127.0.0.1:2999/liveclientdata/allgamedata'
        $curlExit = $LASTEXITCODE
        $d = $null
        if ($curlExit -eq 0 -and $code -eq '200' -and (Test-Path -LiteralPath $script:liveTmp)) {
            try { $d = ((Get-Content -LiteralPath $script:liveTmp -Raw -Encoding UTF8) | ConvertFrom-Json) } catch { $d = $null }
        }

        if (-not $d -or -not $d.gameData) {
            $script:apiFails++
            if ($script:sessionActive) {
                if (-not $script:disconnected) {
                    $script:disconnected = $true
                    $script:apiDownSinceSec = Get-ElapsedSeconds
                    Send-Coverage -Action 'stop' -Reason 'disconnected'
                    $null = Send-TimelineEvent -Kind 'status' -Label ("disconnected after {0} failed polls" -f $script:apiFails) -Data @{ reason = 'live_client_unavailable'; lastGameTime = [double]$script:lastGameTime } -GameTime $script:lastGameTime
                    Publish-Record -JsonPath $script:coachMeta -TextPath $script:coachFile -Kind 'coach' -Status 'disconnected' -Text (Read-FileText $script:coachFile) -ErrorText 'live client unavailable' -ObservedGameTime $script:lastGameTime -Seq $script:seq -Extra @{ role = $script:myPosition }
                    Write-Host "[$script:ts] Live API unavailable - session kept, waiting for it to return." -ForegroundColor DarkGray
                } elseif ($script:gameResult -and (((Get-ElapsedSeconds) - $script:apiDownSinceSec) -ge 15)) {
                    # The client reported the result, so this is the end and not a dropped connection.
                    Write-Host "[$script:ts] Game over - closing session." -ForegroundColor DarkGray
                    Close-Session -Reason 'game_over'
                } elseif (((Get-ElapsedSeconds) - $script:apiDownSinceSec) -ge $NoGameEndSeconds) {
                    Write-Host "[$script:ts] No live game for $([int]$NoGameEndSeconds)s - closing session (no_game_timeout)." -ForegroundColor DarkGray
                    Close-Session -Reason 'no_game_timeout'
                }
            } else {
                Write-Host "[$script:ts] Waiting for a game..." -ForegroundColor DarkGray
            }
            Update-Workers
            if (-not $script:sessionActive) {
                if (-not $NoUpdateCheck -and ((Get-ElapsedSeconds) -ge $script:nextUpdateCheckSec)) {
                    $script:nextUpdateCheckSec = (Get-ElapsedSeconds) + ([double]$UpdateCheckHours * 3600.0)
                    try { Test-LeagueHelperUpdate } catch { }
                }
            }
            Start-Sleep -Seconds $IdleSeconds
            continue
        }
        $script:apiFails = 0
        $script:lastGoodPollAtSec = Get-ElapsedSeconds
        if ($script:disconnected) {
            $script:disconnected = $false
            Send-Coverage -Action 'start' -Reason 'reconnected'
            Write-Host "[$script:ts] Live API is back - resuming coverage." -ForegroundColor DarkGray
        }

        $g = $d.gameData
        $ap = $d.activePlayer
        $me = $null
        foreach ($p in $d.allPlayers) {
            if (Test-SamePlayer $p $ap) { $me = $p; break }
        }
        $script:myName = ''
        $script:myGameName = ''
        $script:myTagLine = ''
        $script:myPosition = ''
        if ($me) {
            $script:myName = "$($me.riotId)"
            if (-not $script:myName) { $script:myName = "$($me.riotIdGameName)" }
            if (-not $script:myName) { $script:myName = "$($me.summonerName)" }
            $script:myGameName = "$($me.riotIdGameName)"
            $script:myTagLine = "$($me.riotIdTagLine)"
            $script:myPosition = "$($me.position)"
        }
        if (-not $script:myName) {
            $script:myName = "$($ap.riotId)"
            if (-not $script:myName) { $script:myName = "$($ap.riotIdGameName)" }
            if (-not $script:myName) { $script:myName = "$($ap.summonerName)" }
            $script:myGameName = "$($ap.riotIdGameName)"
            $script:myTagLine = "$($ap.riotIdTagLine)"
            $script:myPosition = "$($ap.position)"
        }
        if ($script:myPosition -ieq 'NONE') { $script:myPosition = '' }
        $newChamp = ''
        if ($me) { $newChamp = "$($me.championName)" }

        $gt = [double]$g.gameTime
        $rollback = ($script:sessionActive -and ($gt -lt ($script:lastGameTime - 5)))
        $champChanged = ($script:sessionActive -and $script:sessionChamp -and $newChamp -and ($newChamp -ine $script:sessionChamp))
        $playerChanged = ($script:sessionActive -and $script:sessionPlayer -and $script:myName -and ($script:myName -ine $script:sessionPlayer))
        $modeChanged = ($script:sessionActive -and $script:sessionMode -and ("$($g.gameMode)" -ne $script:sessionMode))
        $mapChanged = ($script:sessionActive -and $script:sessionMap -and ("$($g.mapNumber)" -ne $script:sessionMap))
        if ($script:sessionActive -and ($rollback -or $champChanged -or $playerChanged -or $modeChanged -or $mapChanged)) {
            Write-Host "[$script:ts] New game detected (rollback=$rollback champ=$champChanged player=$playerChanged) - resetting session state." -ForegroundColor Yellow
            Start-Session -Data $d -Champ $newChamp -Reason 'new_game'
        } elseif (-not $script:sessionActive) {
            Write-Host "[$script:ts] In game as $newChamp - starting session." -ForegroundColor Green
            Start-Session -Data $d -Champ $newChamp -Reason 'game_detected'
        }
        if ($script:sessionActive -and (-not $script:gameStartAcked)) {
            if ((Get-ElapsedSeconds) -ge $script:nextSessionProbeSec) {
                $script:nextSessionProbeSec = (Get-ElapsedSeconds) + 10
                $sid = Get-ServerSessionId
                if ($sid -and ($sid -ne $script:sessionId)) {
                    $script:sessionId = $sid
                    $script:sessionIdSource = 'server'
                    $script:gameStartAttempts = 0
                    $script:gameStartNextTrySec = 0.0
                    Write-Host "[$script:ts] Adopted server session id." -ForegroundColor DarkGray
                    if ($script:planText) { Publish-GamePlan }
                }
            }
            $null = Send-GameStart
        }
        $script:lastGameTime = $gt
        $script:seq++
        if (($script:seq % 6) -eq 1) {
            Write-DebugLog ("poll seq={0} gameTime={1:0} session={2} acked={3} tickRunning={4} requests={5}/{6}" -f $script:seq, $gt, $script:sessionId, $script:gameStartAcked, [bool]$script:tickProc, $script:inferencesThisGame, $MaxInferencesPerGame)
        }
        Add-GameSnapshot -Data $d -GameTime $gt -Seq $script:seq
        Add-JungleSnapshot -Data $d -GameTime $gt
        $script:junglerSeen = Get-JunglerLastSeen -Data $d -GameTime $gt
        Add-GameEvents -Data $d

        Send-ProgressSample -Me $me -ActivePlayer $ap -GameTime $gt
        # Read on every poll, so the Tactics page and a new key apply without a restart.
        $settings = Get-CoachSettings
        $useAi = ((Test-InferenceProvider) -and -not $settings.Quiet)
        if ($useAi) { Set-CoachWorkerMode 'ai' } else { Set-CoachWorkerMode 'local' }

        $sigParts = @()
        $gearParts = @()
        if ($me -and $me.items) {
            foreach ($it in $me.items) {
                $cnt = 1
                if ($null -ne $it.count) { try { $cnt = [int]$it.count } catch { $cnt = 1 } }
                $sigParts += ("{0}x{1}" -f $it.itemID, $cnt)
                if ($it.consumable -ne $true) { $gearParts += ("{0}x{1}" -f $it.itemID, $cnt) }
            }
        }
        $sig = (($sigParts | Sort-Object) -join ',')
        if ($script:lastItemSignature -and ($sig -ne $script:lastItemSignature)) {
            $null = Send-TimelineEvent -Kind 'item' -Label ("inventory changed: {0}" -f $sig)
        }
        $script:lastItemSignature = $sig
        # Drinking a potion or placing a ward is not worth an extra AI request.
        $gearSig = (($gearParts | Sort-Object) -join ',')
        if ($script:lastGearSignature -and ($gearSig -ne $script:lastGearSignature)) { $script:forceTick = $true }
        $script:lastGearSignature = $gearSig

        $nextObj = Get-NextObjective -Data $d -GameTime $gt
        if ($nextObj -and ($nextObj.Key -ne $script:lastObjectiveKey)) {
            $script:lastObjectiveKey = $nextObj.Key
            $null = Send-TimelineEvent -Kind 'objective' -Label $nextObj.Label -Data @{ secondsLeft = [int]$nextObj.SecondsLeft; kind = $nextObj.Kind; soul = $nextObj.Soul }
            $script:forceTick = $true
        }

        # Local Beacon-style detectors are free: they never request an inference slot
        # and do not touch the existing forceTick / Gemini worker scheduling.
        # A new life needs new advice, not the call from before the death.
        if ($script:wasDead -and $me -and ($me.isDead -ne $true)) { $script:forceTick = $true }
        $localCandidates = Get-LocalAlertCandidates -Data $d -ActivePlayer $ap -Me $me -GameTime $gt -NextObjective $nextObj
        $localAlert = Select-LocalAlert -Candidates $localCandidates -GameTime $gt -Quiet:$settings.Quiet
        if ($localAlert) {
            Publish-Record -JsonPath $script:alertMeta -Kind 'alert' -Status 'ok' -Text $localAlert.Text -ErrorText '' -ObservedGameTime $gt -Seq $script:seq -Extra @{
                detector = $localAlert.Detector
                category = $localAlert.Category
                basePriority = [double]$localAlert.BasePriority
                phase = $localAlert.Phase
                phaseMultiplier = [double]$localAlert.PhaseMultiplier
                priorityScore = [double]$localAlert.PriorityScore
            }
            # Shown first, saved second: a slow server must not hold the alert back.
            $null = Send-TimelineEvent -Kind 'advice' -AdviceKind 'alert' -Text $localAlert.Text -GameTime $gt -Data @{ detector = $localAlert.Detector; category = $localAlert.Category; phase = $localAlert.Phase; priorityScore = [double]$localAlert.PriorityScore; seq = [int]$script:seq }
        }

        Update-Workers
        $myTeam = ''
        if ($me) { $myTeam = "$($me.team)" }
        Update-PlanWorker -Data $d -MyTeam $myTeam

        $bestKey = ''
        $bestT = -1.0
        $bestKiller = ''
        if ($d.events -and $d.events.Events) {
            foreach ($e in $d.events.Events) {
                if ("$($e.EventName)" -ne 'ChampionKill') { continue }
                if (-not (Test-IsVictimMe "$($e.VictimName)")) { continue }
                $et = [double]$e.EventTime
                if ($et -le $script:lastDeathT) { continue }
                $key = Get-EventKey $e
                if ($script:processedDeathKeys.ContainsKey($key)) { continue }
                if ($et -gt $bestT) { $bestT = $et; $bestKey = $key; $bestKiller = "$($e.KillerName)" }
            }
        }
        if ($bestKey) {
            $replace = $false
            if (-not $script:activeDeath) { $replace = $true }
            elseif (($script:activeDeath.Key -ne $bestKey) -and ($bestT -gt ([double]$script:activeDeath.Time + 0.001))) { $replace = $true }
            if ($replace) {
                if ($script:deathProc) {
                    Complete-Inference -RequestId $script:deathRequestId -Status 'superseded' -Data @{ reason = 'newer death detected' }
                    $script:deathRequestId = ''
                    Stop-ProcessTree $script:deathProc
                    $script:deathProc = $null
                    $script:deathWatch = $null
                }
                $deathContext = Get-DeathContext -Data $d -Me $me -ActivePlayer $ap -DeathTime $bestT -GameTime $gt -Killer $bestKiller
                New-DeathRecord -Key $bestKey -Time $bestT -Killer $bestKiller -KilledByChampion (Test-KillerIsChampion -Data $d -Killer $bestKiller) -Context $deathContext
                if (-not $useAi) { Publish-LocalDeathReport -Death $script:activeDeath -Context $deathContext }
            }
        }
        if ($useAi -and $script:activeDeath -and -not $script:deathProc -and ((Get-ElapsedSeconds) -ge $script:deathRetryAtSec)) {
            if (($script:activeDeath.State -eq 'detected') -or ($script:activeDeath.State -eq 'queued') -or ($script:activeDeath.State -eq 'failed')) {
                Start-DeathWorker
            }
        }

        # The plan goes first, so that the first advice already follows it.
        if ($useAi -and $myTeam -and (Test-GamePlanWanted -Data $d -GameTime $gt)) { Start-PlanWorker }
        if ($useAi -and -not $script:planProc -and -not $script:tickProc -and (((Get-ElapsedSeconds) -ge $script:nextTickAtSec) -or ($script:forceTick -and (Test-ForcedTickAllowed -GameTime $gt)))) {
            $script:forceTick = $false
            Start-TickWorker
        }

        Start-Sleep -Seconds $PollSeconds
    }
} finally {
    try { Close-Session -Reason 'collector_stopped' } catch { }
    Stop-Workers -DeadReason 'cancelled'
    foreach ($f in @($script:liveTmp, $script:scriptOut, ($script:scriptOut + '.err'), $script:tickOut, $script:tickErr, $script:deathOut, $script:deathErr, $script:planOut, $script:planErr)) {
        Remove-Item -LiteralPath $f -Force -ErrorAction SilentlyContinue
    }
    if ($script:InstanceMutex -and $ownsMutex) {
        try { $script:InstanceMutex.ReleaseMutex() } catch { }
        try { $script:InstanceMutex.Dispose() } catch { }
    }
}
