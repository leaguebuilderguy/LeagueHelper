# LeagueHelper Architecture

- Last reviewed: 2026-12-31
- Reviewed against: main at 9fa2d66 (v1.0.3)
- Native Windows verification: tracked separately in docs/NOTES_TEMPLATE.md; physical overlay validation remains required.
- Repository: leaguebuilderguy/LeagueHelper
- Default branch: main

## 1. Product Overview

LeagueHelper is a local League of Legends coaching application.

It combines:
- Read-only Riot game-state collection.
- PowerShell-based live game monitoring.
- Local deterministic tactical detectors.
- Champion, role and matchup knowledge.
- Gemini-based AI coaching.
- Optional OpenCode inference, chosen in Setup or used when no Gemini key is saved.
- A local Python dashboard and tactical interface.
- A transparent, click-through Windows overlay.
- Persistent coaching history and action delivery.

The product is a coaching engine first.

The desktop application, dashboard and overlay are interfaces supporting that engine. They are not the primary product differentiator.

## 2. System Map

The main runtime flow is:

```text
League of Legends
    |
    v
Riot Live Client Data API
https://127.0.0.1:2999
    |
    v
AutoCoach.ps1
    |
    +--> Live game snapshots and event collection
    |
    +--> Local Beacon-style detectors
    |       |
    |       v
    |   alert_latest.json
    |
    +--> Get-LiveGame.ps1
    |       |
    |       v
    |   Formatted game-state snapshot
    |
    +--> Champion and role knowledge
    |       |
    |       +--> ui/packs.py
    |       |       |
    |       |       v
    |       |   Champion pack prompt (3000 chars default)
    |       |
    |       +--> knowledge/
    |
    +--> Build coaching prompt
    |       |
    |       +--> Decision engine
    |       +--> Tactical playbook
    |       +--> Coach modes
    |       +--> Shared game sense
    |       +--> Champion pack
    |       +--> Jungle or mid knowledge
    |       +--> Observed enemy jungle tracking
    |       +--> Current game state
    |       +--> Build intent
    |       +--> Previous coaching readout
    |       |
    |       v
    |   Inference provider (one is chosen per request)
    |       |
    |       +--> Gemini Interactions API (ui/gemini.py)
    |       |
    |       +--> OpenCode 2 CLI (chosen in Setup, or no Gemini key)
    |       Both start through tools/gemini_worker.py and ui/ai.py
    |
    +--> coach_latest.json / death_latest.json / alert_latest.json
    |       |
    |       v
    |   read by ui/server.py
    |
    +--> HTTP POST /api/events
            |
            v
       ui/server.py
            |
            +--> ui/timeline.py --> SQLite timeline.db
            |
            +--> GET /api/action
            |       |
            |       v
            |   Unified action selection
            |
            +--> GET /api/game
            +--> GET /api/coach
            +--> GET /api/death
            +--> Other dashboard APIs
            |
            v
       User interfaces
            |
            +--> ui/index.html
            +--> ui/tactics.html
            +--> ui/overlay.html
```

## 3. Entry Points

### Start-LeagueHelper.cmd

Main Windows desktop launcher.

Behavior:
- Starts LeagueHelper.exe when the packaged executable exists.
- Otherwise launches tools/desktop_app.py using Python.
- Supports a console development mode.

### tools/desktop_app.py

Unified Windows desktop supervisor.

Responsibilities:
- Start and supervise the Python server.
- Start and supervise AutoCoach.ps1.
- Manage the system tray icon on its own Windows message-loop thread.
- Register global overlay recovery shortcuts.
- Manage the overlay window and keep it out of the Windows taskbar.
- Show the dashboard in its own window (tools/dashboard_window.py), or in the browser when WebView2 cannot be used.
- Restart AutoCoach.
- Manage process shutdown.
- Manage overlay click-through and edit mode.
- Preserve user configuration.
- Handle desktop updater actions, including scheduled stable-release checks and safe deferral while the League game process is active.
- Allow one instance per Windows session (tools/single_instance.py): a second launch brings the dashboard forward and exits; an unresponsive instance is closed only after the user agrees.
- Write child-process output directly to logs/server.log and logs/autocoach.log. Children must never write into a pipe read by the desktop process: a hung reader froze AutoCoach.
- Write thread stacks to logs/hang.log if Python stops responding, and end the process if Quit takes longer than 45 seconds.
- Offer a debugging run (started automatically in debug mode) that records desktop lifecycle, overlay and updater events and exports a privacy-scoped diagnostic ZIP.

