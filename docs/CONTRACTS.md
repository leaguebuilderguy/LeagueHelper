# LeagueHelper Contracts

Last reviewed: 2026-12-31

This document records the runtime, data, API and storage contracts that must remain stable.

Changes to these contracts require explicit justification, implementation tests and documentation updates.

Do not silently rename fields, change schemas or remove backwards compatibility.

## 1. Runtime Envelopes

Main files:

- coach_latest.json
- death_latest.json
- alert_latest.json

All three use:

```json
{
  "schema": "leaguehelper.v1"
}
```

The shared envelope contains (illustrative example):

```json
{
  "schema": "leaguehelper.v1",
  "kind": "coach",
  "session": "session-id",
  "sessionId": "session-id",
  "sessionSource": "generated",
  "seq": 123,
  "observedGameTime": 420.0,
  "completedAt": "UTC ISO-8601 timestamp",
  "status": "ok",
  "error": "",
  "sourceAgeSec": 1.5,
  "text": "Recommendation text"
}
```

Field meanings:

- schema: Runtime contract version.
- kind: coach, death or alert.
- session: Session identifier.
- sessionId: Explicit session identifier used by consumers.
- sessionSource: Session identifier provenance ("server" or "generated").
- seq: Poll sequence number of the observation. It restarts at 0 for a new session; a report that finishes later keeps the number of the observation it describes.
- observedGameTime: Game clock associated with the observation (null when there is no game).
- completedAt: UTC completion timestamp.
- status: Processing status.
- error: Failure or diagnostic information.
- sourceAgeSec: Age of the underlying observed source (can be null).
- text: Human-readable output.

The example values above are illustrative, not live runtime values.

Status values written by AutoCoach:

| Kind | Values |
|---|---|
| coach | starting, ok, failed, disconnected, no_game, local_only |
| death | idle, pending, ok, failed, no_game |
| alert | idle, ok, no_game |

local_only means AutoCoach is running without AI requests (no provider, or Quiet Climb Mode). Its text is empty.

Do not remove the session, sequence, timestamp, status or source-age information.

### Coach envelope

File:

```text
coach_latest.json
```

kind:

```text
coach
```

Additional fields may include:
- role
- requestId (successful results)
- confidence (successful results): high, medium, low or unknown, as stated by the AI

The envelope does not currently record which champion pack was used.

The text output remains compatible with:

```text
coach_latest.txt
```

### Plan envelope

File: plan_latest.json, kind: plan. Status is ok or idle. It adds role and lines, a list of `{key, label, text}`. Keys: win, carry, threat, early, swing, avoid. win and swing are always present in an ok plan; other lines can be missing. observedGameTime is when the plan was requested. The file keeps its last plan after the game, so consumers must compare sessionId.

### Death envelope

File:

```text
death_latest.json
```

kind:

```text
death
```

Additional information may include:
- requestId
- eventId
- clock
- gameClock
- killer
- killedByChampion
- eventTime
- detectedAt
- observedAt
- died
- facts
- hypotheses
- now
- next
- doNow
- role
- raw
- pendingUntil (pending reports)
- source: "local" when the report was made without AI. It has no hypotheses. When the AI report failed, status is still ok and error holds the reason; a later AI report may replace it.

Which of these appear depends on the status. The parsed report fields (facts, hypotheses, now, next, doNow, died, raw) are written only for status ok.

The death report must remain correlated with the correct game session and death event.

### Alert envelope

File:

```text
alert_latest.json
```

kind:

```text
alert
```

Local detector metadata includes:

- detector
- category
- basePriority
- phase
- phaseMultiplier
- priorityScore

Values:
- detector: teamfight_burst, baron_spawn, dragon_spawn, unspent_gold, level_spike, enemy_item_completed, role_opponent_died, cs_behind_opponent, numbers_advantage, outnumbered, objective_uncontested_smite, objective_prep, baron_buff, respawn_call, item_spike.
- category: macro, objectives, reset_timing, trading, wave_management.
- phase: Early (before 14:00), Mid (14:00 to 25:00), Late (25:00 onward).

