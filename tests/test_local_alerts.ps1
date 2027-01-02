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

$script:dataDir = Join-Path ([System.IO.Path]::GetTempPath()) ('leaguehelper-alerts-' + [guid]::NewGuid().ToString('N'))
New-Item -ItemType Directory -Force -Path $script:dataDir | Out-Null
$MaxInferencesPerGame = 40
$script:inferencesThisGame = 0
$script:myPosition = 'JUNGLE'
$script:myName = 'Me#EUW'
$script:myGameName = 'Me'
$script:myTagLine = 'EUW'
$script:lastAlertLevel = 10
$script:seenEnemyItemKeys = @{}
$script:completedItemIds = @{}
$script:lastOpponentLevel = 0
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
# 14:50 with a drake killed at 10:40: no epic monster is up, so the plain death alert is used.
$newDeath = New-Snapshot -Time 890 -Kills @(@(200.0, 'Me', 'Foe'), @(885.0, 'Me', 'Foe')) -EnemyDead $true
$newDeath.events.Events += [pscustomobject]@{ EventName = 'DragonKill'; EventTime = 640.0; DragonType = 'Fire'; KillerName = 'Me' }
$text = Get-AlertText $newDeath 'role_opponent_died'
Assert-True ($text -match 'Enemy jungler Lee Sin died at 14:45, back at 15:14') 'a new enemy jungler death gives the respawn clock'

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

# --- Situations built from death timers, objectives, and gold ---
$ocExe = $null
function New-Match {
    # Dead: champion name -> respawn seconds. Events: extra Live Client events.
    param([double]$Time, [hashtable]$Dead = @{}, $Events = @(), [double]$Gold = 200, [int]$MyCs = 90, [int]$FoeCs = 90, [int]$FoeLevel = 10)
    $players = @()
    foreach ($row in @(@('Me', 'Neeko', 'JUNGLE', 'ORDER'), @('A2', 'Ahri', 'MIDDLE', 'ORDER'), @('A3', 'Garen', 'TOP', 'ORDER'), @('A4', 'Jinx', 'BOTTOM', 'ORDER'),
                       @('E1', 'Lee Sin', 'JUNGLE', 'CHAOS'), @('E2', 'Zed', 'MIDDLE', 'CHAOS'), @('E3', 'Darius', 'TOP', 'CHAOS'), @('E4', 'Caitlyn', 'BOTTOM', 'CHAOS'))) {
        $respawn = 0.0
        if ($Dead.ContainsKey($row[1])) { $respawn = [double]$Dead[$row[1]] }
        $cs = 90; if ($row[0] -eq 'Me') { $cs = $MyCs } elseif ($row[0] -eq 'E1') { $cs = $FoeCs }
        $level = 10; if ($row[0] -eq 'E1') { $level = $FoeLevel }
        $players += @{ riotId = ($row[0] + '#EUW'); riotIdGameName = $row[0]; championName = $row[1]; position = $row[2]; team = $row[3]; level = $level
            isDead = ($respawn -gt 0); respawnTimer = $respawn; scores = @{ creepScore = $cs; deaths = 1 }; items = @() }
    }
    return (@{ gameData = @{ gameTime = $Time; gameMode = 'CLASSIC'; mapNumber = 11 }
        activePlayer = @{ riotId = 'Me#EUW'; riotIdGameName = 'Me'; riotIdTagLine = 'EUW'; currentGold = $Gold; level = 10 }
        allPlayers = $players; events = @{ Events = @($Events) } } | ConvertTo-Json -Depth 10 | ConvertFrom-Json)
}
function Get-Alerts {
    param($Data, [bool]$Respawned = $false)
    $script:wasDead = $Respawned
    $t = [double]$Data.gameData.gameTime
    $objective = Get-NextObjective -Data $Data -GameTime $t
    return Get-LocalAlertCandidates -Data $Data -ActivePlayer $Data.activePlayer -Me $Data.allPlayers[0] -GameTime $t -NextObjective $objective
}
function Get-Names { param($Alerts) return @($Alerts | ForEach-Object { $_.Detector }) }
function Get-Text { param($Alerts, [string]$Name) foreach ($a in $Alerts) { if ($a.Detector -eq $Name) { return $a.Text } } return '' }