It does not automatically restart a child process that exits. AutoCoach can be restarted from the tray menu.

The desktop supervisor is optional.

It must never become a hard dependency for the standalone dashboard or coaching scripts.

### tools/dashboard_window.py

The LeagueHelper window. It shows the same page that the local server gives a browser, in a normal window with a dark Windows title bar and a taskbar button.

- Opens at launch, except with `--startup` (used when Windows starts the app) or `--no-browser`. Reopened by a left click on the tray icon, the tray menu or a second launch.
- X closes the window and frees its memory. The app and coaching keep running in the tray; only Quit ends them.
- When a match starts an open window is hidden, its page is told it is not visible and WebView2 is asked to use little memory. The page stays loaded so sound and voice alerts continue. After the match it returns on Review behind other windows, without taking focus, and its taskbar button flashes. A closed window stays closed.
- Place, size and maximized state are kept in dashboard_window.json.
- If WebView2 is missing, fails or does not answer in 30 seconds, the dashboard opens in the browser for the rest of that run.

tests/check_dashboard_window.py drives the real window on Windows in CI, from source and packaged.

### tools/spell_timer.py

Optional enemy summoner spell timers (ADR-029), off by default. desktop_app.py starts it as its own process (`--spell-timer`) while `enabled` is true in spell_timer.json, checks every 3 seconds, and stops trying after three early exits until the setting is switched off and on again. Output goes to logs/spelltimer.log.

- It draws with Pillow into layered Win32 windows that are always on top and never activate, so clicks work without taking focus from League. A click also shows −5 s and −10 s buttons for a few seconds to correct a late click. The coaching overlay stays click-through.
- ui/spelltimer.py holds the logic without a window: settings, cooldowns, ping reading, timers in game time. The server uses it too.
- It polls GET /api/spell-timer and GET /api/game. Haste from boots comes from the current item texts. The Cosmic Insight tick (CI) appears only for enemies whose rune trees include Inspiration.
- Unleashed Teleport (from 10:00) depends on level. For top laners the finished role quest is assumed because it cannot be seen. Smite and the extra Teleport from the top quest are not timed.
- The test-only `ultimates` setting adds one column for enemy ultimates. They start from "used R" pings or a click. Length comes from Riot's champion file by level, minus item haste; form swaps and charges are not timed.
- Chat reading captures the chosen area once a second while League is in front, and ignores lines whose chat time is more than 15 seconds old.

- Other summoner spell haste cannot be seen, so the player adds it: a left click on an enemy portrait adds 5, a right click removes 5 (0 to 50). It lasts for the game and corrects running timers. It is not used for ultimates.

tests/check_spell_timer.py clicks the real window in CI.

### tools/game_keys.py

Overlay shortcuts while League is in front. Windows' normal global hotkeys do not arrive there, so the desktop app also looks at the state of these few keys 33 times a second, only during a match. It records no other key and sends none. Holding Ctrl and the left Alt for 0.2 seconds unlocks the cards until release, without taking focus from League. `Once` makes sure both ways of listening count as one press.

### tools/xp_reader.py

Optional reading of the player's own experience bar (ADR-032). Every 2 seconds, only in a match, only with the overlay visible and the setting on, and only while League is the front window, it captures the small area beside the player's own portrait and measures how far the purple line is filled. The interface size is found from the picture; game files are not read. The picture is dropped at once. Only one number between 0 and 1 goes to the local server, which forgets it after 12 seconds. It needs Pillow and the Windows window lookup, both already used by the app.

### tools/desktop_diagnostics.py

Installed-app verification capture, started automatically in debug mode and otherwise opt-in. It persists a test session across app restarts, records selected desktop events and Pass/Fail/Blocked acceptance results, and exports a ZIP containing the run event log plus desktop.log and update.log rotations. It excludes credentials, user configuration, SQLite history, runtime game snapshots and screenshots. The user explicitly confirms before starting and exporting; desktop logs should be reviewed before sharing because child-process output may contain game-context details.