The server accepts an alert only with status ok, a session, text, a detector, a listed category, a basePriority above 0 and an observedGameTime. If session and sessionId are both present they must match.

The local detector's priorityScore is not the same thing as /api/action delivery priority.

Do not merge these two concepts.

### Runtime envelope rules

- Preserve leaguehelper.v1.
- Preserve all existing shared field names.
- Preserve session correlation.
- Preserve sequence information.
- Preserve source-age information.
- Keep timestamps machine-readable.
- Keep status and error meaningful.
- Additional fields must be backwards compatible.
- Consumers must tolerate optional fields.
- Never silently replace structured JSON with plain text.

## 2. Unified /api/action Contract

Endpoint:

```text
GET /api/action
GET /api/action?exclude=<action-id>&afterMs=<unix-epoch-ms>
GET /api/advice/detail?id=<advice-id>
```

Implemented in:

```text
ui/server.py
```

This is a read-only selection endpoint.

It considers:

- death
- alert
- objective
- coach

### Delivery priority

| Kind | Priority |
|---|---:|
| death | 3 |
| alert | 2 |
| objective | 2 |
| coach | 1 |

Higher priority wins.

### Time-to-live

| Kind | TTL |
|---|---:|
| death | 60 seconds |
| alert | 30 seconds |
| objective | 60 seconds |
| coach | 90 seconds |

An action that has expired must not be delivered as current advice.

### Selection rules

The server:
1. Takes the current session from the open game in the timeline database.
2. Collects candidates from each source. An error in one source skips that source.
3. Drops candidates whose session differs from the current session (when both are known).
4. Discards candidates whose expiry is not later than now. Expiry is observedAt plus TTL, or 5 seconds after the last game time that the advice names as still ahead ("Start Dragon at 16:59"), whichever comes first. This applies to coach actions (DO NOW line only) and alerts, and only when the game time of the advice is known.
5. Skips a death action when a respawn_call alert is newer, and an objective action when an eligible coach action is newer. Newer is decided by game time when both have it, else by observedAt. Skipped or expired actions cannot hide another one.
6. Applies optional dismissal filters before selecting: repeatable `exclude` values skip only matching action IDs; `afterMs` skips candidates observed at or before that Unix-epoch millisecond timestamp. These filters do not mutate source records or persist dismissals on the server.
7. Orders remaining candidates by priority (highest first).
8. Uses action age as a secondary ordering criterion (freshest first), then kind name.
9. Returns one selected action.

The selection is deterministic for the same candidate set and timestamp.

Source requirements:
- alert: needs a current session that matches, a file no older than 30 seconds, and (when live game time is known) a game-time age between -5 and 30 seconds.
- coach: needs worker status ok, a matching session, and file and game-time ages within 90 seconds.
- objective: the newest timeline event of kind "objective" for the open game, within 60 seconds. Its text is a sentence built from the event's kind, secondsLeft and t_game, using the spawn clock so that it does not change while shown; rows without those fields use the event label.
- death: the structured report, or its text file (a PENDING line becomes an "analyzing" message).

Without a current session (for example when no game_start reached the server), alert and objective actions are not produced.

### Response structure

The response follows this structure (illustrative example; all values are made up):

```json
{
  "ok": true,
  "action": {
    "id": "alert|session-id|1234567890000",
    "kind": "alert",
    "text": "Example tactical recommendation",
    "priority": 2,
    "sessionId": "session-id",
    "observedAt": 1234567890.0,
    "ageSec": 1.2,
    "expiresAt": 1234567920.0,
    "source": "alert",
    "detector": "dragon_spawn",
    "phase": "Mid",
    "detectorPriorityScore": 164.0
  },
  "status": "ok",
  "now": 1234567891.2,
  "sessionId": "session-id",
  "ttl": {
    "death": 60.0,
    "alert": 30.0,
    "objective": 60.0,
    "coach": 90.0
  },
  "priorities": {
    "death": 3,
    "alert": 2,
    "objective": 2,
    "coach": 1
  }
}
```

This is an illustrative populated response.