$ace = Get-Alerts (New-Match -Time 1500 -Dead @{ 'Zed' = 30; 'Darius' = 35; 'Caitlyn' = 40 })
Assert-True ((Get-Text $ace 'numbers_advantage') -match '3 enemies down, first back at 25:30: Baron is up - take it now if you are close') 'a numbers advantage names Baron when it is up'
$short = Get-Alerts (New-Match -Time 1500 -Dead @{ 'Zed' = 16; 'Darius' = 16 })
Assert-True ((Get-Text $short 'numbers_advantage') -match 'nearest tower') 'a short window does not suggest Baron'
$behind = Get-Alerts (New-Match -Time 1180 -Dead @{ 'Ahri' = 30; 'Garen' = 20 } -Gold 1500)
Assert-True ((Get-Text $behind 'outnumbered') -match '2 allies down, all back at 20:10: do not contest Dragon') 'being outnumbered warns against the objective'
Assert-True (-not ((Get-Names $behind) -contains 'baron_spawn')) 'outnumbered players are not told to set up for Baron'
$dead = Get-Alerts (New-Match -Time 1180 -Dead @{ 'Neeko' = 40 })
Assert-True (-not ((Get-Names $dead) -contains 'baron_spawn')) 'no setup call when the player respawns after the spawn'
Assert-True (-not ((Get-Names (Get-Alerts (New-Match -Time 1500 -Dead @{ 'Neeko' = 30; 'Zed' = 30; 'Darius' = 30; 'Caitlyn' = 30 }))) -contains 'numbers_advantage')) 'a dead player is not told to take an objective'

$smite = Get-Alerts (New-Match -Time 700 -Dead @{ 'Lee Sin' = 25 })
Assert-True ((Get-Text $smite 'objective_uncontested_smite') -match 'Dragon is up and enemy jungler Lee Sin is dead until 12:05') 'enemy jungler death plus a live objective is one call'
Assert-True (-not ((Get-Names (Get-Alerts (New-Match -Time 200 -Dead @{ 'Lee Sin' = 25 }))) -contains 'objective_uncontested_smite')) 'no objective call before anything has spawned'

$prep = Get-Alerts (New-Match -Time 220 -Gold 1450)
Assert-True ((Get-Text $prep 'objective_prep') -match 'Dragon spawns at 5:00 and you hold 1450g: recall now and be back by 4:45') 'gold before an objective becomes a timed recall'
Assert-True (-not ((Get-Names $prep) -contains 'unspent_gold')) 'the generic gold alert is not added on top'

$drake = { param($t, $killer) @{ EventName = 'DragonKill'; EventTime = [double]$t; DragonType = 'Fire'; KillerName = $killer } }
$soul = Get-Alerts (New-Match -Time 1270 -Events @((& $drake 400 'E2'), (& $drake 700 'E2'), (& $drake 1000 'E2')))
Assert-True ((Get-Text $soul 'dragon_spawn') -match 'Dragon spawns at 21:40 and would give the enemy Dragon Soul') 'soul point is named'
$baron = Get-Alerts (New-Match -Time 1510 -Events @(@{ EventName = 'BaronKill'; EventTime = 1500.0; KillerName = 'E2' }))
Assert-True ((Get-Text $baron 'baron_buff') -match 'Enemy has Baron until 28:00') 'enemy Baron gives its end time'
$unknownBaron = Get-Alerts (New-Match -Time 1510 -Events @(@{ EventName = 'BaronKill'; EventTime = 1500.0; KillerName = 'Minion' }))
Assert-True (-not (Get-Text $unknownBaron 'baron_buff')) 'an unknown Baron killer is not guessed'

