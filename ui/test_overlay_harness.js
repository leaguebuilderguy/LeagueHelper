'use strict';

const fs = require('fs');
const path = require('path');
const vm = require('vm');

let failures = 0;

function assert(cond, msg) {
  if (cond) {
    console.log('ok - ' + msg);
  } else {
    failures++;
    console.error('FAIL - ' + msg);
  }
}

const html = fs.readFileSync(path.join(__dirname, 'overlay.html'), 'utf8');
const match = html.match(/<script[^>]*>([\s\S]*?)<\/script>/i);
if (!match) {
  console.error('FAIL - overlay.html has no inline script');
  process.exit(1);
}

function makeEl(id) {
  const classes = new Set();
  const style = {
    setProperty(name, value) { this[name] = String(value); },
    removeProperty(name) { delete this[name]; },
  };
  return {
    id,
    innerHTML: '',
    textContent: '',
    title: '',
    className: '',
    disabled: false,
    dataset: {},
    style,
    children: [],
    classList: {
      add() { for (const c of arguments) classes.add(c); },
      remove() { for (const c of arguments) classes.delete(c); },
      toggle(c, force) {
        const on = force === undefined ? !classes.has(c) : !!force;
        if (on) classes.add(c); else classes.delete(c);
        return on;
      },
      contains(c) { return classes.has(c); },
    },
    setAttribute(k, v) { this[k] = String(v); },
    getAttribute(k) { return this[k] == null ? null : String(this[k]); },
    listeners: {},
    addEventListener(type, fn) { this.listeners[type] = fn; },
    setPointerCapture() {},
    appendChild(c) { this.children.push(c); return c; },
  };
}

const IDS = ['dragonLab', 'donowKind', 'donowCall', 'donowSure', 'conn', 'sources', 'donow', 'donowText', 'death', 'deathText',
  'deathDetail', 'nextrec', 'nextText', 'objInhib', 'inhibLab', 'inhibVal', 'inhibState', 'resCard', 'notesCard', 'notesBody', 'notesLife', 'connCard', 'diagCard', 'coachNotice', 'overlay-root',
  'infoCard', 'infoSlim', 'infoBody', 'infoGoal',
  'objDragon', 'dragonVal', 'dragonState', 'objBaron', 'baronVal', 'baronState'];

function loadOverlay(search, initialStorage, screen) {
  const els = {};
  const storage = Object.assign({}, initialStorage || {});
  for (const id of IDS) els[id] = makeEl(id);
  els.donow.style.display = 'none';
  els.death.style.display = 'none';
  els.nextrec.style.display = 'none';
  const body = makeEl('body');
  let clockMs = 1000;
  const pending = new Promise(() => {});
  const sandbox = {
    console,
    performance: { now: () => clockMs },
    setTimeout: () => 0,
    clearTimeout: () => {},
    setInterval: () => 0,
    clearInterval: () => {},
    localStorage: {
      getItem: key => Object.prototype.hasOwnProperty.call(storage, key) ? storage[key] : null,
      setItem: (key, value) => { storage[key] = String(value); },
      removeItem: key => { delete storage[key]; },
    },
    URLSearchParams,
    location: { search: search || '' },
    AbortController: undefined,
    document: {
      body,
      documentElement: makeEl('html'),
      getElementById: id => els[id] || null,
      querySelector: () => null,
      createElement: tag => makeEl(tag),
      addEventListener() {},
    },
    fetch: () => pending,
  };
  sandbox.window = sandbox;
  [sandbox.innerWidth, sandbox.innerHeight] = screen || [2560, 1440];
  vm.createContext(sandbox);
  vm.runInContext(match[1], sandbox, { filename: 'overlay.html' });
  return {
    T: sandbox.window.__riftOverlay,
    els,
    body,
    storage,
    window: sandbox.window,
    advance(ms) { clockMs += ms; },
  };
}

const main = loadOverlay('?bg=transparent&scale=2&poll=3000');
const T = main.T;
const els = main.els;
assert(T && typeof T === 'object', 'overlay test hook exposed');

