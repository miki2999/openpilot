"""
Copyright (c) 2021-, Haibin Wen, sunnypilot, and a number of other contributors.

This file is part of sunnypilot and is licensed under the MIT License.
See the LICENSE.md file in the root directory for more details.

navweb's page for the phone, in Hebrew. Everything it shows goes in as text, never as HTML.
"""
import json

TEMPLATE = """<!doctype html>
<html lang="he" dir="rtl">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="theme-color" content="#0b1014">
<title>ניווט comma</title>
<style>
  :root { color-scheme: dark; --bg: #0b1014; --card: #151c22; --line: #2a3640; --text: #eef3f6; --muted: #9cabb7; --accent: #5dcaa5;
          --danger: #ff8080; }
  * { box-sizing: border-box; -webkit-tap-highlight-color: transparent; }
  [hidden] { display: none !important; }
  body { margin: 0; padding: 14px 14px 40px; background: var(--bg); color: var(--text); font: 17px/1.4 -apple-system, system-ui, Roboto, sans-serif; }
  main { max-width: 560px; margin: 0 auto; display: grid; gap: 14px; }
  button, input { font: inherit; color: inherit; }
  button { cursor: pointer; border: 0; border-radius: 12px; background: var(--card); padding: 12px 14px; min-height: 48px; }
  button:active { opacity: .7; }
  :focus-visible { outline: 2px solid var(--accent); outline-offset: 2px; }
  .muted { color: var(--muted); font-size: 14px; }
  .trip { background: #0d2a22; border: 1px solid #1c5a48; border-radius: 16px; padding: 14px; display: grid; gap: 8px; }
  .trip strong { font-size: 21px; overflow-wrap: anywhere; }
  .trip button { background: #3a1c1e; color: #ffc9c9; }
  .bar { position: relative; }
  .bar input { width: 100%; padding: 15px 16px; padding-inline-end: 52px; border-radius: 14px; border: 1px solid var(--line); font-size: 18px;
               background: var(--card); }
  .bar button { position: absolute; inset-inline-end: 4px; top: 50%; transform: translateY(-50%); background: none; color: var(--muted); padding: 0;
                width: 48px; font-size: 24px; }
  input::-webkit-search-cancel-button { display: none; }
  .quick { display: grid; grid-template-columns: 1fr 1fr; gap: 10px; }
  .quick button { text-align: start; min-height: 64px; min-width: 0; }
  .quick .muted, li .muted { display: block; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  .quick button.choosing { outline: 2px solid var(--accent); }
  .head { display: flex; justify-content: space-between; align-items: center; }
  .head button { background: none; color: var(--accent); font-size: 15px; }
  ul { list-style: none; margin: 0; padding: 0; background: var(--card); border-radius: 14px; overflow: hidden; }
  li { display: flex; align-items: stretch; }
  li + li { border-top: 1px solid var(--line); }
  li button { border-radius: 0; background: none; }
  li .pick { flex: 1; min-width: 0; text-align: start; display: flex; gap: 12px; align-items: center; justify-content: space-between; }
  li .pick > span:first-child { min-width: 0; }
  li .name { display: block; overflow-wrap: anywhere; }
  li .far { flex: none; color: var(--muted); font-size: 14px; }
  li .forget { color: var(--danger); font-size: 15px; }
  .notice { background: #14303a; border-radius: 12px; padding: 10px 14px; display: flex; justify-content: space-between; align-items: center; gap: 10px; }
  .notice button { background: none; color: var(--accent); }
  .problem { background: #3a2f12; color: #ffe6a8; border-radius: 12px; padding: 10px 14px; }
  .error { background: #3a1416; color: #ffd6d6; border-radius: 12px; padding: 12px 14px; }
  .problem:empty, .error:empty { display: none; }
  details { background: var(--card); border-radius: 14px; padding: 0 14px; }
  summary { padding: 14px 0; color: var(--muted); cursor: pointer; }
  details form { display: flex; gap: 8px; margin: 10px 0 14px; }
  details input { flex: 1; min-width: 0; padding: 12px; border-radius: 10px; border: 1px solid var(--line); font-size: 16px; background: var(--bg);
                  direction: ltr; text-align: left; }
  details form button { background: var(--accent); color: #04140a; }
  .update { display: grid; gap: 10px; padding-bottom: 14px; overflow-wrap: anywhere; }
  .update button { background: var(--accent); color: #04140a; }
  .update button:disabled { opacity: .4; cursor: default; }
  #drives .error { margin: 10px 0; }
  #drive-list { margin: 6px 0 10px; }
  #drive-list a { color: var(--accent); padding: 12px 0; min-height: 48px; margin-inline-start: auto; text-decoration: none; }
  #drive-list span { padding: 12px 0; }
  #drive-list li { flex-wrap: wrap; }
  #drive-list button { margin-inline-start: 12px; }
  #drive-list .summary { flex-basis: 100%; padding: 0 0 12px; line-height: 1.7; }
  #pair-help { padding-bottom: 14px; }
  .maplink { display: grid; gap: 2px; background: var(--card); border-radius: 14px; padding: 12px 14px; color: inherit; text-decoration: none; }
  .gps { direction: ltr; text-align: left; color: var(--muted); font-size: 13px; overflow-wrap: anywhere; padding-bottom: 14px; }
</style>
</head>
<body>
<main>
  <section class="trip" id="trip" hidden>
    <span class="muted">יעד</span>
    <strong id="destination" dir="auto" style="text-align: start"></strong>
    <span id="status"></span>
    <button id="clear">בטל ניווט</button>
  </section>
  <div class="problem" id="problem"></div>
  <a class="maplink" href="/map"><span>מפה</span>
    <span class="muted">הרכב, המסלול, מצלמות ודיווחים. המפה עצמה נטענת מ-OpenFreeMap, שרואה איזה אזור מוצג.</span></a>
  <form class="bar" id="search-form">
    <input id="query" type="search" enterkeyhint="search" autocomplete="off" autocorrect="off" aria-label="לאן נוסעים?"
           placeholder="כתובת, מקום או קישור מ-Waze">
    <button type="button" id="empty" aria-label="נקה" hidden>×</button>
  </form>
  <div class="notice" id="choosing" hidden><span id="choosing-text"></span><button id="stop-choosing">ביטול</button></div>
  <div class="error" id="error" role="alert"></div>
  <ul id="results" hidden></ul>
  <section class="quick" id="quick">
    <button id="home"><span>בית</span><span class="muted" id="home-name"></span></button>
    <button id="work"><span>עבודה</span><span class="muted" id="work-name"></span></button>
  </section>
  <section id="recent-section" hidden>
    <div class="head"><span class="muted">אחרונים</span><button id="edit">עריכה</button></div>
    <ul id="recent"></ul>
  </section>
  <details id="settings">
    <summary>הגדרות ומצב GPS</summary>
    <div class="muted" id="token-state"></div>
    <form id="token-form"><input id="token" placeholder="pk.…" autocomplete="off" autocapitalize="off" aria-label="Mapbox token"><button>שמור</button></form>
    <div class="gps"><strong>GPS details</strong><div id="gps-details"></div></div>
  </details>
  <details id="updates">
    <summary>עדכון תוכנה</summary>
    <form id="pair-form" hidden><input id="code" inputmode="numeric" maxlength="6" autocomplete="off" placeholder="הקוד מהמכשיר"
          aria-label="הקוד מהמכשיר"><button>חבר</button></form>
    <div class="muted" id="pair-help" hidden>הקוד מופיע במכשיר: Settings, Navigation, Phone Page Code. צריך אותו פעם אחת בכל דפדפן.</div>
    <div class="update" id="update" hidden>
      <div>מותקן: <bdi id="update-version"></bdi></div>
      <div id="update-status" role="status"></div>
      <button id="update-button"></button>
    </div>
  </details>
  <details id="reports">
    <summary>דיווחים על הדרך</summary>
    <div class="muted" id="reports-state" role="status"></div>
    <form id="reports-form" hidden><input id="reports-address" type="url" placeholder="https://…" autocomplete="off" autocapitalize="off"
          aria-label="כתובת הדיווחים"><button>שמור</button></form>
    <div class="update" id="reports-remove-row" hidden><button id="reports-remove">מחק את הכתובת</button></div>
    <div class="muted" style="padding-bottom: 14px">בזמן נסיעה נשלח לכתובת הזאת האזור שבו הרכב נוסע, ריבוע של כ-15 ק"מ, ולא המיקום המדויק.</div>
  </details>
  <details id="drives">
    <summary>הקלטות</summary>
    <div class="muted">להורדה למחשב, כדי לבדוק נסיעה. בלי מצלמת הנהג. ההקלטות פרטיות: יש בהן מיקום ווידאו של הדרך.</div>
    <div class="error" id="drives-error" role="alert"></div>
    <ul id="drive-list"></ul>
  </details>
</main>
<script>
const $ = (id) => document.getElementById(id);
const ERRORS = __ERRORS__;
const SLOTS = {home: 'הבית', work: 'העבודה'};
const showError = (message) => { $('error').textContent = message ? (ERRORS[message] || message) : ''; };

async function call(path, body) {
  let response, payload;
  try {
    response = await fetch(path, body === undefined ? {} : {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(body)});
    payload = await response.json();
  } catch (e) { throw new Error('אין קשר למכשיר. בדוק שהטלפון והמכשיר באותה רשת.'); }
  if (!response.ok) throw new Error(payload.error || 'הבקשה נכשלה');
  return payload;
}

let choosing = null;  // 'home' or 'work' while its address is being picked
let editing = false;
let shown = '';  // the places on the page now, so that a refresh doesn't replace a button under the finger

const formatDistance = (meters) => meters >= 9950 ? `${Math.round(meters / 1000)} ק"מ` : meters >= 1000 ? `${(meters / 1000).toFixed(1)} ק"מ`
                                                                                    : `${Math.round(meters / 10) * 10} מ'`;

function label(place) {
  if (place.name) return [place.name, place.detail || ''];
  const [name, ...rest] = (place.place_name || `${place.latitude.toFixed(5)}, ${place.longitude.toFixed(5)}`).split(/, (?=\\D)/);
  return [name, rest.join(', ')];
}

function item(place, forget) {
  const row = document.createElement('li'), pick = document.createElement('button'), text = document.createElement('span');
  pick.className = 'pick';
  for (const [i, line] of label(place).entries()) {
    if (!line) continue;
    const span = document.createElement('span');
    span.className = i ? 'muted' : 'name';
    span.dir = 'auto';
    span.style.textAlign = 'start';
    span.textContent = line;
    text.append(span);
  }
  pick.append(text);
  if (place.distance !== undefined && place.distance !== null) {
    const far = document.createElement('span');
    far.className = 'far';
    far.textContent = formatDistance(place.distance);
    pick.append(far);
  }
  pick.addEventListener('click', () => choose(place));
  row.append(pick);
  if (forget) {
    const button = document.createElement('button');
    button.className = 'forget';
    button.textContent = 'מחק';
    button.addEventListener('click', forget);
    row.append(button);
  }
  return row;
}

function render(state) {
  const {destination, instruction} = state;
  $('trip').hidden = !destination;
  if (destination) {
    $('destination').textContent = label(destination).filter(Boolean).join(', ');
    if (instruction) {
      const seconds = Math.max(0, instruction.timeRemaining);
      const arrival = new Date(Date.now() + seconds * 1000).toLocaleTimeString('he-IL', {hour: '2-digit', minute: '2-digit'});
      const minutes = Math.max(1, Math.round(seconds / 60)), distance = formatDistance(Math.max(0, instruction.distanceRemaining));
      $('status').textContent = `הגעה ${arrival} · ${minutes} דק' · ${distance}`;
    } else if (state.gpsDetails?.started === false) {
      $('status').textContent = 'היעד נשמר. המסלול יחושב כשהרכב יותנע.';
    } else {
      $('status').textContent = state.gps ? 'מחשב מסלול…' : 'ממתין לקליטת GPS…';
    }
  }
  $('problem').textContent = state.navigationEnabled ? '' : 'הניווט כבוי. הפעל אותו במכשיר: Settings, Navigation.';

  const places = state.places;
  const key = JSON.stringify([places, editing, choosing]);
  if (key !== shown) {
    shown = key;
    for (const slot of ['home', 'work']) {
      $(`${slot}-name`).textContent = places[slot] ? (editing ? 'הקש לשינוי' : label(places[slot])[0]) : 'הקש להגדרה';
      $(slot).className = choosing === slot ? 'choosing' : '';
      $(slot).onclick = () => places[slot] && !editing && !choosing ? choose(places[slot]) : startChoosing(slot);
    }
    $('recent-section').hidden = !(places.recent.length || places.home || places.work);
    $('recent').hidden = !places.recent.length;
    $('edit').textContent = editing ? 'סיום' : 'עריכה';
    $('recent').replaceChildren(...places.recent.map((place) => item(place, editing ? () => act('/api/forget', place) : null)));
    $('choosing').hidden = !choosing;
    $('choosing-text').textContent = choosing ? `חפש את כתובת ${SLOTS[choosing]} ובחר אותה` : '';
  }
  $('token-state').textContent = state.tokenHint ? `Mapbox token שמור (${state.tokenHint}). הדבק חדש כדי להחליף.` : 'לא נשמר Mapbox token.';
  $('gps-details').replaceChildren(...(state.gpsDetails?.summary ?? []).map((line) => {
    const item = document.createElement('div');
    item.textContent = line;
    return item;
  }));
  last = state;
}

let last = null;
let asked = 0;  // requests that change something: an older refresh's answer must not undo what they show
async function act(path, body) {
  const mine = ++asked;
  try {
    const state = await call(path, body);
    showError('');
    if (mine === asked) render(state);
    return true;
  } catch (e) { showError(e.message); return false; }
}

async function refresh() {
  if (document.hidden) return;
  const mine = asked;
  try {
    const state = await call('/api/state');
    if (mine === asked) render(state);
    if (offline) { offline = false; showError(''); }
  } catch (e) { offline = true; showError(e.message); }
}
let offline = false;

function startChoosing(slot) {
  choosing = slot;
  editing = false;
  if (last) render(last);
  $('query').focus();
}

function closeSearch() {
  search.latest++;
  $('query').value = '';
  $('query').blur();
  $('empty').hidden = true;
  $('results').hidden = true;
  $('quick').hidden = false;
}

async function choose(place) {
  const slot = choosing;
  const body = {latitude: place.latitude, longitude: place.longitude, place_name: place.place_name || '', name: place.name || '', detail: place.detail || ''};
  choosing = null;
  if (await act(slot ? '/api/save' : '/api/destination', slot ? {...body, slot} : body)) {
    closeSearch();
    window.scrollTo(0, 0);
  } else {
    choosing = slot;
  }
}

async function search(live) {
  const query = $('query').value.trim();
  const mine = ++search.latest;
  if (query.length < 2) { $('results').hidden = true; $('quick').hidden = false; return; }
  try {
    const {places} = await call('/api/search', {query, live});
    if (mine !== search.latest) return;  // the text changed since
    $('results').replaceChildren(...places.map((place) => item(place)));
    $('results').hidden = !places.length;
    $('quick').hidden = places.length > 0;
    showError(places.length || live ? '' : 'לא נמצא. נסה להוסיף עיר, או הדבק קישור מ-Waze או מ-Google Maps.');
  } catch (e) { if (mine === search.latest) showError(e.message); }
}
search.latest = 0;

let typing;
$('query').addEventListener('input', () => {
  $('empty').hidden = !$('query').value;
  clearTimeout(typing);
  typing = setTimeout(() => search(true), 350);
});
$('search-form').addEventListener('submit', (event) => { event.preventDefault(); clearTimeout(typing); $('query').blur(); search(false); });
$('empty').addEventListener('click', () => { clearTimeout(typing); closeSearch(); showError(''); $('query').focus(); });
$('stop-choosing').addEventListener('click', () => { choosing = null; closeSearch(); if (last) render(last); });
$('edit').addEventListener('click', () => { editing = !editing; if (last) render(last); });
$('clear').addEventListener('click', () => act('/api/clear', {}));
$('token-form').addEventListener('submit', async (event) => {
  event.preventDefault();
  if ($('token').value.trim() && await act('/api/token', {token: $('token').value})) $('token').value = '';
});
document.addEventListener('visibilitychange', refresh);

const UPDATER = {'checking...': 'בודק…', 'downloading...': 'מוריד… זה יכול לקחת כמה דקות.', 'finalizing update...': 'מכין את העדכון…'};
let updating = null;  // the state of the updates, null while unknown
let waiting = 0;  // until when a press waits for the updater to answer it

function renderUpdates(state) {
  updating = state;
  $('pair-form').hidden = $('pair-help').hidden = state.paired;
  $('update').hidden = !state.paired;
  if (!state.paired) return;
  const busy = state.updater !== 'idle';
  if (busy) waiting = 0;
  $('update-version').textContent = [state.branch, state.commit].filter(Boolean).join(' ');
  $('update-status').textContent = !state.parked ? 'אפשר לעדכן רק כשהרכב כבוי.' : busy ? (UPDATER[state.updater] || state.updater) :
    state.ready ? `מוכן להתקנה: ${state.readyVersion}` : state.failed ? 'הבדיקה נכשלה. בדוק שהמכשיר מחובר לאינטרנט.' :
    state.newer ? 'יש גרסה חדשה.' : 'אין גרסה חדשה.';
  $('update-button').textContent = state.ready ? 'התקן והפעל מחדש' : state.newer ? 'הורד' : 'בדוק עדכון';
  $('update-button').disabled = !state.parked || busy || Date.now() < waiting;
}

async function refreshUpdates() {
  if (document.hidden || !$('updates').open) return;
  try { renderUpdates(await call('/api/update')); } catch (e) { /* refresh() shows that the device is away */ }
}

$('updates').addEventListener('toggle', refreshUpdates);
$('pair-form').addEventListener('submit', async (event) => {
  event.preventDefault();
  try {
    renderUpdates(await call('/api/pair', {code: $('code').value}));
    showError('');
  } catch (e) { showError(e.message); }
  $('code').value = '';
});
$('update-button').addEventListener('click', async () => {
  const action = updating.ready ? 'install' : updating.newer ? 'download' : 'check';
  if (action === 'install' && !confirm('להתקין ולהפעיל את המכשיר מחדש? זה לוקח כמה דקות. אל תנתק אותו מהחשמל.')) return;
  waiting = Date.now() + 10000;
  $('update-button').disabled = true;
  try {
    renderUpdates(await call(`/api/update/${action}`, {}));
    showError('');
    if (action === 'install') $('update-status').textContent = 'המכשיר מופעל מחדש…';
  } catch (e) { waiting = 0; showError(e.message); }
});
setInterval(refreshUpdates, 2000);

function renderReports(state) {
  $('reports-form').hidden = !state.paired;
  $('reports-remove-row').hidden = !state.paired || !state.host;
  $('reports-state').textContent = !state.paired ? 'קודם חבר את הדפדפן, ב"עדכון תוכנה" למעלה.' : !state.host ? 'לא נשמרה כתובת.' :
    `נשמרה כתובת (${state.host}). ` + (!state.enabled ? 'המתג Road Reports כבוי במכשיר.' : !state.live ? 'יפעל בנסיעה.' :
    state.live.connected ? `מחובר, ${state.live.reports} דיווחים באזור.` : 'אין תשובה מהכתובת.');
}

async function refreshReports() {
  if (document.hidden || !$('reports').open) return;
  try { renderReports(await call('/api/reports')); } catch (e) { /* refresh() shows that the device is away */ }
}

async function saveReports(address) {
  try {
    renderReports(await call('/api/reports', {address}));
    $('reports-address').value = '';
    showError('');
  } catch (e) { showError(e.message); }
}

$('reports').addEventListener('toggle', refreshReports);
$('reports-form').addEventListener('submit', (event) => {
  event.preventDefault();
  if ($('reports-address').value.trim()) saveReports($('reports-address').value);
});
$('reports-remove').addEventListener('click', () => saveReports(''));
setInterval(refreshReports, 2000);

const ALERTS = {redLightAhead: 'רמזור אדום', stopLineAhead: 'קו עצירה', speedCameraAhead: 'מצלמת מהירות', policeAhead: 'משטרה',
  accidentAhead: 'תאונה', hazardAhead: 'מפגע', roadClosedAhead: 'כביש סגור'};
function summaryLines(s) {
  const alerts = Object.entries(s.alerts).map(([name, count]) => `${ALERTS[name] || name} ${count}`).join(', ');
  return [`${s.km} ק"מ, ${s.minutes} דק' נסיעה${s.version ? ' · גרסה ' + s.version : ''}`,
    `המערכת היגתה ${s.steering}% מהנסיעה, ושלטה במהירות ${s.speed}%`,
    `התערבת: בלם ${s.brake}, גז ${s.gas} · ההיגוי התנתק ${s.steeringLost} · בלימות חזקות של המערכת ${s.hardBrake}`,
    `מסלול פעיל ${s.route}% · התראות: ${alerts || 'לא היו'}`];
}
async function showSummary(route, button, box) {
  button.disabled = true;
  box.hidden = false;
  try {
    for (;;) {
      const answer = await call(`/api/drives/${route}/summary`);
      if (answer.summary) {
        box.replaceChildren(...summaryLines(answer.summary).map((line) => Object.assign(document.createElement('div'), {textContent: line})));
        break;
      }
      box.textContent = answer.busy ? 'מחשב סיכום של נסיעה אחרת, ממתין...' : `מחשב... ${answer.progress} מתוך ${answer.of} דקות`;
      await new Promise((resolve) => setTimeout(resolve, 1500));
    }
  } catch (e) {
    box.textContent = ERRORS[e.message] || e.message;
  }
  button.disabled = false;
}

$('drives').addEventListener('toggle', async () => {
  if (!$('drives').open) return;
  try {
    const {drives} = await call('/api/drives');
    $('drives-error').textContent = drives.length ? '' : 'אין הקלטות במכשיר.';
    $('drive-list').replaceChildren(...drives.map((drive) => {
      const row = document.createElement('li'), text = document.createElement('span'), link = document.createElement('a');
      const when = new Date(drive.time * 1000).toLocaleString('he-IL', {day: 'numeric', month: 'numeric', hour: '2-digit', minute: '2-digit'});
      text.textContent = `${when} · ${drive.minutes.length} דק' · ${Math.max(1, Math.round(drive.size / 1e6))} מ"ב`;
      link.textContent = 'הורד';
      link.href = `/api/drives/${drive.route}.tar`;
      link.download = '';
      const more = document.createElement('button'), summary = document.createElement('div');
      more.textContent = 'סיכום';
      summary.className = 'summary muted';
      summary.hidden = true;
      more.addEventListener('click', () => showSummary(drive.route, more, summary));
      row.append(text, more, link, summary);
      return row;
    }));
  } catch (e) {
    $('drive-list').replaceChildren();
    $('drives-error').textContent = ERRORS[e.message] || e.message;
  }
});

refresh();
setInterval(refresh, 2000);
</script>
</body>
</html>
"""


def page(errors: dict[str, str]) -> str:
  """The page, with what to show in Hebrew for the server's error messages."""
  return TEMPLATE.replace('__ERRORS__', json.dumps(errors, ensure_ascii=False).replace('<', '\\u003c'))