### Start-Ui.cmd

Standalone dashboard launcher.

Responsibilities:
- Start ui/server.py.
- Wait for GET /api/health.
- Open the local dashboard in the browser.

Default address:

```text
http://127.0.0.1:7777
```

The port can be overridden using LEAGUEHELPER_PORT.

### ui/server.py

Local HTTP server implemented with Python standard-library components.

Uses ThreadingHTTPServer.

Responsibilities:
- Serve the dashboard.
- Serve the tactics interface.
- Serve the overlay page.
- Expose local JSON APIs.
- Read runtime coaching files.
- Maintain local write-token protection.
- Coordinate timeline storage.
- Expose the unified /api/action interface.

No npm, React or frontend build system is required.

### Start-AutoCoach.cmd

Standalone coaching launcher.

Starts AutoCoach.ps1 with the local timeline endpoint:

```text
http://127.0.0.1:7777/api/events
```

The port follows LEAGUEHELPER_PORT (default 7777).

### AutoCoach.ps1

Main coaching and game-monitoring engine.

Responsibilities:
- Poll the Riot Live Client Data API.
- Detect game starts, endings and reconnections.
- Maintain game sessions.
- Collect game snapshots.
- Track observed enemy jungle information.
- Detect deaths.
- Generate coaching requests.
- Run local tactical detectors.
- Manage inference workers.
- Publish runtime JSON envelopes.
- Send events to the local timeline server.

PowerShell 5.1+ compatibility is required.

### Get-LiveGame.ps1

Game-state formatting utility.

AutoCoach passes the current Live Client snapshot to this script.

It produces compact coaching-ready game information, including:
- Game clock and mode.
- Players and their teams.
- Champions and positions.
- Levels and K/D/A.
- CS, the player's current gold, and item gold values for every player and team.
- Items.
- Ability ranks, keystone and combat stats (including attack range) for the player.
- Dragon/Elder and Baron timers.
- Recent game events.
- Observed player alive/dead state and respawn timer when the Live Client snapshot provides them.

This formatted information is included in coaching prompts. The death state is a global numbers signal only; it does not reveal live champion coordinates, lane priority, vision or jungle-camp availability.

### Get-DraftData.ps1

Champ-select data utility.

Uses common.ps1 and the League Client local API to collect:
- Current draft phase.
- Team champions.
- Enemy champions.
- Assigned positions.
- Bans.
- Pending draft actions.

### Get-MyProfile.ps1

Player profile and champion-pool utility.

Uses the League Client local API to collect:
- Summoner identity.
- Ranked information.
- Champion mastery.
- Recent match history.
- Recent champion performance.

These utilities are separate from the primary live coaching loop.

## 4. Live Coaching and Intelligence

### 4.1 Game-state collection

AutoCoach.ps1 directly polls:

```text
https://127.0.0.1:2999/liveclientdata/allgamedata
```

This is the local Riot Live Client Data API.

ui/server.py also polls this endpoint to build dashboard game state.

The application uses observed game information only.

It does not read game process memory.

### 4.2 Local tactical detection

Local Beacon-style detectors run inside AutoCoach.ps1.

They evaluate observed game information and produce candidates for immediate tactical alerts.

Examples include:
- Dragon/Elder and Baron spawn windows.
- Level spikes.
- Unspent gold opportunities.
- Teamfight kill bursts.
- Enemy item completions.
- Spike windows: you or your direct opponent finish a full item first, or the opponent reaches level 6, 11 or 16 first. Full items come from the cached item catalogue (items.json), not from the scoreboard price.
- Direct opponent deaths.
- Observable CS differences.

The detector pipeline includes:
- Base priority.
- Game-phase weighting.
- Priority score.
- Anti-repetition history.
- Cooldowns.
- Situational candidate selection.

The winning local alert is written to:

```text
alert_latest.json
```

These detectors are separate from the AI inference worker and never consume an inference slot. AutoCoach keeps running without an inference provider, and in Quiet Climb Mode: detectors, timeline events and a factual local death report work, and no AI request is made (coach status `local_only`).

Objective timers are the ranked Summoner's Rift timers. `Get-DragonSchedule` (common.ps1) and `objective_timers` (ui/server.py) must stay in step. Both interfaces use the server's result.