if (T) {
  assert(T.config.bg === 'transparent', 'query param bg=transparent applied');
  assert(T.config.scale === 2, 'query param scale=2 applied');
  assert(T.config.poll === 3000, 'query param poll=3000 applied');
  assert(T.config.preset === 'default', 'default preset applied');
  assert(T.config.actionFontSize === 19, 'default advice font size is readable');
  assert(main.body.style['--action-font-size'] === '19px', 'advice font size is applied independently');
  assert(T.config.clockScale === 2 && T.config.actionScale === 2 && T.config.timerScale === 2, 'global scale feeds independent scales');
  assert(T.esc('<img src=x onerror=alert(1)>') === '&lt;img src=x onerror=alert(1)&gt;', 'esc encodes tags');
  assert(T.esc('"x" & \'y\'') === '&quot;x&quot; &amp; &#39;y&#39;', 'esc encodes quotes and ampersand');
  assert(T.tidy('\u00d4\u00c7\u00f6') === '\u2014', 'tidy repairs mojibake');
  assert(T.fmt('nope') === '--:--', 'fmt rejects non-numeric text');
  assert(T.fmt(-5) === '--:--', 'fmt rejects negative values');
  assert(T.fmt(65) === '1:05', 'fmt formats 65s as 1:05');
  assert(T.fmt('125.9') === '2:05', 'fmt floors numeric strings');

  T.applyGame({ status: 'live', inGame: true, time: 125, dragonKills: [{ t: 60, type: 'Fire' }], baronKills: [{ t: 400 }] });
  assert(T.src.game === 'ok' && T.inGame === true, 'applyGame marks live source ok');
  assert(!/id="clock"|data-label="Clock"/.test(html) && T.clockNow() >= 125, 'the clock card is gone, game time is still kept');
  assert(/^\d{1,2}:\d{2}$/.test(els.dragonVal.textContent), 'dragon timer rendered');
  assert(/^\d{1,2}:\d{2}$/.test(els.baronVal.textContent), 'baron timer rendered');
  assert(els.conn.textContent === 'Live', 'connection shows live');

  T.applyCoach({ text: 'THREAT: care\nDO NOW: <b>collapse mid</b>', age: 1, status: 'ok' });
  assert(els.donow.style.display === 'flex', 'DO NOW shown');
  assert(els.donowText.innerHTML.indexOf('&lt;b&gt;collapse mid&lt;/b&gt;') >= 0, 'DO NOW escaped');
  assert(els.donowText.innerHTML.indexOf('<b>') < 0, 'DO NOW contains no raw tags');

  T.applyCoach({ text: 'THREAT: only a threat', age: 1, status: 'ok' });
  assert(els.donow.style.display === 'none', 'DO NOW hidden when absent');

  T.applyDeath({ text: 'PENDING|12:34|<img src=x onerror=alert(1)>', age: 2, status: 'ok' });
  assert(els.death.style.display === 'flex', 'pending death shown');
  assert(els.deathText.innerHTML.indexOf('12:34') >= 0, 'pending death clock shown');
  assert(els.deathText.innerHTML.indexOf('<img') < 0, 'pending killer neutralized');
  assert(els.deathText.innerHTML.toLowerCase().indexOf('onerror') < 0, 'pending killer name not rendered');

  T.applyDeath({ text: '===DEATH===\nDIED: 07:20 to Faker\nWHY: overextended', age: 3, status: 'ok' });
  assert(els.deathText.innerHTML.indexOf('07:20') >= 0, 'report death clock shown');
  assert(els.deathText.innerHTML.indexOf('Faker') < 0, 'report killer name not rendered');

  T.applyDeath({ text: 'DEATH REPORT', age: 2, status: 'ok', structured: { doNow: 'reset and ward', died: '09:01 to Zed', killedByChampion: true } });
  assert(els.deathText.innerHTML.indexOf('09:01') >= 0, 'structured death clock shown');
  assert(els.deathText.innerHTML.indexOf('Zed') < 0, 'structured killer name not rendered');
  assert(els.donow.style.display === 'flex' && els.donowText.innerHTML.indexOf('reset and ward') >= 0, 'death DO NOW fallback shown');

  T.applyDeath({ text: 'PENDING|40:00|x', age: 999, status: 'ok' });
  assert(els.death.style.display === 'none', 'expired death hidden');

  T.applyGame({ status: 'no_game', inGame: false });
  assert(els.conn.textContent === 'No game', 'connection shows no game');
  assert(T.clockNow() === null, 'no game time without a game');

  T.applyGame({ status: 'live', inGame: true, time: 'not-a-number', dragonKills: 'bad', baronKills: [{ t: 'nope' }] });
  assert(T.clockNow() === null, 'invalid game time rejected');
  assert(els.dragonVal.textContent === '--:--', 'invalid dragon kills rejected');
  assert(els.baronVal.textContent === '--:--', 'invalid baron kills rejected');

  T.applyGame({ status: 'live', inGame: true, time: 42, dragonKills: [], baronKills: [] });
  assert(els.sources.textContent.indexOf('game ok') >= 0, 'source health line includes game');
  assert(els.sources.textContent.indexOf('timeline') >= 0, 'source health line includes timeline');
  assert(els.sources.textContent.indexOf('action') >= 0, 'source health line includes action endpoint');

  assert(T.parsePreset('corner') === 'corner', 'parsePreset corner');
  assert(T.parsePreset('STRIP') === 'strip', 'parsePreset is case-insensitive');
  assert(T.parsePreset('second-monitor') === 'second-monitor', 'parsePreset second-monitor');
  assert(T.parsePreset('secondmonitor') === 'second-monitor', 'parsePreset alias secondmonitor');
  assert(T.parsePreset('bogus') === 'default', 'parsePreset rejects unknown names');
  assert(T.parsePreset(null) === 'default', 'parsePreset handles missing value');

  assert(T.privacyText('Faker#EUW is here', false).indexOf('Faker#EUW') >= 0, 'normal privacy keeps Name#TAG');
  assert(T.privacyText('word '.repeat(200), false).length > 400, 'normal advice is not silently truncated');
}

const strip = loadOverlay('?preset=strip&clockScale=1.5&privacy=strict&bg=chroma&scale=1&poll=5000');
assert(strip.T.config.preset === 'strip', 'preset=strip parsed');
assert(strip.T.config.clockScale === 1.5, 'clockScale override parsed');
assert(strip.T.config.actionScale === 0.7, 'preset supplies default action scale');
assert(strip.T.config.timerScale === 0.7, 'preset supplies default timer scale');
assert(strip.T.config.privacy === 'strict', 'privacy=strict parsed');
assert(strip.body.className.indexOf('preset-strip') >= 0, 'body gets preset class');
assert(strip.body.className.indexOf('privacy-strict') >= 0, 'body gets privacy class');
assert(strip.body.className.indexOf('bg-chroma') >= 0, 'preset load keeps bg mode');

const corner = loadOverlay('?preset=corner');
assert(corner.T.config.preset === 'corner', 'preset=corner parsed');
assert(corner.T.config.clockScale === 0.8 && corner.T.config.actionScale === 0.85, 'corner preset independent scales');

const savedPrefs = loadOverlay('', {
  'leaguehelper.overlay.preferences.v1': JSON.stringify({
    opacity: 70, actionFontSize: 23, preset: 'strip', hideWhenIdle: true
  })
});
assert(savedPrefs.T.config.preset === 'strip', 'saved layout preset overrides default URL preset');
assert(savedPrefs.T.config.opacity === 70, 'saved overlay opacity is restored');
assert(savedPrefs.T.config.actionFontSize === 23, 'saved advice font size is restored');
assert(savedPrefs.body.style['--action-font-size'] === '23px', 'saved advice font size is applied');
assert(savedPrefs.T.config.hideWhenIdle === true, 'hide-when-idle preference is restored');
assert(savedPrefs.body.classList.contains('hide-no-game'), 'overlay content hides outside a game when enabled');
assert(savedPrefs.body.classList.contains('idle'), 'overlay starts in compact idle state');
savedPrefs.T.applyGame({ status: 'live', inGame: true, time: 25 });
assert(!savedPrefs.body.classList.contains('hide-no-game'), 'overlay content appears when a live game starts');
assert(!savedPrefs.body.classList.contains('idle'), 'overlay leaves compact idle state during a game');
savedPrefs.T.applyGame({ status: 'no_game', inGame: false });
assert(savedPrefs.body.classList.contains('hide-no-game'), 'overlay content hides again after the game');
assert(savedPrefs.body.classList.contains('idle'), 'overlay returns to compact idle state after the game');

const second = loadOverlay('?preset=second-monitor');
assert(second.T.config.preset === 'second-monitor', 'preset=second-monitor parsed');
assert(second.T.config.clockScale === 1.2, 'second-monitor preset scales up the clock');

