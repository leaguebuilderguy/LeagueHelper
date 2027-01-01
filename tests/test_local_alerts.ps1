# Runs AutoCoach's detector and pacing functions without starting its game loop.
$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
. (Join-Path $root 'common.ps1')
$tokens = $null
$errors = $null
$ast = [System.Management.Automation.Language.Parser]::ParseFile((Join-Path $root 'AutoCoach.ps1'), [ref]$tokens, [ref]$errors)
foreach ($fn in $ast.FindAll({ param($n) $n -is [System.Management.Automation.Language.FunctionDefinitionAst] }, $false)) {
    . ([scriptblock]::Create($fn.Extent.Text))
}
function Assert-True { param($Condition, [string]$Message) if (-not $Condition) { throw "FAIL - $Message" } Write-Host "ok - $Message" }

$MaxInferencesPerGame = 40
$script:inferencesThisGame = 0
$script:myPosition = 'JUNGLE'
$script:myName = 'Me#EUW'
$script:myGameName = 'Me'
$script:myTagLine = 'EUW'
$script:lastAlertLevel = 10
$script:seenEnemyItemKeys = @{}
$script:jungleHistory = New-Object 'System.Collections.Generic.List[object]'

function New-Snapshot {
    param([double]$Time, [int]$EnemyCs = 80, $Kills = @(), [bool]$EnemyDead = $false, [bool]$MeDead = $false, [double]$Gold = 200)
    $events = @()
    foreach ($k in $Kills) { $events += @{ EventName = 'ChampionKill'; EventTime = $k[0]; KillerName = $k[1]; VictimName = $k[2] } }
    $respawn = 0
    if ($EnemyDead) { $respawn = 24 }
    return (@{
        gameData = @{ gameTime = $Time }
        activePlayer = @{ riotId = 'Me#EUW'; riotIdGameName = 'Me'; riotIdTagLine = 'EUW'; currentGold = $Gold; level = 10 }
        allPlayers = @(
            @{ riotId = 'Me#EUW'; riotIdGameName = 'Me'; championName = 'Neeko'; position = 'JUNGLE'; team = 'ORDER'; level = 10; isDead = $MeDead; scores = @{ creepScore = 90 }; items = @() },
            @{ riotId = 'Ally#EUW'; riotIdGameName = 'Ally'; championName = 'Ahri'; position = 'MIDDLE'; team = 'ORDER'; level = 10; scores = @{ creepScore = 90 }; items = @() },
            @{ riotId = 'Foe#EUW'; riotIdGameName = 'Foe'; championName = 'Lee Sin'; position = 'JUNGLE'; team = 'CHAOS'; level = 9; isDead = $EnemyDead; respawnTimer = $respawn; scores = @{ creepScore = $EnemyCs }; items = @() },
            @{ riotId = 'Foe2#EUW'; riotIdGameName = 'Foe2'; championName = 'Zed'; position = 'MIDDLE'; team = 'CHAOS'; level = 9; scores = @{ creepScore = 80 }; items = @() }
        )
        events = @{ Events = $events }
    } | ConvertTo-Json -Depth 10 | ConvertFrom-Json)
}
function Get-AlertText {
    param($Data, [string]$Detector, $Objective = $null)
    $found = Get-LocalAlertCandidates -Data $Data -ActivePlayer $Data.activePlayer -Me $Data.allPlayers[0] -GameTime $Data.gameData.gameTime -NextObjective $Objective
    foreach ($c in $found) { if ($c.Detector -eq $Detector) { return $c.Text } }
    return ''
}

Add-JungleSnapshot -Data (New-Snapshot -Time 600 -EnemyCs 80) -GameTime 600
Add-JungleSnapshot -Data (New-Snapshot -Time 630 -EnemyCs 88) -GameTime 630
$tempo = Get-JungleTempoBlock
Assert-True ($tempo -match 'Lee Sin L9, CS88; observed delta over 30s: CS \+8') 'enemy jungler CS and CS change reach the coaching prompt'

$oldDeath = New-Snapshot -Time 700 -Kills @(, @(200.0, 'Me', 'Foe'))
Assert-True (-not (Get-AlertText $oldDeath 'role_opponent_died')) 'an old enemy jungler death is not announced again'
$newDeath = New-Snapshot -Time 700 -Kills @(@(200.0, 'Me', 'Foe'), @(695.0, 'Me', 'Foe')) -EnemyDead $true
$text = Get-AlertText $newDeath 'role_opponent_died'
Assert-True ($text -match 'Enemy jungler Lee Sin died at 11:35, back at 12:04') 'a new enemy jungler death gives the respawn clock'

$won = New-Snapshot -Time 700 -Kills @(@(693.0, 'Me', 'Foe'), @(695.0, 'Ally', 'Foe2'), @(697.0, 'Foe', 'Ally'))
Assert-True ((Get-AlertText $won 'teamfight_burst') -match '2 enemies and 1 allies died in 10s: you have the numbers') 'a won fight suggests converting'
$lost = New-Snapshot -Time 700 -Kills @(@(693.0, 'Foe', 'Me'), @(695.0, 'Turret_T2', 'Ally'), @(697.0, 'Me', 'Foe2'))
$text = Get-AlertText $lost 'teamfight_burst'
Assert-True (($text -match 'outnumbered') -and ($text -notmatch 'take an objective')) 'a lost fight does not suggest an objective'

$objective = [pscustomobject]@{ Kind = 'elder'; Label = 'elder'; SecondsLeft = 40.0 }
Assert-True ((Get-AlertText (New-Snapshot -Time 1800) 'dragon_spawn' $objective) -match 'Elder Dragon spawns at 30:40') 'objective alert shows the spawn clock'
Assert-True ((Get-AlertText (New-Snapshot -Time 700 -Gold 1500 -MeDead $true) 'unspent_gold') -match 'buy before you respawn') 'gold alert while dead does not say recall'

$script:inferencesThisGame = 5
Assert-True (Test-ForcedTickAllowed -GameTime 60) 'early events may request a tick'
$script:inferencesThisGame = 30
Assert-True (-not (Test-ForcedTickAllowed -GameTime 900)) 'a busy early game cannot spend the late-game budget'
Assert-True (Test-ForcedTickAllowed -GameTime 1800) 'saved requests are released later'
$script:inferencesThisGame = 39
Assert-True (Test-ForcedTickAllowed -GameTime 2400) 'the full budget is available after 35:00'
Write-Host 'Local alert tests passed.'