Before the winner is chosen, `Remove-ConflictingAlerts` drops alerts that contradict or repeat a stronger one in the same poll. Quiet Climb Mode then allows only a short list of detectors, at most one every 40 seconds.

They must remain lightweight and must not unnecessarily consume AI inference capacity.

AI requests are capped per game (MaxInferencesPerGame, 40). Kills, purchases and objectives may request an early tick, but Test-ForcedTickAllowed releases that budget gradually until 35:00 so coaching does not go silent mid game. Regular ticks and death reports are not held back by it. Potions and wards do not request a tick.

### 4.3 Champion knowledge

Runtime champion packs live in:

```text
knowledge/packs/
```

The pack selection and rendering engine is:

```text
ui/packs.py
```

The offline compiler is:

```text
tools/build_matchup_packs.py
```

The compiler uses:

```text
knowledge/matchups/curated_role_exploits.json
```

New role-specific matchup packs use:
- schema: leaguehelper.pack.v2
- authoringSchema: leaguehelper.champion-role.v1

The default live prompt budget is 3000 characters.

The renderer produces a content manifest describing what information actually reached the model. AutoCoach currently uses only the rendered text; it does not save the manifest.

### 4.4 Knowledge documents

The following knowledge documents contribute to live coaching:

```text
knowledge/decision/DECISION_ENGINE.md
knowledge/tactical/TACTICAL_PLAYBOOK.md
knowledge/macro/SHARED_GAME_SENSE.md
knowledge/jungle/ADVANCED_JUNGLE.md
knowledge/mid/ADVANCED_MID_LANE.md
```

Usage:

- DECISION_ENGINE.md: shared coaching decision policy.
- TACTICAL_PLAYBOOK.md: tactical and matchup playbook.
- SHARED_GAME_SENSE.md: midgame and late-game macro.
- ADVANCED_JUNGLE.md: additional jungle intelligence.
- ADVANCED_MID_LANE.md: additional mid-lane intelligence.

The jungle and mid-lane documents are included when the player's corresponding role is detected.

Do not assume every Markdown document under knowledge/ is automatically loaded.

Verify whether the live code actually reads it.

Get-KnowledgeText sends only part of these files. Sections named EARLY, MID or LATE are sent only in that phase (before 14:00, until 25:00, after). Lines that start with [champion names] are sent only when one of them is on the enemy team. The game plan request gets every phase. Keep these files short: general text above about half of the prompt pushes out champion knowledge and the live game. tests/test_round2_prompt_contracts.py guards the size.

### 4.5 Coaching prompt construction

AutoCoach assembles the coaching prompt from the following, in this order:

- A short request instruction (live tick or death report; death reports include the pre-death window).
- Decision rules, including what is unknown, the invade rule and the rule that a learned ultimate is not a ready one.
- Notes on enemy champions in this game (tactical playbook).
- Coaching modes that are switched on (and any user-supplied scout notes).
- Shared macro knowledge.
- Champion pack.
- Role-specific knowledge.
- Observed jungle tracking, including the last kill, tower or objective the enemy jungler took part in.
- The game plan and the key players (see 4.7).
- Current game snapshot. It names champions, never player names.
- Privacy-minimized decision-time snapshot and compact decision summary stored with each successful coach advice record.
- Current build intent (the matching PLAN line plus the non-PLAN notes).
- Previous coaching readout.

agent/lol-coach.md is not part of this prompt and no provider receives it. Both providers get the same prompt.

The champion pack is requested by champion and role. When the role is unknown, a pack for any role of that champion may be selected.

Missing information must remain explicitly unknown.

Never invent hidden information to complete a recommendation.

### 4.6 Inference providers

Primary provider:

Gemini Interactions API.

Implementation:
- tools/gemini_worker.py
- ui/gemini.py

API endpoint:

```text
https://generativelanguage.googleapis.com/v1beta/interactions
```

The model is fixed in code: gemini-3.8-flash (ui/gemini.py).

The API key is stored locally, protected with Windows DPAPI, in:

```text
gemini_api_key.dpapi
```

Second provider: the OpenCode 2 command line program (`opencode`; the OpenCode desktop app alone is not enough).