const priv = strip.T;
assert(priv.privacyText('dive Faker#EUW now', true).indexOf('[name]') >= 0, 'strict privacy inserts name marker');
assert(priv.privacyText('dive Faker#EUW now', true).indexOf('Faker') < 0, 'strict privacy strips Name#TAG');
assert(priv.privacyText('server #EUW down', true).indexOf('[tag]') >= 0, 'strict privacy strips bare #TAG');
assert(priv.privacyText('word '.repeat(200), true).length <= 120, 'strict text capped at 120');
assert(priv.privacyText('a\u0000b\u0007c', true) === 'a b c', 'control characters removed');

priv.applyGame({ status: 'live', inGame: true, time: 100, sessionId: 's1' });
priv.applyCoach({ text: 'DO NOW: dive Faker#EUW now <script>alert(1)</script>', age: 1, status: 'ok' });
assert(strip.els.donow.style.display === 'flex', 'strict coach action shown');
assert(strip.els.donowText.innerHTML.indexOf('Faker#EUW') < 0, 'strict strips Name#TAG from rendered action');
assert(strip.els.donowText.innerHTML.indexOf('[name]') >= 0, 'strict rendered action keeps marker');
assert(strip.els.donowText.innerHTML.indexOf('<script>') < 0, 'strict still escapes markup');

const ttl = loadOverlay('?bg=dark');
const TT = ttl.T;
const TE = ttl.els;
TT.applyGame({ status: 'live', inGame: true, time: 300, sessionId: 's1' });
TT.applyCoach({ text: 'DO NOW: old coach call', age: 300, status: 'ok' });
assert(TE.donow.style.display === 'none', 'aged coach action hidden by TTL');
TT.applyCoach({ text: 'DO NOW: fresh coach call', age: 1, status: 'ok' });
assert(TE.donow.style.display === 'flex' && TE.donowText.innerHTML.indexOf('fresh coach call') >= 0, 'fresh coach action shown');
TT.applyDeath({ text: '===DEATH===\nDIED: 05:00', age: 1, status: 'ok', structured: { died: '05:00', doNow: 'death priority action' } });
assert(TE.donowText.innerHTML.indexOf('death priority action') >= 0, 'fresh death beats coach in local fallback');
assert(TE.death.style.display === 'flex', 'fresh death headline shown');
ttl.advance(61000);
TT.tick();
assert(TE.death.style.display === 'none', 'death hidden after 60s TTL');
assert(TE.donowText.innerHTML.indexOf('fresh coach call') >= 0, 'coach action returns after death expires');
ttl.advance(40000);
TT.tick();
assert(TE.donow.style.display === 'none', 'coach hidden after 90s TTL');

const api = loadOverlay('');
const AT = api.T;
const AE = api.els;
AT.applyGame({ status: 'live', inGame: true, time: 100, sessionId: 's1' });
AT.applyCoach({ text: 'DO NOW: local coach', age: 1, status: 'ok' });
assert(AE.donow.style.display === 'flex', 'local coach fallback shown before action endpoint');
AT.applyAction({ ok: true, action: null });
assert(AE.donow.style.display === 'none', 'authoritative empty action hides local fallback');
AT.applyAction({ ok: true, action: { kind: 'objective', text: 'objective window', priority: 2, ageSec: 1, sessionId: 's1' } });
assert(AE.donowText.innerHTML.indexOf('objective window') >= 0, 'api objective action shown');
AT.applyAction({ ok: true, action: { kind: 'coach', text: 'api coach', priority: 1, ageSec: 300, sessionId: 's1' } });
assert(AE.donow.style.display === 'none', 'expired api action hidden without local fallback');
AT.applyAction({ ok: true, action: { kind: 'coach', text: 'api coach', priority: 1, ageSec: 1, sessionId: 'other' } });
assert(AE.donow.style.display === 'none', 'session-mismatched api action hidden');
AT.applyAction({ ok: true, action: { kind: 'death', text: '<b>urgent</b>', priority: 3, ageSec: 1, sessionId: 's1' } });
assert(AE.donowText.innerHTML.indexOf('&lt;b&gt;urgent&lt;/b&gt;') >= 0 && AE.donowText.innerHTML.indexOf('<b>') < 0, 'api action text escaped');
const past = Math.floor(Date.now() / 1000) - 10;
AT.applyAction({ ok: true, action: { kind: 'coach', text: 'expired by expiresAt', priority: 1, ageSec: 1, expiresAt: past, sessionId: 's1' } });
assert(AE.donow.style.display === 'none', 'expiresAt in the past hides action');
const future = Math.floor(Date.now() / 1000) + 3600;
AT.applyAction({ ok: true, action: { kind: 'coach', text: 'valid by expiresAt', priority: 1, ageSec: 1, expiresAt: future, sessionId: 's1' } });
assert(AE.donow.style.display === 'flex', 'future expiresAt keeps action');
const sureAt = confidence => { AT.applyAction({ ok: true, action: { kind: 'coach', text: 'sure ' + confidence, priority: 1, ageSec: 1, sessionId: 's1', confidence } }); return AE.donowSure.textContent; };
assert(sureAt('medium') === 'likely' && sureAt('low') === 'guess', 'unsure advice is tagged');
assert(sureAt('high') === '' && sureAt(undefined) === '', 'sure or unstated advice has no tag');
AT.applyAction({ ok: false });
assert(AE.donow.style.display === 'flex' && AE.donowText.innerHTML.indexOf('local coach') >= 0, 'rejected action envelope falls back to local coach');