# Noise
Assert-True (-not (Get-Text (Get-Alerts (New-Match -Time 600 -MyCs 80 -FoeCs 90)) 'cs_behind_opponent')) 'two camps behind is not an alert'
Assert-True ((Get-Text (Get-Alerts (New-Match -Time 600 -MyCs 70 -FoeCs 90)) 'cs_behind_opponent') -match '20 behind - clear your next camps') 'a real CS gap gives an action'
$script:lastAlertLevel = 9
Assert-True (-not (Get-Text (Get-Alerts (New-Match -Time 600 -FoeLevel 10)) 'level_spike')) 'no level alert when the opponent is level'
$script:lastAlertLevel = 8
$lead = New-Match -Time 600 -FoeLevel 8
$lead.allPlayers[0].level = 9
Assert-True ((Get-Text (Get-Alerts $lead) 'level_spike') -match 'You are level 9 and Lee Sin is level 8') 'a level lead names both levels'

# --- Spike windows: who finished a full item or an ultimate level first ---
Assert-True ((Get-CompletedItemIds).Count -eq 0) 'no item catalogue means no spike calls'
'{"data":{"1":{"name":"Long Sword","gold":{"total":350,"purchasable":true},"into":["2"],"tags":[]},
"2":{"name":"Big Part","gold":{"total":2300,"purchasable":true},"into":["3"],"tags":[]},
"3":{"name":"Full Blade","gold":{"total":3000,"purchasable":true},"into":["9"],"tags":[]},
"4":{"name":"Full Hat","gold":{"total":3200,"purchasable":true},"tags":[]},
"5":{"name":"Fancy Boots","gold":{"total":2500,"purchasable":true},"tags":["Boots"]},
"9":{"name":"Ornn Blade","gold":{"total":3000,"purchasable":true},"requiredAlly":"Ornn","tags":[]}}}' | Set-Content -LiteralPath (Join-Path $script:dataDir 'items.json') -Encoding UTF8
Assert-True (((Get-CompletedItemIds).Keys | Sort-Object) -join ',' -eq '3,4,9') 'parts and boots are not full items; an Ornn upgrade does not hide the item below it'
function Get-SpikeAlerts {
    param([double]$Time, $Mine = @(), $Theirs = @(), [int]$FoeLevel = 10, $Dead = @{})
    $m = New-Match -Time $Time -FoeLevel $FoeLevel -Dead $Dead
    $m.allPlayers[0].items = @($Mine | ForEach-Object { [pscustomobject]@{ itemID = $_; displayName = "i$_" } })
    $m.allPlayers[4].items = @($Theirs | ForEach-Object { [pscustomobject]@{ itemID = $_; displayName = "i$_" } })
    return Get-Alerts $m
}
$script:fullItems = $null; $script:itemSpike = $null; $script:lastOpponentLevel = 0; $script:lastAlertLevel = 10
Assert-True (-not (Get-Text (Get-SpikeAlerts 600 @(3)) 'item_spike')) 'an item that was already there is not news'
$script:fullItems = $null
$null = Get-SpikeAlerts 600 @(1)
Assert-True (-not (Get-Text (Get-SpikeAlerts 605 @(2)) 'item_spike')) 'a part is not a spike'
Assert-True ((Get-Text (Get-SpikeAlerts 610 @(3)) 'item_spike') -match 'You finished Full Blade first \(1 full item against 0\): look for Lee Sin') 'finishing first is a window'
Assert-True ((Get-Text (Get-SpikeAlerts 625 @(3)) 'item_spike') -match 'Full Blade') 'the window is offered for 20 seconds'
Assert-True (-not (Get-Text (Get-SpikeAlerts 635 @(3)) 'item_spike')) 'and then it is old news'
Assert-True (-not (Get-Text (Get-SpikeAlerts 640 @(3) @(4)) 'item_spike')) 'catching up is not a spike'
Assert-True ((Get-Text (Get-SpikeAlerts 645 @(3) @(4, 3)) 'item_spike') -match 'Lee Sin finished Full Blade first \(2 full items against 1\): avoid an even 1v1') 'the opponent finishing first is a warning'
Assert-True (-not (Get-Text (Get-SpikeAlerts 650 @(3, 4) @(4, 3)) 'item_spike')) 'the warning ends when you catch up'
$null = Get-SpikeAlerts 655 @(3) @(3)
Assert-True (-not (Get-Text (Get-SpikeAlerts 660 @(3, 4) @(3) 10 @{ 'Ahri' = 30; 'Garen' = 30 }) 'item_spike')) 'no fight call while outnumbered'
$null = Get-SpikeAlerts 700 @() @() 10
Assert-True ((Get-Text (Get-SpikeAlerts 705 @() @() 11) 'level_spike') -match 'Lee Sin is level 11 first and you are level 10: avoid an even 1v1') 'an enemy ultimate level comes with a warning'
Assert-True (-not (Get-Text (Get-SpikeAlerts 710 @() @() 11) 'level_spike')) 'the level warning is given once'