ui/ai.py chooses the provider and is the only place that calls one. AutoCoach (through tools/gemini_worker.py, a name kept for packaging), the game review and advice explanations all use it.

- ai_provider.json, written by Setup, picks auto, gemini or opencode. auto means Gemini when a key is saved, else OpenCode when it is installed. A saved Gemini key stays saved when OpenCode is picked.
- A failed request is not retried through the other provider.
- Model: the choice in Setup, then LEAGUEHELPER_MODEL, then coach_model.txt, then a built-in default. `provider/model#variant` is allowed.
- OpenCode gets the prompt through standard input, so its length is not limited by the Windows command line. It runs with `--standalone` in the user-data folder opencode/, where ui/ai.py writes a small agent that may use no tools. `--title` is always set; without it OpenCode makes a second AI call to name the session.
- OpenCode does its own sign-in. LeagueHelper never reads or stores its logins.

Tested with the real OpenCode 2.7.0 for Linux and a fake local model. Not yet tested: OpenCode on Windows, and the Claude Agent provider.

The provider boundary must remain independent of the coaching decision and output contracts.

### 4.7 Game plan, respawn call and game review

- Plan: a third AutoCoach worker makes one plan at the start (Start-PlanWorker), before the first tick. ConvertFrom-GamePlan drops lines that name a champion of the wrong team and rejects incomplete plans. Result: plan_latest.json.
- Key players: key_players in ui/server.py compares each player with the enemy in the same role. The overlay, the dashboard and the AI prompt use the same result.
- Respawn call: the respawn_call detector (Get-RespawnCall) speaks once when the player comes back: FIGHT, WAIT or CAREFUL.
- Game review: ui/swing.py groups recorded events into moments after the game and asks the AI to choose and explain. The server starts it on game_end.
- A failed AI death report shows the local factual report while the AI is retried.

## 5. Runtime Outputs

The main runtime files are:

```text
coach_latest.json
death_latest.json
alert_latest.json
plan_latest.json
```

These files contain structured runtime envelopes.

The text-compatible coaching and death outputs are also maintained:

```text
coach_latest.txt
death_latest.txt
```

The files are written to the writable user-data directory, not the installation directory.

The local HTTP server reads these outputs and prepares dashboard and overlay data.

## 6. Unified Action Delivery

The main action-selection endpoint is:

```text
GET /api/action
```

Implemented in ui/server.py.

It considers four sources:

- Death reports.
- Local tactical alerts.
- Coaching recommendations.
- Objective events.

It selects the highest-priority eligible action while considering:
- Priority.
- Age.
- Expiration.
- Session identity.
- Optional client-supplied dismissal filters (`exclude` action IDs and `afterMs` timestamp).

The response contains the selected action, its stable session-scoped identity, status, current timestamp, TTL configuration and priority configuration. The dashboard's Dismiss and Next controls send filters to this shared selector; they do not create an independent frontend arbitration system.

The action interface is the shared delivery boundary for the dashboard and overlay.

Avoid implementing independent alert-selection behavior inside each frontend.

Existing exception: ui/index.html and ui/overlay.html contain fallback logic that builds actions from /api/coach and /api/death. The dashboard uses it whenever it has no live server action; the overlay uses it when it has no successful /api/action response (before the first one, or after a failed request). Their display time limits differ from the server TTLs, and the dashboard has no separate alert label.

## 7. Persistent Timeline

Implementation:

```text
ui/timeline.py
```

Database:

```text
timeline.db
```

The database uses SQLite schema version 4.

It stores:
- Games.
- Events.
- Advice, including optional decisionContext and compact decision summary metadata.
- User-requested historical advice explanations.
- The player's marks on advice and one note per game on a missed play.
- Inference records.
- Coverage intervals.
- Quarantined records.

A successful coach readout stores a compact decision-time snapshot (champions, roles, levels, K/D/A, CS, items, player life state, recent objective/kill events, player resources and known objective state). It excludes summoner identities, full prompts and unrelated personal data. A concise model-authored decision summary records the selected action, alternatives, evidence, risks, unknowns and confidence; it is not private chain-of-thought.