const ses = loadOverlay('');
const ST = ses.T;
const SE = ses.els;
ST.applyGame({ status: 'live', inGame: true, time: 100, sessionId: 's1' });
ST.applyCoach({ text: 'DO NOW: s1 call', age: 1, status: 'ok' });
ST.applyDeath({ text: '===DEATH===\nDIED: 01:40', age: 1, status: 'ok', structured: { died: '01:40', doNow: 's1 death call' } });
assert(SE.donow.style.display === 'flex' && SE.death.style.display === 'flex', 's1 action and death visible');
const before = ST.refreshCount;
ST.applyGame({ status: 'live', inGame: true, time: 120, sessionId: 's2' });
assert(ST.gameSession === 's2', 'game session tracked');
assert(SE.donow.style.display === 'none' && SE.death.style.display === 'none', 'session change clears action and death');
assert(ST.refreshCount > before, 'session change triggers immediate refresh');
ST.applyCoach({ text: 'DO NOW: s2 call', age: 1, status: 'ok' });
assert(SE.donowText.innerHTML.indexOf('s2 call') >= 0, 'new session coach shown');
ST.applyDeath({ text: '===DEATH===\nDIED: 02:00', age: 1, status: 'ok', sessionId: 's1', structured: { died: '02:00', doNow: 'stale death call' } });
assert(SE.death.style.display === 'none', 'death from an older session hidden');
assert(SE.donow.style.display === 'flex', 'session-mismatched death does not displace current action');
const mid = ST.refreshCount;
ST.applyGame({ status: 'no_game', inGame: false });
assert(SE.donow.style.display === 'none', 'game end clears action');
assert(ST.refreshCount > mid, 'game end triggers immediate refresh');
ST.applyGame({ status: 'live', inGame: true, time: 10, sessionId: 's3' });
assert(ST.refreshCount > mid + 1, 'game start triggers immediate refresh');

const stale = loadOverlay('');
const XT = stale.T;
const XE = stale.els;
XT.applyGame({ status: 'live', inGame: true, time: 250, dragonKills: [{ t: 0, type: 'Fire' }], baronKills: [{ t: 0 }] });
assert(XE.objDragon.classList.contains('soon'), 'dragon soon class while clock fresh');
assert(XE.dragonState.textContent === 'Soon', 'dragon soon text state present');
stale.advance(7000);
XT.tick();
assert(!XE.objDragon.classList.contains('soon') && !XE.objDragon.classList.contains('up'), 'no up/soon color while clock stale');
assert(XE.objDragon.classList.contains('stale'), 'dragon timer marked stale');
assert(XE.dragonState.textContent === 'Old', 'dragon timer text state stale');
assert(XT.connInfo().text === 'Old data', 'connection reports stale');
XT.applyGame({ status: 'live', inGame: true, time: 251, dragonKills: [{ t: 0, type: 'Fire' }], baronKills: [{ t: 0 }] });
assert(!XE.objDragon.classList.contains('stale') && XE.dragonState.textContent === 'Soon', 'fresh game data restores timer state');
XT.applyGame({ status: 'live', inGame: true, time: 320, dragonKills: [{ t: 0, type: 'Fire' }], baronKills: [{ t: 0 }] });
assert(XE.dragonVal.textContent === 'Up' && XE.dragonState.textContent === '', 'dragon up shown as text once, not UP UP');
assert(XE.objDragon.classList.contains('up') && !XE.objDragon.classList.contains('soon'), 'dragon up class only when up');


// ALT: same freshness, session and status gates as the coach DO NOW fallback.
const COACH = 'DO NOW: take dragon\nALT: invade <b>top side</b>';
function altOverlay() {
  const o = loadOverlay('');
  o.T.applyGame({ status: 'live', inGame: true, time: 168, sessionId: 's1' });
  o.altShown = () => o.els.nextrec.style.display === 'flex';
  return o;
}
const coachAction = { ok: true, action: { kind: 'coach', text: 'take dragon', priority: 1, ageSec: 1, sessionId: 's1' } };
const fresh = { text: COACH, age: 1, status: 'ok', sessionId: 's1', worker: { status: 'ok' } };

// Readout layout: the instruction leads, detail follows, nothing is dropped.
const READOUT = '**FARM TO SIX**\nContext: Lee Sin is DEAD(22s).\nReason: Your camps are up\nand theirs are unknown.\n**DO NOW:** Take raptors.\nALT: Gank <b>mid</b>.\nTRIAGE: WIN PATH=scale';
{
  const r = altOverlay();
  r.T.applyAction({ ok: true, action: { kind: 'coach', text: READOUT, priority: 1, ageSec: 1, sessionId: 's1' } });
  const body = r.els.donowText.innerHTML;
  assert(body.indexOf('<div>Take raptors.</div>') === 0, 'the DO NOW line comes first even with Markdown labels');
  assert(r.els.donowCall.textContent === 'Farm to six', 'the call is shown as the headline, without capitals');
  assert(body.indexOf('Lee Sin is DEAD(22s).') > 0 && body.indexOf('Your camps are up and theirs are unknown.') > 0 && body.indexOf('Priorities: Win by: scale') > 0, 'context, wrapped reason and triage are kept');
  assert(body.indexOf('Otherwise: Gank &lt;b&gt;mid') > 0, 'ALT stays in the card while its own card is hidden');
  r.T.applyCoach({ text: READOUT, age: 1, status: 'ok', sessionId: 's1', worker: { status: 'ok' } });
  assert(r.altShown() && r.els.donowText.innerHTML.indexOf('Otherwise:') < 0, 'ALT is not shown twice');
  r.T.applyAction({ ok: true, action: { kind: 'coach', text: 'HOLD\nABSTAIN: Smite stage unknown', priority: 1, ageSec: 1, sessionId: 's1' } });
  assert(r.els.donowText.innerHTML.indexOf('<div>Hold</div>') === 0 && r.els.donowText.innerHTML.indexOf('Not known: Smite stage unknown') > 0, 'an abstaining readout still shows its call and the missing field');
  r.T.applyAction({ ok: true, action: { kind: 'alert', text: '[DERIVED] Baron spawns at 20:00.', priority: 2, ageSec: 1, sessionId: 's1' } });
  assert(r.els.donowText.innerHTML === '<div>Baron spawns at 20:00.</div>' && r.els.donowKind.textContent === 'Alert' && r.els.donow.dataset.kind === 'alert', 'alerts are labelled and lose the internal tag');
  r.T.applyGame({ status: 'live', inGame: true, time: 169, sessionId: 's1', enemyTeam: [{ champ: "Kai'Sa" }, { champ: 'Lee Sin' }] });
  r.T.applyAction({ ok: true, action: { kind: 'coach', text: "SAVE R FOR KAI'SA, NOT LEE SIN\nDO NOW: Wait.", priority: 1, ageSec: 1, sessionId: 's1' } });
  assert(r.els.donowCall.textContent === "Save R for Kai'Sa, not Lee Sin", 'a headline in capitals becomes a sentence with champion names and ability keys intact');
  r.T.applyDeath({ text: 'PENDING|16:48|Foe', age: 1, status: 'ok' });
  r.T.applyAction({ ok: true, action: { kind: 'death', text: 'Death at 16:48 to Foe - analyzing', priority: 3, ageSec: 1, sessionId: 's1' } });
  assert(r.els.donow.style.display === 'none' && r.els.death.style.display === 'flex', 'a pending death is not repeated as an instruction');
  const drakes = team => [300, 600, 900, 1200].map((t, i) => ({ t, type: 'Fire', team: i < 3 ? 'ORDER' : team }));
  assert(r.T.objectives({ dragonKills: drakes('ORDER') }).dragonNext === 1560, 'Elder timer is 6:00 after a soul');
  assert(r.T.objectives({ dragonKills: drakes('CHAOS') }).dragonNext === 1500, 'no soul at 3-1 keeps the 5:00 timer');
}