- detector, phase and detectorPriorityScore appear only on alert actions.
- confidence (high, medium or low) appears only on coach actions whose AI answer stated it. GET /api/coach has the same field, or null. Interfaces show "likely" for medium, "guess" for low and nothing otherwise.
- detectorPriorityScore is recalculated by the server from basePriority, category and observedGameTime.
- source is death, alert, coach, or timeline (for objective actions).
- observedAt, expiresAt and now are Unix epoch seconds.
- id is a stable per-session action identity derived from kind, session ID and observedAt milliseconds; it is used only to skip an item in the current client session.
- exclude may be repeated (up to 20 IDs); afterMs is an optional Unix-epoch millisecond lower bound, exclusive.
- text is limited to 2000 characters.

The action can also be null.

Possible top-level status values are:

- ok
- expired
- no_action

expired means a collected candidate failed the final TTL check. Stale items that a source rejects earlier result in no_action.

Action metadata fields must retain their current meanings.

Do not introduce a separate competing frontend action-arbitration system.

## 3. Champion Pack Contract

Directory:

```text
knowledge/packs/
```

Selection and validation:

```text
ui/packs.py
```

Offline compiler:

```text
tools/build_matchup_packs.py
```

Authoring source:

```text
knowledge/matchups/curated_role_exploits.json
```

### Schemas

New packs must use:

```json
{
  "schema": "leaguehelper.pack.v2"
}
```

Role-specific curated packs use:

```json
{
  "authoringSchema": "leaguehelper.champion-role.v1"
}
```

One existing pack (neeko_mid.json) uses "leaguehelper.champion-profile.v1". nunu.json and warwick.json have no authoringSchema.

The loader still supports legacy:

```text
leaguehelper.pack.v1
```

Do not create new v1 packs.

### Core fields

A pack contains:

- schema
- authoringSchema (when applicable)
- packId
- champion
- aliases
- roles
- patch
- retrieved
- review
- sources
- mechanics
- derived
- heuristics
- statistics
- itemNotes
- decisionRules
- counters
- abstentions
- Patch_Validation (when authoringSchema is present)

The loader only needs a supported schema and a champion name to load a pack. Validation also expects patch, retrieved, a roles list and, for v2, every runtime category list. Problems are recorded as violations and the pack still loads.

For any pack with an authoringSchema, the canonical categories are required:

- Mechanics
- Decision_Rules
- Heuristics
- Statistics
- Derived_Maths
- Abstentions
- Patch_Validation

Each Patch_Validation entry needs a status and a scope.

The compiler and the loader map canonical authoring categories to the runtime names.

### Runtime category requirements

verified is optional and defaults to false. preconditions must be a list, and sample must be non-empty.

mechanics:
- name
- value
- source
- verified

itemNotes:
- name
- note
- source
- verified

counters:
- name
- note
- source
- verified

decisionRules:
- rule
- preconditions
- source
- verified

derived:
- name
- value
- source

heuristics:
- name
- note
- source

statistics:
- name
- note
- source
- sample

abstentions:
- when
- missing
- reason

### Verified boolean rules

verified must be a real JSON boolean.

It is only meaningful in:

- mechanics
- itemNotes
- counters
- decisionRules

The loader requires a true value to have:
- A non-empty source.
- Pack-level patch information.
- Pack-level retrieved date.
- Non-empty preconditions for verified decision rules.
- For mechanics, wording that does not mark it as derived arithmetic.

The authoring rule (not checked by code) also requires a quoted, patch-scoped factual claim.

The loader cannot check that a source is real or supports the claim. It only checks that patch is non-empty, so a placeholder such as NOT_PATCH_VERIFIED passes that check. No claim in a pack with that placeholder is currently marked verified.

The following categories must ALWAYS remain unverified:

- derived
- heuristics
- statistics
- abstentions

The loader downgrades invalid verified claims.

New curated matchup entries generated by the compiler are initially unverified.

Never mark research verified merely because an AI generated it or multiple AIs agree with it.

### Curated matchup compiler

Source:

```text
knowledge/matchups/curated_role_exploits.json
```

Source schema:

```text
leaguehelper.curated-role-exploits.v1
```