Dashboard → Coaching History lists advice across games using compact metadata from timeline polling; the full decision record is loaded on demand through GET /api/advice/detail. The user can then ask a question about one saved recommendation, explicitly invoking Gemini using only that advice row's historical decision record. Explanations are stored in the advice_explanations table. Legacy advice without a decision snapshot is shown as not reliably explainable; no retrospective reason is fabricated.

AutoCoach does not open the database. It sends records to POST /api/events, so history is only recorded while the server is running.

The timeline supports game review, historical analysis and future coaching-quality evaluation.

Do not treat runtime JSON files as a replacement for the historical database.

After a game the player can mark each AI call, death report and instant alert on the Review page as right, wrong, obvious or late. These marks measure the coach. No detector, threshold or prompt reads them yet.

### Habits and the in-game goal

```text
ui/habits.py
```

Reads recorded games and answers one yes/no question per habit and game. Missing data gives "unknown", never "clean". Partly recorded games, games joined after 5:00, games outside Classic Summoner's Rift and games under 10 minutes are left out. A habit needs at least 3 judged games and a rate of 50%, and retires after 3 clean games in a row. AutoCoach supplies the data: one `progress_sample` heartbeat per game minute, and gold and the next objective on each death.

The same module finds one pattern across games for the top of the Review page: dying within 30 seconds of a kill you got, deaths that follow each other within 2:30, won fights after which nothing was taken, and the two minutes in which you die in the most games. A pattern needs 3 fully recorded games (5 for the two-minute window) and a minimum number of cases; one that also happened in the newest game goes first. The limits are starting values, not calibrated ones.

GET /api/habits feeds the Review page. GET /api/focus returns the one current goal, which the overlay shows and AutoCoach adds to the AI prompt when it comes from history.

### Panel numbers, overlay settings and notes

- ui/combat.py: inhibitor timers, lane pairs, CS per minute, enemy damage types, mana for a full combo and minions to the next level. Enemy damage is an estimate from Riot's damage class, item stats and who is ahead. Champion details are downloaded in the background once per patch.
- ui/overlaysettings.py: what the overlay shows (overlay_settings.json).
- ui/gamenotes.py: the notes card at the start of a game (game_notes.json). The player's own notes come first, then the playbook line and champion sheet lines for the champions in this game, a few team combinations, and the goal from history. Suggestions come only from measured habits and are added when the player ticks them.

These are display only. None of them feed the AI prompt or the detectors.

## 8. User Interfaces

### Dashboard

```text
ui/index.html
```

Primary dashboard for:
- Application status.
- Game information.
- Coaching.
- Death analysis.
- Setup and provider configuration.
- Build intent.
- Historical information.

A slim left sidebar holds Live, Review, Setup, Tactics and the sound controls. Without a game, Live shows one goal, up to two smaller reminders and champion preparation from the champion packs; it deliberately shows no last or recent games. Live shows the action and its reason largest, then the full advice beside the game plan. Every page uses the same five text sizes (--t-small to --t-hero in ui/index.html), spacing steps of 4, 8, 12, 16, 24 and 32 pixels, and the same left and right edge. It has no player board and no kill feed, because League shows those itself. Review shows one pattern across games, then the last game; everything else there is one closed line each. Coaching History is on Review. Advice and labels use plain words, one font and no capitals. Setup has one section at a time: a list with search on the left, rows with switches on the right. The status panel stays closed until it is opened; a red dot on its button marks a problem. Requests that only feed the screen pause while the page is not visible; live coaching, alerts and sound do not.

### Tactical interface

```text
ui/tactics.html
```

Provides the tactical and strategy-oriented interface.

### Overlay

```text
ui/overlay.html
```

Provides the transparent, always-on-top coaching display.

Normal game mode is click-through.

Edit mode temporarily enables interaction.

The desktop supervisor manages:
- Covering one display in physical pixels, whatever its resolution or DPI scale, and remembering which display (overlay_layout.json).
- True transparency: the form background and the Windows 11 Mica backdrop are removed (make_surface_transparent).
- Tray and keyboard access to show/hide and enter/exit edit mode.
- Removal of the taskbar-app extended style so the overlay remains a tray utility.
- Restoration of click-through after editing.