let alt = altOverlay();
alt.T.applyCoach(fresh);
assert(alt.altShown(), 'ALT shown by local fallback before /api/action has answered');
assert(alt.els.nextText.innerHTML.indexOf('&lt;b&gt;top side') >= 0, 'ALT text escaped');
alt.T.applyAction(coachAction);
assert(alt.altShown(), 'ALT shown beside the selected coach action');
alt.T.applyAction({ ok: true, action: null });
assert(!alt.altShown(), 'ALT hidden when /api/action answers with no action');
alt.T.applyAction({ ok: false });
assert(alt.altShown(), 'ALT fallback returns when the action response is rejected');
alt.T.applyAction({ ok: true, action: { kind: 'alert', text: 'dragon soon', priority: 2, ageSec: 1, sessionId: 's1' } });
assert(!alt.altShown(), 'ALT hidden when a non-coach action is selected');
alt.T.applyAction(coachAction);
alt.advance(91000);
alt.T.applyAction(coachAction);
assert(!alt.altShown(), 'ALT expires after the 90s coach TTL');

alt = altOverlay();
alt.T.applyCoach(Object.assign({}, fresh, { age: 900 }));
assert(!alt.altShown(), 'stale ALT hidden');
alt.T.applyCoach(Object.assign({}, fresh, { sourceAgeSec: 900 }));
assert(!alt.altShown(), 'ALT hidden when its game observation is stale');
alt.T.applyCoach(Object.assign({}, fresh, { sessionId: 'other' }));
assert(!alt.altShown(), 'wrong-session ALT hidden');
alt.T.applyCoach(Object.assign({}, fresh, { status: 'error' }));
assert(!alt.altShown(), 'ALT hidden when the coach file failed to read');
for (const status of ['failed', 'disconnected', 'starting', 'no_game']) {
  alt.T.applyCoach(Object.assign({}, fresh, { worker: { status } }));
  assert(!alt.altShown() && alt.els.donow.style.display === 'none', 'coach worker status ' + status + ' hides ALT and local DO NOW');
}
alt.T.applyCoach(fresh);
assert(alt.altShown(), 'ALT returns with a fresh successful result');

const report = { text: '===DEATH===\nDIED: 02:40', age: 1, status: 'ok', sessionId: 's1',
  structured: { died: '02:40', facts: ['collapsed on'], now: 'buy', next: 'farm', doNow: 'reset first' } };
alt.T.applyDeath(report);
assert(!alt.altShown(), 'ALT hidden while a death report is active');
assert(alt.els.death.classList.contains('do-now-shown'), 'death card does not repeat the DO NOW already shown');
alt.T.applyAction(coachAction);
assert(!alt.altShown(), 'ALT stays hidden during death even if coach advice is selected');
assert(!alt.els.death.classList.contains('do-now-shown') && alt.els.deathDetail.innerHTML.indexOf('reset first') >= 0,
  'death DO NOW kept in the card when it is not the action on screen');
alt.advance(61000);
alt.T.applyCoach(fresh);
alt.T.applyAction(coachAction);
assert(alt.altShown(), 'ALT returns after the death report expires');

// Free placement: every element has its own rectangle on the whole display.
const LAYOUT = 'leaguehelper.overlay.layout.v3';
const IDS8 = ['connCard', 'objDragon', 'objBaron', 'objInhib', 'donow', 'nextrec', 'death', 'diagCard', 'infoCard', 'resCard'];
const inside = (r, w, h) => r.x >= 0 && r.y >= 0 && r.x + r.w <= w && r.y + r.h <= h;
const overlaps = (a, b) => a.x < b.x + b.w && b.x < a.x + a.w && a.y < b.y + b.h && b.y < a.y + a.h;
for (const [w, h] of [[2560, 1440], [2048, 1152], [3840, 2160], [1920, 1080]]) {
  for (const preset of ['corner', 'default', 'strip', 'second-monitor']) {
    const o = loadOverlay('?preset=' + preset, null, [w, h]);
    const rects = IDS8.map(id => o.T.currentRect(id));
    assert(rects.every(r => inside(r, w, h)), preset + ' starts on screen at ' + w + 'x' + h);
    assert(!rects.some((a, i) => rects.some((b, k) => k > i && overlaps(a, b))), preset + ' cards do not overlap at ' + w + 'x' + h);
  }
}
const layout = loadOverlay('', { [LAYOUT]: JSON.stringify({
  objDragon: { x: 2300, y: 1300, w: 200, h: 80 }, donow: { x: 30, y: 900, w: 700, h: 400 }, death: { x: 'bad' } }) });
assert(layout.els.objDragon.style.transform === 'translate3d(2300px,1300px,0)', 'a card restores a position beyond the old 1400x1000 limit');
assert(layout.els.donow.style['--w'] === '700px' && layout.els.donow.style['--h'] === '400px', 'coaching card restores its own size');
assert(layout.T.currentRect('death').w > 0, 'a damaged saved rectangle falls back to the default');
const smaller = loadOverlay('', layout.storage, [1920, 1080]);
assert(inside(smaller.T.currentRect('objDragon'), 1920, 1080), 'saved layout is pulled back onto a smaller display');