# --- Enemy jungler last seen ---
$kill = { param($t, $k, $v, $a = @()) @{ EventName = 'ChampionKill'; EventTime = [double]$t; KillerName = $k; VictimName = $v; Assisters = @($a) } }
Assert-True ($null -eq (Get-JunglerLastSeen -Data (New-Match -Time 300 -Events @((& $kill 200 'E2' 'A2'))) -GameTime 300)) 'someone else''s kill says nothing about the jungler'
$seen = Get-JunglerLastSeen -Data (New-Match -Time 400 -Events @((& $kill 200 'E2' 'A2' @('E1')), (& $drake 350 'E1'))) -GameTime 400
Assert-True (($seen.Time -eq 350) -and ($seen.What -eq 'Dragon')) 'the newest sighting wins'
$seen = Get-JunglerLastSeen -Data (New-Match -Time 300 -Events @((& $kill 200 'E2' 'A2' @('E1')))) -GameTime 300
Assert-True ($seen.What -eq 'kill on Ahri') 'an assist counts'
$seen = Get-JunglerLastSeen -Data (New-Match -Time 300 -Events @(@{ EventName = 'TurretKilled'; EventTime = 250.0; TurretKilled = 'Turret_T1_C_05_A'; KillerName = 'E1'; Assisters = @() })) -GameTime 300
Assert-True ($seen.What -eq 'mid tower') 'a mid tower is named'
$script:junglerSeen = @{ Time = 600.0; What = 'kill on Ahri' }
Assert-True ((Get-JungleTempoBlock) -match 'last seen at 10:00 \(30s before this data\): kill on Ahri\. Position since then is unknown') 'the AI gets the same sighting'