Inside the page, #overlay-root fills the viewport. The elements (main panel, resource group, opening notes, dragon, baron, inhibitors, coaching, alternative, death report, status, troubleshooting) each have their own rectangle in CSS pixels, kept inside the viewport. Edit mode shows eight resize handles per element. Advice font size is a separate setting. The coaching card splits a coach readout into its labelled lines and shows the DO NOW line first; alerts, objectives and death advice have their own label and colour. The overlay uses the same plain labels and font as the dashboard; headlines the AI writes in capitals are shown as sentences. Rectangles are stored in localStorage key leaguehelper.overlay.layout.v3. Positions from v2 are kept, but the main panel and timers take their new size; positions from the older cards.v1 key were offsets inside a small window and are not migrated.

All three pages use one neutral palette: charcoal surfaces, soft white text and grey details. Colour only marks meaning: green (--good) for a good opening or lead, amber (--warn) for alerts and timers about to run out, red (--bad) for death, danger and errors. Do not add decorative accent colours.

By default Dragon, Baron and the inhibitors touch and are drawn as one strip (joinStrip). There is no clock because League shows one. They remain separate elements, so moving one detaches it. The status element is hidden while the connection is healthy in a game and appears when something is wrong.

The main panel is one rectangle whose parts cannot be detached: kills, players alive and item gold; you against your opponent; CS per minute against a target; the other lanes; enemy damage types; the enemy jungler's last sighting; the goal. Each part can be switched off in Setup. The resource group (next buy and recall, mana, experience) is the one other group and also moves as a whole. The panel unfolds while the player is dead and during the first 90 seconds. At the start it shows the game plan; while dead it adds the key players and the swing play. The overlay cannot be scrolled in a game, so fitCard shrinks text that is too tall and then shortens the last reasons. The overlay is click-through in a game, so a shortcut folds it, not a mouse button.

Recovery shortcuts:
- Hold Ctrl+Alt: move and resize cards, lock them on release.
- Ctrl+Shift+F9: fold/unfold the main panel.
- Ctrl+Shift+F10: show/hide the overlay.
- Ctrl+Shift+F11: enter/exit overlay edit mode.

The overlay starts hidden and can be shown from the tray menu or the recovery shortcut. Outside an active match it is hidden unless Edit Mode is on; the supervisor polls /api/game every 3 seconds, remembers that the user wants it, and shows it again when a match is live. An unknown game state never hides it.

The overlay must not become the main focus of product development.

## 9. Desktop Process Lifecycle

The Windows supervisor manages the lifecycle of the desktop application.

Startup:
1. Resolve the application resource and writable user-data directories.
2. Claim the single-instance lock.
3. Show the tray icon with its complete static menu; register the hotkeys.
4. Seed missing user configuration; start or reuse the local server.
5. Check server health.
6. Start AutoCoach.
7. Initialize the hidden overlay window.
8. Open the dashboard window (unless --no-browser or --startup is given).

Shutdown:
1. Stop the tray icon.
2. Close the dashboard window, then save overlay geometry and close the overlay window. The GUI loop ends with the last window.
3. Stop AutoCoach and its child processes.
4. Close associated Windows Job Objects.
5. Stop the server only when owned by the supervisor.
6. End leftover WebView2 and worker descendants of this process, then release the single-instance lock.

The supervisor must not break standalone operation.

Tray and WebView2 thread ownership:
- The Windows tray loop runs on its dedicated pystray thread.
- pywebview/WinForms owns the GUI thread and its message pump.
- Tray actions, global hotkeys and JavaScript bridge requests dispatch native window operations through the WinForms form's thread-safe `BeginInvoke`; background threads must not call `show`, `hide`, `move`, `resize` or `destroy` directly.
- Requests made before the native form exists are queued and drained when pywebview starts.
- pywebview cancels FormClosing when a `closing` handler returns `False`: an ordinary user close hides the overlay and returns `False`; Quit and Windows shutdown return `True`.
- The JavaScript bridge object must have no public attributes. pywebview scans them recursively, and a public application reference led it into the native window and froze the app.
- The tray menu is a standard Windows menu that use_dark_menus switches to dark (Windows 10 1903 and newer; older builds keep the light menu). tray_icon_class rebuilds it on the tray thread just before it opens, so check marks are current.
- The logo is defined in tools/generate_icon.py. The app icon, tray icon and installer artwork are generated from it; ui/index.html repeats the same shapes as SVG.
- Tray menu actions that can wait (network, process control, Quit) run on background threads.
- pystray menu actions must accept no more than its documented `(icon, item)` arguments. Captured submenu state belongs in a closure, not extra default parameters.
- When a downloaded onedir archive carries Windows Mark-of-the-Web, .NET Framework may refuse the bundled `Python.Runtime.dll`. The frozen app removes Zone.Identifier only from its own Python.NET runtime DLL and pywebview interop DLLs before loading the GUI backend. It must not unblock arbitrary application files.