// Dragon, baron and an inhibitor form one strip until the player moves one of them.
for (const [w, h] of [[2560, 1440], [1920, 1080], [1707, 960]]) {
  for (const preset of ['corner', 'default', 'strip', 'second-monitor']) {
    const o = loadOverlay('?preset=' + preset, null, [w, h]);
    const [c, d, b] = ['objDragon', 'objBaron', 'objInhib'].map(id => o.T.currentRect(id));
    assert(c.x + c.w === d.x && d.x + d.w === b.x && c.y === d.y && d.y === b.y && c.h === b.h,
      preset + ' timers form one strip at ' + w + 'x' + h);
  }
}
const strip3 = loadOverlay('?preset=corner', null, [2560, 1440]), joined = strip3.els;
strip3.T.applyGame({ status: 'live', inGame: true, time: 1500, sessionId: 's1', objectives: { dragonNext: 1600, baronNext: 1700 } });
assert(joined.objBaron.classList.contains('join-left') && !joined.objBaron.classList.contains('join-right') && joined.objInhib.style.display === 'none', 'touching timers are joined and no inhibitor is shown while all stand');
strip3.T.applyGame({ status: 'live', inGame: true, time: 1500, sessionId: 's1', objectives: { dragonNext: 1600, baronNext: 1700,
  inhibitors: [{ side: 'mine', lane: 'mid', back: 1560 }, { side: 'enemy', lane: 'top', back: 1700 }] } });
assert(joined.objBaron.classList.contains('join-right') && joined.inhibVal.textContent === '1:00' && joined.inhibLab.textContent === 'Your mid inhib' && joined.inhibState.textContent === '+1' && joined.objInhib.classList.contains('bad'), 'a fallen inhibitor joins the strip with its side, lane and time');
assert(!layout.els.objBaron.classList.contains('join-left'), 'a timer moved away leaves the strip');
const moved = loadOverlay('', { 'leaguehelper.overlay.layout.v2': JSON.stringify({ donow: { x: 30, y: 900, w: 700, h: 400 }, objDragon: { x: 5, y: 5, w: 300, h: 90 } }) });
assert(moved.T.currentRect('donow').w === 700 && moved.T.currentRect('objDragon').h < 40, 'an older layout keeps its cards but takes the smaller timers');

for (const id of IDS8) {
  const dirs = layout.els[id].children.map(c => c.dataset.dir).sort().join();
  assert(dirs === 'e,n,ne,nw,s,se,sw,w', id + ' has all eight resize handles');
}
const box = { x: 500, y: 500, w: 300, h: 200 }, view = { w: 2560, h: 1440 }, min = [100, 50];
const sized = {
  n: [500, 490, 300, 210], s: [500, 500, 300, 190], e: [500, 500, 320, 200], w: [520, 500, 280, 200],
  nw: [520, 490, 280, 210], ne: [500, 490, 320, 210], sw: [520, 500, 280, 190], se: [500, 500, 320, 190] };
for (const dir of Object.keys(sized)) {
  const r = layout.T.resizeRect(box, dir, 20, -10, min, view);
  assert([r.x, r.y, r.w, r.h].join() === sized[dir].join(), 'handle ' + dir + ' moves only its own edges');
}
const tiny = layout.T.resizeRect(box, 'nw', 9999, 9999, min, view);
assert(tiny.w === 100 && tiny.h === 50 && tiny.x + tiny.w === 800 && tiny.y + tiny.h === 700, 'minimum size keeps the opposite corner fixed');
const huge = layout.T.resizeRect(box, 'se', 9999, 9999, min, view);
assert(huge.x + huge.w === 2560 && huge.y + huge.h === 1440, 'cards can grow to the 2K screen edge');

// Real pointer events.
const ptr = (x, y, target) => ({ button: 0, pointerId: 1, clientX: x, clientY: y, target, preventDefault() {} });
function gesture(o, id, target, dx, dy) {
  const on = o.els[id].listeners;
  on.pointerdown(ptr(100, 100, target)); on.pointermove(ptr(100 + dx, 100 + dy, target)); on.pointerup(ptr(0, 0, target));
}
const before2 = layout.T.currentRect('donow'), other = JSON.stringify(layout.T.currentRect('nextrec'));
gesture(layout, 'donow', layout.els.donow, 1500, -300);
assert(JSON.stringify(layout.T.currentRect('donow')) === JSON.stringify(before2), 'locked cards ignore the pointer');
layout.window.__leagueHelperSetEditMode(true);
gesture(layout, 'donow', layout.els.donow, 1500, -300);
assert(layout.T.currentRect('donow').x === 1530 && layout.T.currentRect('donow').y === 600, 'card drags across the 2K screen');
const east = layout.els.donow.children.find(c => c.dataset.dir === 'e');
gesture(layout, 'donow', east, 60, 500);
assert(layout.T.currentRect('donow').w === 760 && layout.T.currentRect('donow').h === 400, 'edge handle resizes one side');
assert(JSON.stringify(layout.T.currentRect('nextrec')) === other, 'other cards do not move');
assert(loadOverlay('', layout.storage).T.currentRect('donow').x === 1530, 'layout persists');
layout.window.__leagueHelperResetLayout();
assert(!(LAYOUT in layout.storage) && layout.T.currentRect('donow').x !== 1530, 'reset restores default positions');
const font = loadOverlay('', { 'leaguehelper.overlay.preferences.v1': JSON.stringify({ actionFontSize: 27 }) });
font.window.__leagueHelperResetLayout();
assert(font.body.style['--action-font-size'] === '19px', 'reset restores the 19px text size');

// Game state, coach health and advice age are separate facts.
const sep = loadOverlay('');
const live = { status: 'live', inGame: true, time: 168, sessionId: 's1' };
sep.T.applyGame(live);
sep.T.applyCoach({ text: 'OUT OF GAME', age: 900, status: 'ok', sessionId: null, availability: 'not_reporting',
  notice: 'Game is live, but the coach has not reported yet. Check AutoCoach.', worker: { status: 'no_game' } });
assert(sep.T.connInfo().text === 'Live' && Math.floor(sep.T.clockNow()) === 168, 'a silent coach does not make a 2:48 game look idle');
assert(/has not reported/.test(sep.els.coachNotice.textContent) && sep.els.diagCard.style.display === 'flex', 'a silent coach is reported during the game');
sep.T.applyCoach({ text: 'DO NOW: hold', age: 1, status: 'ok', sessionId: 's1', availability: 'fresh', notice: '', worker: { status: 'ok' } });
assert(sep.els.diagCard.style.display === 'none' && sep.els.donow.style.display === 'flex', 'fresh advice shows without a notice');
sep.T.applyGame({ status: 'api_error', inGame: false, error: 'timeout' });
assert(sep.T.inGame && sep.els.donow.style.display === 'flex', 'one failed live poll keeps the game and its advice');
assert(sep.T.connInfo().text === 'Game not answering', 'the failed poll itself is still visible');
sep.advance(61000);
sep.T.applyGame({ status: 'api_error', inGame: false, error: 'timeout' });
assert(!sep.T.inGame, 'a long live-client failure ends the grace period');
sep.T.setDebug(true);
assert(sep.els.diagCard.style.display === 'flex', 'debug mode keeps troubleshooting visible');
sep.T.setDebug(false);
assert(sep.els.diagCard.style.display === 'none', 'troubleshooting hides when debug mode is off');