# --- What the AI gets to read ---
$script:dir = $root
$rules = Get-KnowledgeText 'knowledge/macro/SHARED_GAME_SENSE.md' -GameTime 600
Assert-True (($rules -match '## EARLY') -and ($rules -notmatch '## MID|## LATE')) 'only the current phase is sent'
Assert-True ((Get-KnowledgeText 'knowledge/macro/SHARED_GAME_SENSE.md' -GameTime 1600) -match '## LATE') 'late game gets late game advice'
Assert-True ((Get-KnowledgeText 'knowledge/macro/SHARED_GAME_SENSE.md') -match '(?s)## EARLY.*## MID.*## LATE') 'the game plan sees every phase'
$jungle = Get-KnowledgeText 'knowledge/jungle/ADVANCED_JUNGLE.md' -GameTime 900
Assert-True (($jungle -match '## ALWAYS') -and ($jungle -match '## MID') -and ($jungle -notmatch '## EARLY')) 'role rules for every phase stay in'
$foes = Get-KnowledgeText 'knowledge/tactical/TACTICAL_PLAYBOOK.md' -GameTime 900 -Enemies @('Lee Sin', 'Zed', 'Garen')
Assert-True (($foes -match '- Lee Sin: Strong early') -and ($foes -match '- Zed: Needs a target alone') -and ($foes -notmatch 'Kindred|Malphite')) 'only enemies in this game are described'
Assert-True (-not (Get-KnowledgeText 'knowledge/tactical/TACTICAL_PLAYBOOK.md' -GameTime 900 -Enemies @('Garen'))) 'no matching enemy means no heading either'
Assert-True ((Get-KnowledgeText 'knowledge/decision/DECISION_ENGINE.md' -GameTime 900) -match 'skilled ranked solo-queue carry') 'the decision rules are always complete'
$notes = Get-CoachNotes -Champ 'Rengar' -Lines @('PLAN[Rengar]: A -> B', 'Notes for the coach:', '- Plan syntax: x', '- Nunu: x', '- Boots priority: x', '- my own note')
Assert-True ($notes -eq "- Boots priority: x`r`n- my own note") 'file format notes and notes for Nunu are left out'
Update-Roster -Data (New-Match -Time 600)
Assert-True ((Get-ChampionOf 'E2') -eq 'Zed') 'the AI gets a champion instead of a player name'
Assert-True ((Get-ChampionOf 'Turret_T1') -eq 'Turret_T1') 'an unknown name stays as it is'

# Selection: hold, cooldown and quiet mode
$script:fakeNow = 1000.0
function Get-ElapsedSeconds { return $script:fakeNow }
function Reset-Alerts { $script:alertHistory = New-Object 'System.Collections.Generic.List[object]'; $script:lastAlertAtSec = -100000.0; $script:lastAlertScore = 0.0 }
$script:AlertCooldownSeconds = 300.0
$script:AlertHistoryLimit = 20
function New-Candidate { param($Name, $Base, $Category = 'objectives', $Text = 'x') return [pscustomobject]@{ Detector = $Name; BasePriority = $Base; Category = $Category; Text = $Text } }
Reset-Alerts
Assert-True ((Select-LocalAlert -Candidates @((New-Candidate 'baron_spawn' 88)) -GameTime 1500).Detector -eq 'baron_spawn') 'the first alert is shown'
$script:fakeNow = 1005.0
Assert-True ($null -eq (Select-LocalAlert -Candidates @((New-Candidate 'unspent_gold' 75 'reset_timing')) -GameTime 1505)) 'a weaker alert does not replace one that is 5 seconds old'
Assert-True ((Select-LocalAlert -Candidates @((New-Candidate 'outnumbered' 112)) -GameTime 1505).Detector -eq 'outnumbered') 'a more important alert replaces it at once'
$script:fakeNow = 1030.0
Assert-True ((Select-LocalAlert -Candidates @((New-Candidate 'unspent_gold' 75 'reset_timing')) -GameTime 1530).Detector -eq 'unspent_gold') 'the held alert was not used up'
Reset-Alerts
Assert-True ($null -eq (Select-LocalAlert -Candidates @((New-Candidate 'cs_behind_opponent' 45 'wave_management')) -GameTime 600 -Quiet)) 'quiet mode drops low-value alerts'
Assert-True ($null -ne (Select-LocalAlert -Candidates @((New-Candidate 'numbers_advantage' 110)) -GameTime 600 -Quiet)) 'quiet mode keeps decisive calls'

