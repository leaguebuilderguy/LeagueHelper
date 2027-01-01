$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
$scriptPath = Join-Path $root 'Get-LiveGame.ps1'
$temp = Join-Path ([System.IO.Path]::GetTempPath()) ('leaguehelper-live-state-' + [guid]::NewGuid().ToString('N'))
New-Item -ItemType Directory -Force -Path $temp | Out-Null
$oldDataDir = $env:LEAGUEHELPER_DATA_DIR
try {
    $env:LEAGUEHELPER_DATA_DIR = $temp
    Set-Content -LiteralPath (Join-Path $temp 'items.json') -Value '{"data":{}}' -Encoding UTF8
    $fixture = @{
        gameData = @{ gameTime = 600.0; gameMode = 'CLASSIC' }
        activePlayer = @{
            riotId = 'Self#TEST'; championName = 'Neeko'; level = 10; currentGold = 500
            abilities = @{
                Q = @{ abilityLevel = 3 }; W = @{ abilityLevel = 2 }
                E = @{ abilityLevel = 2 }; R = @{ abilityLevel = 1 }
            }
            championStats = @{
                currentHealth = 900; maxHealth = 1200; attackDamage = 80
                abilityPower = 120; armor = 60; magicResist = 40; moveSpeed = 340; attackRange = 575
            }
            fullRunes = @{ keystone = @{ displayName = 'Electrocute' } }
        }
        allPlayers = @(
            @{
                riotId = 'Self#TEST'; riotIdGameName = 'Self'; championName = 'Neeko'; position = 'JUNGLE'; team = 'ORDER'
                level = 10; isDead = $false; respawnTimer = 0
                scores = @{ kills = 3; deaths = 1; assists = 4; creepScore = 90 }
                items = @()
            },
            @{
                riotId = 'Enemy#TEST'; championName = 'LeeSin'; position = 'JUNGLE'; team = 'CHAOS'
                level = 9; isDead = $true; respawnTimer = 17.2
                scores = @{ kills = 2; deaths = 3; assists = 1; creepScore = 80 }
                items = @()
            }
        )
        events = @{ Events = @(@{ EventName = 'ChampionKill'; EventTime = 590.0; KillerName = 'Self'; VictimName = 'Enemy#TEST' }) }
    }
    $fixturePath = Join-Path $temp 'allgamedata.json'
    $fixture | ConvertTo-Json -Depth 20 | Set-Content -LiteralPath $fixturePath -Encoding UTF8
    $output = & $scriptPath -Source $fixturePath
    $joined = $output -join [Environment]::NewLine
    if ($joined -notmatch 'O Neeko J .*\| UP') { throw 'Our alive state was not exposed in team output.' }
    if ($joined -notmatch 'C LeeSin J .*\| DEAD\(18s\)') { throw 'Enemy jungler death timer was not exposed accurately.' }
    if ($joined -notmatch 'EV 9:50 K Neeko>LeeSin') { throw 'Events must name champions.' }
    if ($joined -match '#TEST') { throw 'Player names must not reach the coach.' }
    if ($joined -notmatch 'STATS HP 900/1200 .* MS 340 Range 575') { throw 'Own attack range was not exposed in the stats line.' }
    $fixture.activePlayer.championStats.Remove('attackRange')
    $fixture | ConvertTo-Json -Depth 20 | Set-Content -LiteralPath $fixturePath -Encoding UTF8
    $joined = (& $scriptPath -Source $fixturePath) -join [Environment]::NewLine
    if ($joined -notmatch '(?m)MS 340\r?$') { throw 'A missing attack range must be left out, not invented.' }
    Write-Host 'Live game formatter life-state test passed.'
}
finally {
    if ($oldDataDir) { $env:LEAGUEHELPER_DATA_DIR = $oldDataDir }
    else { Remove-Item Env:LEAGUEHELPER_DATA_DIR -ErrorAction SilentlyContinue }
    Remove-Item -LiteralPath $temp -Recurse -Force -ErrorAction SilentlyContinue
}