// Game summary: slim while playing, open while dead and at the start.
const info = loadOverlay('');
const infoGame = extra => Object.assign({ status: 'live', inGame: true, time: 700, sessionId: 's1',
  objectives: { dragonNext: 800, elderNext: false, baronNext: 1200 },
  summary: { kills: { mine: 5, enemy: 7 }, itemGoldDiff: -2100, down: { mine: 0, enemy: 1 }, meDead: false,
    opponent: { champ: '<b>Zed', csDiff: -12, levelDiff: 1, itemGoldDiff: null } } }, extra);
const isOpen = () => info.els.infoCard.classList.contains('open');
info.T.applyGame(infoGame({ time: 20 }));
assert(info.els.infoCard.style.display === 'flex' && isOpen(), 'the panel opens its plan at the start of the game');
info.T.applyGame(infoGame());
assert(!isOpen() && /5\u20137/.test(info.els.infoSlim.innerHTML) && /\u22122\.1k/.test(info.els.infoSlim.innerHTML) && /5 v 4/.test(info.els.infoSlim.innerHTML), 'team kills, items and players alive lead the panel');
const panel = () => info.els.infoBody.innerHTML;
assert(panel().indexOf('<b>Zed') < 0 && /CS<\/span><b class="minus">\u221212/.test(panel()) && !/Items<\/span>/.test(panel()), 'the panel escapes names and leaves unknown values out');
assert(!/5\u20137|\u22122\.1k/.test(panel()), 'team totals are not repeated below');
const withNumbers = extra => { const g = infoGame(); g.summary = Object.assign({}, g.summary, extra); return g; };
info.T.applyGame(withNumbers({ farm: { cs: 90, perMin: 7.5 }, lanes: [{ label: 'Top', kills: [1, 2], levelDiff: 1, itemGoldDiff: 800 }, { label: 'Mid', me: true, kills: [3, 3] }],
  enemyDamage: { physical: 58, magic: 36, true: 6, carry: { champ: 'Zed' } } }));
assert(/7\.5<\/b> \/ 8/.test(panel()) && /Top/.test(panel()) && !/>Mid</.test(panel()) && /~58%<\/b> physical/.test(panel()) && /~6%<\/b> true/.test(panel()), 'farm, other lanes and enemy damage are shown, your own lane only once');
info.T.applySettings({ settings: { lanes: false, damage: false, farmTarget: 9 } });
assert(!/Top/.test(panel()) && !/physical/.test(panel()) && /\/ 9/.test(panel()), 'parts of the panel can be switched off');
info.T.applySettings({ settings: {} });
const withJungler = j => withNumbers({ jungler: j });
info.T.applyGame(withJungler({ champ: 'Lee Sin', dead: false, t: 665, what: 'kill on Ahri' }));
assert(/Lee Sin <b[^>]*>kill on Ahri, 0:3[56] ago/.test(panel()), 'the enemy jungler sighting is in the panel');
info.T.applyGame(withJungler({ champ: 'Lee Sin', dead: false, t: 500, what: 'Dragon' }));
assert(/class="old">Dragon, 3:2/.test(panel()), 'an old sighting is dimmed');
info.T.applyGame(withJungler({ champ: 'Lee Sin', dead: true, backAt: 725, t: 695, what: 'died' }));
assert(/dead until 12:05/.test(panel()), 'a dead jungler shows when they are back');

// The resource group is one card with three sections.
const res = () => info.els.resCard.innerHTML;
const buy = (gold, left) => ({ status: 'ok', sessionId: 's1', gold, assetVersion: '16.18.1', next: { id: 3152, name: 'Rocketbelt', cost: 2600, goldToComplete: left },
  summary: { nextRecall: { kind: 'component', name: 'Alternator' } } });
info.T.applyGame(withNumbers({ mana: { value: 100, max: 400, combo: 210, low: true }, xp: { level: 7, percent: 43, melee: 9, caster: 17 } }));
info.T.applyPurchase(buy(692.4, 2600));
assert(/\u22121,908/.test(res()) && /You can buy Alternator/.test(res()) && /img\/item\/3152\.png/.test(res()) && /No mana for a full combo/.test(res()) && /Level 8/.test(res()) && /43%/.test(res()), 'next buy, mana and experience share one card');
info.T.applyPurchase(buy(2700, 2600));
assert(/Recall now/.test(res()) && /Ready/.test(res()), 'the card says when the item is paid for');
info.T.applySettings({ settings: { mana: false } });
assert(!/Mana/.test(res()) && /Level 8/.test(res()), 'one section can be switched off');
info.T.applySettings({ settings: { resources: false } });
assert(info.els.resCard.style.display === 'none' && info.els.infoCard.style.display === 'flex', 'the group can be switched off on its own');
info.T.applySettings({ settings: {} });
info.window.__leagueHelperSetEditMode(true);
const panelAt = JSON.stringify(info.T.currentRect('infoCard'));
gesture(info, 'resCard', info.els.resCard, 40, -60);
assert(JSON.stringify(info.T.currentRect('infoCard')) === panelAt && JSON.parse(info.storage[LAYOUT]).resCard, 'the group moves as one, apart from the panel, and is remembered');
info.window.__leagueHelperSetEditMode(false);

// Notes: once per game, for a few seconds.
const nt = loadOverlay('');
const noteGroups = { sessionId: 's1', opening: [{ key: 'against', title: 'Against them', notes: [{ who: 'Zed', text: '<i>Hold W' }] }] };
nt.T.applyGame({ status: 'live', inGame: true, time: 5, sessionId: 's1' });
nt.T.applyNotes(noteGroups);
assert(nt.els.notesCard.style.display === 'flex' && /Zed<\/b>: &lt;i&gt;Hold W/.test(nt.els.notesBody.innerHTML), 'notes appear at the start, escaped');
nt.advance(24500); nt.T.tick();
assert(nt.els.notesCard.classList.contains('leaving'), 'notes fade before they go');
nt.advance(1000); nt.T.tick();
assert(nt.els.notesCard.style.display === 'none', 'notes leave after 25 seconds');
nt.T.applyNotes(noteGroups);
assert(nt.els.notesCard.style.display === 'none', 'notes do not come back in the same game');
const late = loadOverlay('');
late.T.applyGame({ status: 'live', inGame: true, time: 400, sessionId: 's1' });
late.T.applyNotes(noteGroups);
assert(late.els.notesCard.style.display === 'none', 'no notes when joining a running game');