The compiler:
- Validates the curated input.
- Requires exactly three matchup entries per curated pack.
- Requires at least two distinct HTTPS research sources.
- Requires each matchup line to use "**ACTION** target - payoff" syntax with an em-dash (U+2014), at most 12 words.
- Requires HTTPS sources on runtime section entries and rejects verified: true.
- Generates champion-role pack data.
- Initially marks new matchup research unverified.
- Writes into knowledge/packs/.

Optional record fields that the compiler ignores: `evidence` (`level`: strong, medium or weak; `gap`: one sentence) and `ownerReviewed` (date). `tools/champion_queue.py` reads them together with `knowledge/matchups/champion_pool.json` (schema `leaguehelper.champion-pool.v1`: champion, role, priority 1-3) to rank which sheet needs work next. Both are development tools; the app does not read them.

The compiler is offline. It does not research or fetch external websites.

Research and source verification must happen separately.

### Prompt budget

Default:

3000 characters (raised from 1800 on 2027-01-01, when the general text was cut by about 25,000 characters; see ADR-030).

Unverified lines end in [U]. The pack header explains the tag once.

AutoCoach calls ui/packs.py to obtain the selected champion and role pack.

The pack renderer:
- Selects the relevant pack.
- Validates the pack.
- Allocates a budget across sections.
- Preserves representation of the main sections.
- Produces a content manifest.

AutoCoach uses only the rendered text and does not store the manifest.

Do not silently raise the prompt budget or remove the manifest.

If no valid matching pack exists, omit the champion pack rather than inventing information.

## 4. build_intent.txt Contract

Location:

The user-data directory (seeded once from the application resources).

Format:

```text
PLAN[Champion]: Item -> Item -> Item
PLAN[default]: Item -> Item
```

Rules:
- PLAN must begin the line.
- Use the exact champion name where possible.
- Use Item -> Item syntax.
- One champion per plan line.
- Use PLAN[default] as the fallback.
- Do not use legacy bare PLAN: syntax for new entries.

Important:

The Python UI has some legacy syntax tolerance that the PowerShell consumer does not share.

Use bracketed PLAN[Champion] and PLAN[default] syntax for compatibility.

The dashboard editor also rejects duplicate champions, more than 12 items on a line, lines over 400 characters, more than 500 lines or 64 KB, and a file with no PLAN line.

AutoCoach adds the non-PLAN lines to the prompt as coaching notes. The default notes ask that every suggested purchase include:
- A short reason.
- A next target for surplus gold.
- One trap purchase to avoid.

The editor creates build_intent.txt.bak before saving over an existing file.

The backup is runtime-only.

## 5. coach_modes.json Contract

Example (matches the shipped default):

```json
{
  "triage": false,
  "experimental": false,
  "pressure": false,
  "quiet": false,
  "learning": "auto",
  "scoutNotes": ""
}
```

Fields:

- triage: boolean
- experimental: boolean
- pressure: boolean
- quiet: boolean. Quiet Climb Mode: no AI requests, and only the most valuable local alerts
- learning: "auto" (goal only from a measured habit), "on" (also a starter goal) or "off"
- scoutNotes: string (up to 4000 characters through the API)

The file lives in the user-data directory. It overrides the legacy coach_modes.txt flags in the application resources.

Do not change these field names.

Modes must never relax evidence or abstention requirements.

Scout notes are third-party input and remain unverified unless independently sourced and reviewed.

## 6. coach_model.txt Contract

The first non-comment line contains the OpenCode model identifier.

Format:

```text
provider/model
```

Current configured value:

```text
opencode-go/deepseek-v4.1-flash
```

The environment variable LEAGUEHELPER_MODEL can override the file. A missing or invalid value falls back to the current configured value, which is also built into AutoCoach.

A model saved in Setup (ai_provider.json) wins over both. This setting affects only the OpenCode path. The Gemini model is fixed in ui/gemini.py.

Do not hardcode a model into unrelated components.

Maintain provider-independent coaching interfaces.

## 7. HTTP API Contract

Implementation:

```text
ui/server.py
```

Default address:

```text
127.0.0.1:7777
```

The server uses Python's standard-library HTTP implementation.

Important GET endpoints include:

- /api/habits
- /api/focus
- /api/game-plan
- /api/game-review
- /api/health
- /api/debug
- /api/version
- /api/game
- /api/coach
- /api/death
- /api/action
- /api/coverage
- /api/cost
- /api/plan
- /api/packs
- /api/pack
- /api/coach-modes
- /api/spell-timer
- /api/overlay-settings
- /api/notes
- /api/gemini/status
- /api/ai-provider
- /api/update
- /api/update/log
- /api/token
- /api/plan/raw
- /api/purchase
- /api/trends
- /api/timeline
- /api/timeline/current
- /api/review
- /api/review/latest
- /api/advice/marks
- /api/highlight

HTML pages are served at /, /tactics and /overlay.

The GET /api/action endpoint must remain available.

Supported POST endpoints:

- /api/plan/edit
- /api/events
- /api/coach-modes
- /api/update/check
- /api/update/download
- /api/update/apply
- /api/gemini/key
- /api/gemini/test
- /api/ai-provider
- /api/ai-provider/test
- /api/advice/explain
- /api/advice/mark
- /api/advice/missed
- /api/game-review
- /api/spell-timer
- /api/overlay-settings
- /api/notes
- /api/experience

Do not silently rename endpoints or change request and response structures.

### Coach availability (additive)

GET /api/coach also returns availability and notice. They describe the coach worker, not the game and not the advice age:

- availability: fresh, starting, expired, stalled, failed, disconnected, not_reporting, not_running, session_mismatch or idle.
- notice: a short user-facing sentence, empty for fresh and idle.

- localOnlyReason: no_provider or quiet while the worker status is local_only, otherwise null.

GET /api/cost returns status no_provider when neither a Gemini key nor OpenCode is available, and provider_untracked with Gemini. The OpenCode cost database is read only when OpenCode is the active provider; otherwise GET /api/health reports db as ok with status not_used.

Consumers must take "in game" only from /api/game. GET /api/game reports api_error, not no_game, when the Live Client refuses a connection within 10 seconds of a good snapshot; the overlay keeps its board for up to 60 seconds of api_error.

GET /api/debug returns `{"ok": true, "debug": true, "source": "default"}` (source: env, config or default).

### Game session identity

The server keeps one session while the champion is the same and either the computed start time moved by at most 120 seconds, or the game was observed within the last 120 seconds and its clock did not go back more than 5 seconds. The second rule covers a clock that stands still during loading.

### Dragon kill team (additive)

Each GET /api/game dragonKills entry also has team: ORDER, CHAOS, or null when the killer is not a known player. Consumers use it to tell when a team has soul and the next dragon is Elder (6:00 instead of 5:00).

### Game summary and objective timers (additive)

GET /api/game also returns:
- objectives: dragonNext and baronNext (game seconds) and elderNext (boolean).
- summary: kills, itemGoldDiff, down (players dead per team), enemyBackAt, meDead, and opponent (champ, csDiff, levelDiff, itemGoldDiff) or null when there is no single direct opponent. Unknown values are null.
- summary.jungler: the enemy jungler's last sighting, or null: champ, dead, backAt (game seconds, or null), t and what (for example "Dragon" or "kill on Ahri"; both null when nothing was seen). It lists events the game reported them in. It is not a position.
- dead and respawn on each player.
- summary.keyPlayers: carry (ally ahead), threat (enemy ahead) and punish (enemy behind), each null or `{champ, me, k, d, lead}`. lead is item gold against the enemy in the same role, or null. Supports are left out.

### Game plan and game review (additive)

GET /api/game-plan returns sessionId and plan: null or `{lines, gameTime}` for the current session only.

GET /api/game-review?gameId=<id> (default: last finished game) never calls the AI. It returns gameId, champ, result (win, lose or empty), canAsk, review and status: ready, basic (measured, no explanation), working, not_enough_data or no_game. review has swing, missed (or null) and next. Each moment has id, t, clock and what, and why after an AI review.

POST /api/game-review with `{"gameId": 1}` asks the AI once and returns the same structure; a saved review is returned without a new request. Errors: 404 game_not_found, 409 no_key, not_enough_data or review_failed.