# Settings, provider and the death report without AI
$settings = Get-CoachSettings
Assert-True ((-not $settings.Quiet) -and ($settings.Learning -eq 'auto')) 'missing settings use safe defaults'
Set-Content -LiteralPath (Join-Path $script:dataDir 'coach_modes.json') -Value '{"quiet":true,"learning":"off"}' -Encoding UTF8
$settings = Get-CoachSettings
Assert-True ($settings.Quiet -and ($settings.Learning -eq 'off')) 'quiet and learning settings are read'
Set-Content -LiteralPath (Join-Path $script:dataDir 'coach_modes.json') -Value 'not json' -Encoding UTF8
Assert-True (-not (Get-CoachSettings).Quiet) 'a broken settings file does not stop coaching'
Assert-True (-not (Test-InferenceProvider)) 'no key and no OpenCode means local coaching'
Set-Content -LiteralPath (Join-Path $script:dataDir 'gemini_api_key.dpapi') -Value 'x'
Assert-True (Test-InferenceProvider) 'a key saved later is noticed'
Assert-True ((Get-AiProviderChoice) -eq 'auto') 'no saved choice means automatic'
Set-Content -LiteralPath (Join-Path $script:dataDir 'ai_provider.json') -Value '{"provider":"opencode","model":"claude-agent/haiku"}' -Encoding UTF8
Assert-True (((Get-AiProviderChoice) -eq 'opencode') -and (Test-InferenceProvider)) 'OpenCode can be chosen while a Gemini key is saved'
Remove-Item -LiteralPath (Join-Path $script:dataDir 'ai_provider.json')

$match = New-Match -Time 285 -Dead @{ 'Neeko' = 12 } -Gold 900
$context = Get-DeathContext -Data $match -Me $match.allPlayers[0] -ActivePlayer $match.activePlayer -DeathTime 280 -GameTime 285
Assert-True (($context.gold -eq 900) -and ($context.objective -eq 'Dragon') -and ($context.objectiveIn -eq 20) -and ($context.backAt -eq 297)) 'a death records gold, respawn and the next objective'
$script:published = $null
function Publish-Record { param($JsonPath, $TextPath, $Kind, $Status, $Text, $ErrorText, $ObservedGameTime, $Seq, $Extra, $SourceAgeSec) $script:published = @{ Kind = $Kind; Status = $Status; Text = $Text; Extra = $Extra } }
$script:savedAdvice = @()
function Send-TimelineEvent { param($Kind, $AdviceKind, $Text, $GameTime, $Data) $script:savedAdvice += "$AdviceKind $($Data.eventId) $($Data.source)" }
$script:processedDeathKeys = @{}
$script:lastDeathT = -1.0
$script:activeDeath = [pscustomobject]@{ Key = 'k'; Clock = '4:40'; Killer = 'E1'; KilledByChampion = $true; Time = 280.0; GameTime = 285.0; Seq = 4; DetectedAtUtc = '' }
Publish-LocalDeathReport -Death $script:activeDeath -Context $context
Assert-True (($script:published.Status -eq 'ok') -and ($script:published.Extra.doNow -match 'Spend your 900g now. Then go toward Dragon \(5:00\)')) 'the local death report gives the next step'
Assert-True (($script:published.Extra.hypotheses.Count -eq 0) -and ($null -eq $script:activeDeath) -and $script:processedDeathKeys['k']) 'the local death report never guesses a cause and is not repeated'