// Ctrl+Alt: cards move, but no toolbar and no sample cards appear.
const quick = loadOverlay('');
quick.T.applyGame({ status: 'live', inGame: true, time: 400, sessionId: 's1' });
quick.window.__leagueHelperSetEditMode(true, true);
assert(quick.body.classList.contains('quick-edit') && quick.els.notesCard.style.display === 'none', 'holding the keys shows no samples');
gesture(quick, 'objDragon', quick.els.objDragon, 10, 200);
assert(JSON.parse(quick.storage[LAYOUT]).objDragon.y > 200, 'holding the keys moves a card');
quick.window.__leagueHelperSetEditMode(false, false);
assert(!quick.body.classList.contains('quick-edit') && !quick.body.classList.contains('layout-edit'), 'letting go locks the cards');

info.T.applyGame(infoGame());
info.window.__leagueHelperToggleInfo();
assert(isOpen(), 'the shortcut unfolds the summary');
const dead = infoGame(); dead.summary = Object.assign({}, dead.summary, { meDead: true });
info.T.applyGame(dead);
assert(isOpen(), 'summary is open while dead');
info.window.__leagueHelperToggleInfo();
assert(!isOpen(), 'the shortcut folds it again');
info.T.applyGame(infoGame()); info.T.applyGame(dead);
assert(isOpen(), 'the next death opens it again');
info.T.applyFocus({ ok: true, focus: { goal: 'Recall earlier', progress: 'You hold 1,500 gold', state: 'watch', evidence: '3 of 4 games' } });
assert(/Recall earlier/.test(info.els.infoGoal.innerHTML) && /class="watch"/.test(info.els.infoGoal.innerHTML), 'the goal and its warning are shown');
info.T.applyGame(infoGame({ sessionId: 's2' }));
assert(info.els.infoGoal.innerHTML === '', 'a goal from another game is not shown');
assert(info.els.dragonVal.textContent === '1:40' && info.els.baronVal.textContent === '8:20', 'timers use the spawn times from the server');
info.T.applyGame({ status: 'no_game', inGame: false });
assert(info.els.infoCard.style.display === 'none', 'summary disappears after the game');
const offPref = loadOverlay('', { 'leaguehelper.overlay.preferences.v1': JSON.stringify({ infoMode: 'off' }) });
offPref.T.applyGame(infoGame({ time: 20 }));
assert(offPref.els.infoCard.style.display === 'none', 'the summary can be turned off');

// The AI plan at the start, and who matters while dead.
const pl = loadOverlay('');
const planGame = (time, summary) => ({ status: 'live', inGame: true, time, sessionId: 's1', objectives: {},
  summary: Object.assign({ kills: { mine: 1, enemy: 2 }, meDead: false }, summary) });
const planBody = () => pl.els.infoBody.innerHTML;
const thePlan = { ok: true, sessionId: 's1', plan: { gameTime: 60, lines: [
  { key: 'win', label: 'WIN', text: '<b>Fight at level 6' }, { key: 'swing', label: 'SWING PLAY', text: 'Flank mid' }] } };
pl.T.applyGame(planGame(70));
pl.T.applyPlan(thePlan);
assert(/Fight at level 6/.test(planBody()) && planBody().indexOf('<b>Fight') < 0 && planBody().indexOf('CS per minute') < 0, 'the plan replaces the empty scoreboard at the start, escaped');
pl.T.applyGame(planGame(140));
assert(pl.els.infoCard.classList.contains('open'), 'a late plan stays open long enough to read');
pl.T.applyGame(planGame(700, { meDead: true, keyPlayers: { carry: { champ: 'Neeko', me: true, k: 6, d: 1, lead: 1800 }, threat: null,
  punish: { champ: 'Zed', me: false, k: 0, d: 4, lead: -1500 } } }));
assert(/You 6\/1, \+1\.8k items/.test(planBody()) && /Behind on theirs<\/i>Zed 0\/4/.test(planBody()) && /<i>Swing play<\/i>Flank mid/.test(planBody()) && !/Fight at level 6/.test(planBody()), 'while dead the card shows who matters and the swing play');
pl.T.applyPlan(Object.assign({}, thePlan, { sessionId: 'other' }));
assert(!/Flank mid/.test(planBody()), 'a plan from another game is not shown');

// Edit mode outside a game.
const edit = loadOverlay('', { 'leaguehelper.overlay.preferences.v1': JSON.stringify({ hideWhenIdle: true }) });
edit.T.applyGame({ status: 'no_game', inGame: false });
assert(edit.els.donow.style.display === 'none' && edit.body.classList.contains('hide-no-game'), 'idle overlay hidden with no sample');
edit.window.__leagueHelperSetEditMode(true);
assert(edit.els.donowText.innerHTML.indexOf('Sample') >= 0 && edit.els.donow.style.display === 'flex', 'edit mode shows a labelled sample card');
assert(!edit.body.classList.contains('hide-no-game'), 'edit mode overrides hide-when-idle');
edit.T.applyGame({ status: 'live', inGame: true, time: 30, sessionId: 's1' });
assert(edit.els.donow.style.display === 'none', 'sample never shown during a live game');
edit.T.applyGame({ status: 'no_game', inGame: false });
edit.window.__leagueHelperSetEditMode(false);
assert(edit.els.donow.style.display === 'none' && edit.body.classList.contains('hide-no-game'), 'leaving edit mode removes the sample and hides again');

// Slider value is the real size in every preset.
for (const preset of ['default', 'corner', 'strip', 'second-monitor']) {
  const p = loadOverlay('?preset=' + preset);
  assert(p.body.style['--action-font-size'] === '19px' && p.body.style['--advice-scale'] === '1', preset + ' preset keeps advice at 19px');
}
assert(loadOverlay('?scale=2').body.style['--advice-scale'] === '2', 'explicit URL scale still enlarges advice');

if (failures) {
  console.error(failures + ' assertion(s) failed');
  process.exit(1);
}
console.log('overlay harness: all assertions passed');