GET /api/habits returns games, skipped, minGames, learning, focus (a habit key or null), watch (up to two other recurring habit keys), goal (the goal to show, as in /api/focus but without live state, or null; available without a game) and habits (key, title, goal, games, hits, cleanStreak, recurring, enough, evidence, recent).

It also returns pattern (additive) and patternMissing. pattern is null or has key (after_kill, death_chain, no_payoff, danger_window), title, evidence, next, hits, cases, lastGame (hits in the newest game, or null) and games: up to six `{champ, seconds, marks: [{t, clock, hit}]}`, newest first. patternMissing is games (too few recorded), none (nothing stands out), error, or empty when there is a pattern.

GET /api/focus returns learning, quiet and focus. focus is null or has key, title, goal, evidence, source (history or starter), state (good, watch or missed) and progress.

### AI provider (additive)

GET /api/ai-provider returns provider (auto, gemini or opencode), model (for OpenCode), active (gemini, opencode or null), opencodeFound and geminiKey (booleans). POST /api/ai-provider with `{"provider", "model"}` saves the choice and returns the same structure; an invalid value is a 400 and changes nothing. POST /api/ai-provider/test sends one short question through OpenCode and returns model, answer and latencyMs, or 503 with a message.

GET /api/cost reports provider_untracked with provider opencode when OpenCode was picked in Setup.

### Enemy summoner spell timers (additive)

GET /api/spell-timer returns settings, preview (boolean), running (the timer window reported within 15 seconds) and status: null or `{chat, message, lastPing}`. chat is ok, problem or empty.

POST /api/spell-timer takes any of the settings, plus preview (true shows example timers for two minutes) and status (sent by the timer window). It returns the same structure. An unknown or invalid value is a 400 and changes nothing.

Each player in GET /api/game also has spellIds (Data Dragon ids in slot order, null when unknown), treeIds (primary and secondary rune tree ids) spellHaste (summoner spell haste from items) and ultimateHaste (haste on ultimates from items).

### Overlay panel, settings and notes (additive)

GET /api/game also returns:
- objectives.inhibitors: inhibitors that are down, `{side, lane, back}`. side is mine, enemy or null, lane is top, mid, bot or empty, back is a game time. An InhibRespawned event ends one early.
- summary.lanes: `{pos, label, me, you, enemy, itemGoldDiff}` for each role with exactly one player per team. you and enemy have champ, level, k, d and a.
- summary.farm: cs and perMin (null before 2:00), or null for supports.
- summary.enemyDamage: physical, magic and true in percent, and carry (`{champ, kind}` or null), or null when nothing is known. An estimate.
- summary.mana: value, max, combo (cost of every learned ability once, or null) and low, or null for champions without mana.
- summary.xp: level, percent, melee and caster (minions alone to the next level), or null without a reading younger than 12 seconds.

GET /api/overlay-settings returns settings. POST takes any of them; an unknown or invalid value is a 400 and changes nothing.

GET /api/notes returns notes, hidden (a count), suggestions, champions, sessionId and opening: the groups for the current game (key, title, notes with text, own and who), empty outside a game. POST /api/notes takes exactly one of add `{scope, key, text}`, remove (id), hide (text) or show (true, brings hidden suggestions back) and returns the same structure. scope is general, role, champion, enemy or ally; text has at most 160 characters.

POST /api/experience with `{"share": 0.42}` is sent by the desktop app. It is kept in memory only.

### Marks on advice (additive)

GET /api/advice/marks?gameId=<id> (default: last finished game) returns gameId, champ, startedAt, missed, previousId, nextId and calls: `{id, t, kind, detector, text, mark}` in game order. kind is coach, death or alert. text is the DO NOW line when there is one. mark is right, wrong, obvious, late or null. Rows of one session count as one game, and a game that is still running is left out.

POST /api/advice/mark with `{"adviceId": 1, "mark": "late"}` saves one mark; null removes it. POST /api/advice/missed with `{"gameId": 1, "text": "..."}` saves one note per game (at most 500 characters); an empty text removes it. Errors: 400 bad_request, 404 advice_not_found or game_not_found.

obvious and late both mean that the advice was correct. Marks are for measuring only: nothing in the coach reads them.