# Respawn call
$fight = Get-Alerts (New-Match -Time 1180 -Dead @{ 'Zed' = 30 }) $true
Assert-True ((Get-Text $fight 'respawn_call') -match '4v3, FIGHT: Zed is dead until 20:10.*Dragon is up') 'coming back with more players says fight, until when and for what'
$wait = Get-Alerts (New-Match -Time 1180 -Dead @{ 'Ahri' = 30; 'Jinx' = 12 }) $true
Assert-True ((Get-Text $wait 'respawn_call') -match '3v4, WAIT: Ahri is back at 20:10') 'coming back with fewer players says wait; an ally back within 15s counts'
Assert-True (-not (Get-Text (Get-Alerts (New-Match -Time 1180) $true) 'respawn_call')) 'an even map without a threat gives no call'
$fed = New-Match -Time 1180 -Dead @{ 'Darius' = 30 }
foreach ($p in $fed.allPlayers) { if ($p.championName -eq 'Zed') { $p.scores | Add-Member kills 7 } else { $p.scores | Add-Member kills 1 } }
Assert-True ((Get-Text (Get-Alerts $fed $true) 'respawn_call') -match '4v3, CAREFUL: Zed 7/1 is alive') 'one extra player is not enough against a fed enemy'
Assert-True (-not (Get-Text (Get-Alerts (New-Match -Time 1180 -Dead @{ 'Zed' = 30 })) 'respawn_call')) 'the call is only made when the player comes back'
$kept = Get-Names (Remove-ConflictingAlerts -Candidates @((New-Candidate 'respawn_call' 120), (New-Candidate 'numbers_advantage' 110)))
Assert-True (($kept -join ',') -eq 'respawn_call') 'the respawn call replaces the plain numbers alert'

# AI game plan
$planText = "**WIN:** Fight at level 6`nPLAY THROUGH: Ahri, she sets up picks`nSHUT DOWN: Garen is strong`nEARLY: full clear then gank`nSWING PLAY: flank with R at Dragon`nAVOID: 1v1 Lee Sin"
$lines = ConvertFrom-GamePlan -Text $planText -Data $fed -MyTeam 'ORDER'
Assert-True (($lines.Count -eq 5) -and ($lines[0].text -eq 'Fight at level 6') -and (@($lines | ForEach-Object { $_.key }) -notcontains 'threat')) 'a plan line that names a champion of the wrong team is dropped'
Assert-True ((ConvertFrom-GamePlan -Text "WIN: x`nEARLY: y" -Data $fed -MyTeam 'ORDER').Count -eq 0) 'an incomplete plan is not used'

# A failed AI death report still shows the facts, once, and can still be replaced.
$MaxSourceAgeSeconds = 90
$script:processedDeathKeys = @{}
$script:activeDeath = [pscustomobject]@{ Key = 'k2'; Clock = '4:40'; Killer = 'E1'; KilledByChampion = $true; Time = 280.0; GameTime = 285.0; Seq = 4; DetectedAtUtc = ''; DetectedAtSec = $script:fakeNow; Context = $context; LocalShown = $false }
Publish-DeathFailure -Death $script:activeDeath -Reason 'timeout'
Assert-True (($script:published.Status -eq 'ok') -and ($script:published.Extra.source -eq 'local') -and $script:activeDeath -and -not $script:processedDeathKeys['k2']) 'a failed AI death report falls back to the observed facts and may be retried'
$script:published = $null
Publish-DeathFailure -Death $script:activeDeath -Reason 'timeout'
Assert-True ($null -eq $script:published) 'a second failure does not publish old facts as new'
Assert-True (($script:savedAdvice -join ',') -eq 'death k local,death k2 local') 'each local death report is saved to history once'

# Who gained from an event
Update-Roster -Data $fed
$facts = Get-EventFacts ([pscustomobject]@{ EventName = 'ChampionKill'; KillerName = 'Turret_T2_L_03_A'; VictimName = 'A2' })
Assert-True (($facts.side -eq 'enemy') -and ($facts.target -eq 'Ahri')) 'a tower kill on an ally counts for the enemy'
Assert-True ((Get-EventFacts ([pscustomobject]@{ EventName = 'TurretKilled'; TurretKilled = 'Turret_TChaos_L1_P3_1'; KillerName = 'Minion_T100' })).side -eq 'mine') 'an enemy tower counts for your team'
Assert-True ((Get-EventFacts ([pscustomobject]@{ EventName = 'DragonKill'; KillerName = 'E1' })).side -eq 'enemy') 'the killer decides who took a monster'
Remove-Item -LiteralPath $script:dataDir -Recurse -Force
Write-Host 'Local alert tests passed.'