## 10. Storage Architecture

Two separate storage areas exist.

### Application resources

Packaged application:

```text
%LOCALAPPDATA%\Programs\LeagueHelper
```

Development environment:

Repository root.

Contains:
- Python source files.
- PowerShell scripts.
- Knowledge documents.
- UI files.
- Packaged workers.
- Application resources.
- Default configuration files.

Treat installed application resources as read-only.

Never write runtime state into the installed program directory.

### Writable user state

Default Windows location:

```text
%LOCALAPPDATA%\LeagueHelper
```

Override:

```text
LEAGUEHELPER_DATA_DIR
```

On other systems the Python code uses $XDG_DATA_HOME/leaguehelper or ~/.local/share/leaguehelper.

Contains user-specific configuration and runtime information, including:
- build_intent.txt
- coach_modes.json
- dashboard_token.txt
- gemini_api_key.dpapi
- coach_latest.json
- death_latest.json
- alert_latest.json
- plan_latest.json
- coach_latest.txt
- death_latest.txt
- game_epoch.json
- timeline.db
- overlay_layout.json
- dashboard_window.json (place and size of the dashboard window)
- ai_provider.json (which AI answers) and opencode/ (working folder for OpenCode calls)
- overlay_settings.json, game_notes.json and champion_details.json (damage class and ability costs per patch)
- spell_timer.json (optional spell timer settings) and spell_icons/ (Riot icons, one folder per patch)
- debug.json (optional debug-mode override)
- desktop_instance.json (PID of the running desktop instance)
- webview/ (WebView2 profile data)
- logs/
- champion.json and items.json (Data Dragon asset caches, replaced after a new patch), asset_check.json (time of the last version check, at most every 6 hours)
- update_state.json and .update/

The desktop supervisor passes LEAGUEHELPER_DATA_DIR to child processes.

Configuration defaults are seeded into user data without overwriting existing user configuration.

The application must preserve user data during upgrades.

coach_model.txt and coach_modes.txt are read from the application resources, not from user storage, so edits to an installed copy can be replaced by an update. coach_modes.json in user storage overrides coach_modes.txt. Temporary prompt and worker files are written to the system temp folder.

## 11. Core Architectural Rules

1. Coaching intelligence is the primary product.
2. The desktop supervisor remains optional.
3. Standalone Start-Ui.cmd and Start-AutoCoach.cmd must continue working.
4. Python server/UI remains standard-library based.
5. PowerShell collectors remain compatible with Windows PowerShell 5.1+.
6. Runtime data belongs in user storage.
7. AI inference must stay provider-independent. The dashboard and AutoCoach both work without a provider.
8. Local alerts must not consume AI inference.
9. Existing runtime contracts must remain backward compatible.
10. No hidden game information may be presented as observed fact.
11. No gameplay automation is permitted.
12. The unified /api/action interface remains the shared delivery boundary.

## 12. Sources of Truth

When investigating architecture, inspect these files first:

- AutoCoach.ps1
- ui/server.py
- ui/timeline.py
- ui/habits.py
- ui/swing.py
- ui/packs.py
- ui/ai.py
- ui/gemini.py
- ui/spelltimer.py
- tools/spell_timer.py
- tools/game_keys.py
- tools/xp_reader.py
- ui/combat.py
- ui/gamenotes.py
- ui/overlaysettings.py
- tools/desktop_app.py
- tools/dashboard_window.py
- tools/build_matchup_packs.py
- Get-LiveGame.ps1
- agent/lol-coach.md
- .github/workflows/ci.yml

This document is an architectural guide, not permission to assume undocumented behavior.

When documentation and actual implementation disagree, inspect the implementation and tests. Correct the documentation or propose an intentional architectural change.