### HTTP security

The server is loopback-only (it binds 127.0.0.1).

Host allowlist (checked on POST requests only):

- 127.0.0.1
- localhost
- ::1

POST requests must:
- Use a permitted loopback Host.
- Use application/json content type.

When an Origin header is supplied:
- The Origin must be an allowed loopback origin.
- Its port must match the configured LeagueHelper port when specified.
- X-LeagueHelper-Token must contain the valid local token.

The token is stored in:

```text
dashboard_token.txt
```

GET /api/token exposes the token to the local application and reports:

```json
{
  "requiredWithOrigin": true
}
```

GET requests, including /api/token, have no Host, Origin or token check.

Other behavior: update download and apply return 409 (in_game) during a live game, and the packaged desktop app reports managed_install for the server update endpoints. POST /api/gemini/key tests the key before saving it.

Important implementation distinction:

Origin-less local producer POST requests are currently permitted without X-LeagueHelper-Token. AutoCoach uses this path for local event ingestion.

Do not document a mandatory token requirement for every POST unless the implementation is deliberately changed and its local producers are updated and tested.

Never disable loopback validation or expose the server to external network interfaces.

## 8. SQLite Timeline Contract

Implementation:

```text
ui/timeline.py
```

Database:

```text
timeline.db
```

Current schema version (PRAGMA user_version):

```text
4
```

Current tables:

### games

- id
- session_id
- started_at
- ended_at
- champ
- mode
- map

### events

- id
- game_id
- t_game
- at_ts
- kind
- label
- json

### advice

- id
- game_id
- t_game
- at_ts
- kind
- text
- session_id
- meta_json

### advice_explanations

- id
- advice_id
- question
- answer
- model
- created_at

### advice_marks

- advice_id (primary key)
- mark
- marked_at

### missed_plays

- game_id (primary key)
- text
- saved_at

### inference

- id
- game_id
- request_id
- started_at
- finished_at
- status
- tokens_in
- tokens_out
- cost
- reason

### intervals

- id
- game_id
- session_id
- kind
- started_at
- ended_at
- source
- json

### quarantine

- id
- at_ts
- session_id
- kind
- label
- text
- json

The database also uses indexes for session, game, event, advice, inference, interval and quarantine queries.

The migration logic must preserve existing timeline data.

Current migration behavior: missing tables and indexes are created, the inference.reason column is added to older databases, the advice_explanations table is added for historical Gemini explanations, the advice_marks and missed_plays tables are added for the player's marks, and user_version is set to 4. Existing games, events, advice, inference and coverage rows are preserved. There is no protection against opening a database from a newer version.

Stored values:
- event kind: game_start, game_end, death, item, objective, heartbeat, error, status, coverage_start, coverage_stop. Any other kind is stored as status. This currently includes the kill, objective_taken, structure_taken, level_up and gold_spike events that AutoCoach sends.
- advice kind: coach, death, alert, note. alert is an instant alert; its meta has detector, category, phase, priorityScore and seq. A death row with meta source local was made without AI. Alerts are left out of history and advice in GET /api/timeline. A saved alert was published, which does not prove that it was on screen: a death report can outrank it.
- inference status: started, ok, failed, timeout, skipped, cancelled, superseded.

Heartbeat events labelled progress_sample carry cs, deaths, level, gold and role once per game minute. The server adds itemGoldDiff and teamKills when it stores them. They are left out of GET /api/timeline. Death events may also carry gold, objective and objectiveIn (seconds to the next spawn).

Kill, objective_taken and structure_taken events carry side (mine, enemy or empty for unknown), and champion names in actor and target. game_end carries result (win, lose or empty). game_start carries appVersion. Advice kind note with meta type game_plan or swing_review holds the plan and the review.

Records whose session matches no game go to quarantine (coverage records are kept in intervals). Long text and JSON values are truncated.

Never delete or recreate the database as a shortcut for schema changes.

Any schema change requires:
1. A migration plan.
2. Backward compatibility assessment.
3. Tests with existing database structures.
4. Tests with fresh databases.
5. A schema version decision.

### Historical advice explanation endpoint

Request:

```text
POST /api/advice/explain
```

JSON body:

```json
{
  "adviceId": 123,
  "question": "Why Herald instead of second Mountain Drake?"
}
```

- adviceId identifies an existing advice row in timeline.db.
- question is required and limited to 500 characters.
- The endpoint is user-initiated only; no explanation request runs automatically.
- The server uses only the saved decision-time snapshot and compact decision summary attached to that advice row. It must not read current game state or external data.
- If the record has no decisionContext (legacy advice), return HTTP 409 with error historical_context_unavailable; do not ask Gemini to invent a reason.
- If an alternative was not captured in the original decision summary, Gemini must label its comparison retrospective rather than claim it was the original rejection reason.
- GET /api/advice/detail?id=<advice-id> returns the full historical recommendation, its decision metadata and saved explanations. It is read-only and local-only.
- GET /api/timeline also returns a compact history array across games; decision snapshots are loaded on demand through the detail endpoint to keep polling responses small.
- Successful explanations are saved in advice_explanations and returned with explanationId, answer and model.
- The raw prompt and API key are not stored.

The decisionContext and decision fields are optional members of advice.meta_json. They contain a privacy-minimized snapshot and a concise evidence summary, not the full prompt or private chain-of-thought. Older advice rows remain valid with empty metadata.

## 9. Configuration and Storage Contract

Application resources and user data are separate.

Resources:
- Packaged install directory or repository root.

User state:
- %LOCALAPPDATA%\LeagueHelper (default on Windows)

Override:
- LEAGUEHELPER_DATA_DIR

Secrets, runtime output, local caches and persistent configuration belong in user storage.

Do not commit:
- dashboard_token.txt
- gemini_api_key.dpapi
- timeline.db
- Runtime coaching output.
- Private local configuration.
- User-specific overlay data.

.gitignore does not currently list gemini_api_key.dpapi, timeline.db (outside ui/data/) or overlay_layout.json, so check before committing if user data is ever pointed inside the repository.

Existing user configuration must survive application updates.

### dashboard_window.json

Optional file in user storage: `{"x", "y", "width", "height", "maximized"}` in physical pixels. A missing, invalid or off-screen value falls back to a centred default. Written by the desktop app only.

### spell_timer.json

Optional file in user storage, written by the server only. Fields: enabled (false), chat (true), ask (true), ultimates (false, test only), display (left or back), size (small, medium or large), locked (false), x and y (screen pixels or null), chatArea ([left, top, right, bottom] in screen pixels or null). Missing or invalid fields use the default.

### overlay_settings.json

Optional file in user storage, written by the server. Switches (all true by default): panel, opponent, farm, lanes, damage, jungler, goal, resources, gold, mana, xp, dragon, baron, inhibitors, notes. Also farmTarget (6 to 10, default 8), notesSeconds (15, 25, 40 or 60) and size (small, medium or large). Missing or invalid fields use the default.

### game_notes.json

Optional file in user storage, written by the server: notes (`{id, scope, key, text}`) and hidden suggestions. Unreadable entries are skipped. It is the player's own text, so updates must never replace it.

### ai_provider.json

Optional file in user storage, written by the server: `{"provider": "opencode", "model": "claude-agent/haiku"}`. A missing or invalid file means auto. AutoCoach.ps1 reads provider with the same rule as ui/ai.py. It holds no login data.

### Desktop command line

`--startup` starts in the tray without opening the dashboard (the Windows startup entry uses it). `--no-browser` never opens the dashboard by itself.

### debug.json

Optional file in user storage: `{"debug": false}`. Precedence: LEAGUEHELPER_DEBUG, debug.json, then DEFAULT_DEBUG in ui/debugmode.py (currently true). AutoCoach.ps1 applies the same order.

## 10. Contract Change Policy

Before changing a contract:

1. Search for every producer.
2. Search for every consumer.
3. Inspect the tests.
4. Identify compatibility requirements.
5. Document the intended change.
6. Add migration or compatibility handling when necessary.
7. Test both old and new behavior where required.
8. Update this document in the same PR.

Do not change a public-facing interface merely to simplify one implementation.

Stable interfaces are more important than cosmetic code cleanup.