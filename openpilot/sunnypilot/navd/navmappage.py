"""
Copyright (c) 2021-, Haibin Wen, sunnypilot, and a number of other contributors.

This file is part of sunnypilot and is licensed under the MIT License.
See the LICENSE.md file in the root directory for more details.

navweb's map page, in Hebrew, for a phone or the car's own browser: the car on a map that follows it, the route, the next turn,
the speed cameras and what other drivers report. Everything it shows goes in as text, never as HTML.
"""
from openpilot.sunnypilot.navd.navmap import LIBRARY

TEMPLATE = """<!doctype html>
<html lang="he" dir="rtl">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover">
<meta name="theme-color" content="#0b1014">
<title>מפה comma</title>
<link rel="stylesheet" href="__LIBRARY__maplibre-gl.css">
<style>
  :root { color-scheme: dark; --bg: #0b1014; --card: rgba(16, 23, 29, .97); --line: #2a3640; --text: #eef3f6; --muted: #9cabb7; --accent: #5dcaa5; }
  * { box-sizing: border-box; -webkit-tap-highlight-color: transparent; }
  [hidden] { display: none !important; }
  html, body { height: 100%; margin: 0; overflow: hidden; }
  body { background: var(--bg); color: var(--text); font: 17px/1.35 -apple-system, system-ui, Roboto, sans-serif; }
  #map { position: fixed; inset: 0; }
  .panel { position: fixed; z-index: 2; background: var(--card); border: 1px solid var(--line); border-radius: 16px; }
  #card { top: 12px; inset-inline-start: 12px; width: min(460px, calc(100vw - 24px)); padding: 14px 16px; display: grid; gap: 8px; }
  #turn { display: flex; gap: 14px; align-items: center; }
  #arrow { flex: none; width: 58px; height: 58px; color: var(--accent); }
  #arrow path { fill: none; stroke: currentColor; stroke-width: 5; stroke-linecap: round; stroke-linejoin: round; }
  #distance { font-size: 32px; font-weight: 700; line-height: 1.1; }
  #street { font-size: 19px; overflow-wrap: anywhere; }
  #trip { color: var(--muted); font-size: 16px; }
  #place { font-size: 16px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  #notice { bottom: 84px; inset-inline: 12px; margin: 0 auto; width: fit-content; max-width: calc(100vw - 24px); padding: 10px 14px;
            background: #3a2f12; border-color: #5c4a1a; color: #ffe6a8; }
  #notice a { color: inherit; }
  #buttons { position: fixed; z-index: 2; bottom: 14px; inset-inline-start: 12px; display: flex; gap: 10px; }
  #buttons button, #buttons a { font: inherit; color: var(--text); background: var(--card); border: 1px solid var(--line); border-radius: 14px;
                                min-height: 56px; min-width: 56px; padding: 0 18px; display: flex; align-items: center; justify-content: center;
                                text-decoration: none; cursor: pointer; }
  #buttons #center { background: var(--accent); color: #04140a; border-color: var(--accent); font-weight: 600; }
  :focus-visible { outline: 2px solid var(--accent); outline-offset: 2px; }
  #legend { bottom: 14px; inset-inline-end: 12px; padding: 8px 12px; display: flex; flex-wrap: wrap; gap: 4px 14px; font-size: 14px;
            max-width: calc(100vw - 260px); }
  #legend span { display: flex; align-items: center; gap: 6px; white-space: nowrap; }
  #legend i { width: 12px; height: 12px; border-radius: 50%; border: 2px solid #fff; }
  .car { width: 40px; height: 40px; filter: drop-shadow(0 1px 3px rgba(0, 0, 0, .7)); }
  .car::before { content: ''; position: absolute; inset: 0; background: #fff; clip-path: polygon(50% 0, 92% 100%, 50% 80%, 8% 100%); }
  .car::after { content: ''; position: absolute; inset: 0; background: #1f8f6b; clip-path: polygon(50% 14%, 82% 91%, 50% 72%, 18% 91%); }
  .car.parked::before { clip-path: circle(34%); }
  .car.parked::after { clip-path: circle(24%); }
  .maplibregl-popup-content { direction: rtl; color: #10171d; font: 16px/1.3 -apple-system, system-ui, Roboto, sans-serif; padding: 10px 14px; }
  .maplibregl-ctrl-bottom-right { bottom: 58px; }
  @media (max-width: 560px) {
    .maplibregl-ctrl-bottom-right { bottom: 124px; }
    #legend { bottom: 80px; max-width: calc(100vw - 24px); }
    #notice { bottom: 140px; }
  }
</style>
</head>
<body>
<div id="map" dir="ltr"></div>
<section class="panel" id="card" hidden>
  <div id="turn" hidden>
    <svg id="arrow" viewBox="0 0 48 48" aria-hidden="true"><path id="arrow-path"></path></svg>
    <div><div id="distance"></div><div id="street" dir="auto"></div></div>
  </div>
  <div id="trip"></div>
  <div id="place" dir="auto"></div>
</section>
<div class="panel" id="notice" role="status" hidden></div>
<div class="panel" id="legend" hidden></div>
<nav id="buttons">
  <button id="center" hidden>מרכז</button>
  <a href="/">יעדים</a>
  <button id="theme" aria-label="מפה בהירה או כהה">◐</button>
</nav>
<script>
const $ = (id) => document.getElementById(id);
const STYLES = {dark: 'https://tiles.openfreemap.org/styles/fiord', light: 'https://tiles.openfreemap.org/styles/liberty'};
const KINDS = {1: ['משטרה', '#b79cff'], 2: ['תאונה', '#ff5a5f'], 3: ['מפגע', '#ff9d2e'], 4: ['כביש חסום', '#b0bcc6']};
const CAMERA = ['מצלמת מהירות', '#ffd23f'];
const ARROWS = {
  straight: 'M24 42V8M12 20 24 8l12 12',
  turn: 'M14 42V24a6 6 0 0 1 6-6h18M28 8l10 10-10 10',
  slight: 'M16 42V28l18-18M20 10h14v14',
  uturn: 'M34 42V18a10 10 0 0 0-20 0v14M6 24l8 8 8-8',
  roundabout: 'M24 44V30M15 21a9 9 0 1 0 18 0a9 9 0 1 0-18 0M31 13l7-7M30 6h8v8',
  arrive: 'M24 6a14 14 0 0 1 14 14c0 10-14 22-14 22S10 30 10 20A14 14 0 0 1 24 6zM19 20a5 5 0 1 0 10 0a5 5 0 1 0-10 0',
};
const FOLLOW_ZOOM = [[8, 16.6], [17, 16], [28, 15.2], [40, 14.4]];  // m/s: zoom
const line = (coordinates) => ({type: 'Feature', properties: {}, geometry: {type: 'LineString', coordinates}});
const points = (features) => ({type: 'FeatureCollection', features});
const point = (longitude, latitude, properties) => ({type: 'Feature', properties, geometry: {type: 'Point', coordinates: [longitude, latitude]}});

let gl = null, map = null, car = null, flag = null, flagAt = '';
let state = null, busy = false, failures = 0, mapFailed = false;
let routeId = -1, reportsId = -1, camerasLoaded = false;
let following = true, from = null, to = null, shown = null, started = 0, settled = false, zoom = 15;
let theme = new Date().getHours() >= 6 && new Date().getHours() < 18 ? 'light' : 'dark';  // the button changes it until the page is reloaded
const layers = {route: line([]), cameras: points([]), reports: points([])};

function far(meters, metric) {
  if (!metric) {
    const feet = meters * 3.28084;
    return feet < 1000 ? `${Math.round(feet / 50) * 50} רגל` : `${(feet / 5280).toFixed(feet < 52800 ? 1 : 0)} מייל`;
  }
  if (meters < 1000) return `${Math.max(Math.round(meters / 10) * 10, 10)} מ׳`;
  return `${(meters / 1000).toFixed(meters < 10000 ? 1 : 0)} ק״מ`;
}

function long(seconds) {
  const minutes = Math.max(Math.round(seconds / 60), 1);
  return minutes < 60 ? `${minutes} דק׳` : `${Math.floor(minutes / 60)}:${String(minutes % 60).padStart(2, '0')} שע׳`;
}

function arrow(type, modifier) {
  const left = modifier.includes('left') || modifier === 'uturn';
  const name = type === 'arrive' ? 'arrive' : type.includes('roundabout') || type === 'rotary' ? 'roundabout' : modifier === 'uturn' ? 'uturn' :
               modifier.includes('slight') ? 'slight' : modifier.includes('left') || modifier.includes('right') ? 'turn' : 'straight';
  $('arrow-path').setAttribute('d', ARROWS[name]);
  // the shapes are drawn to the right, and a U-turn to the left as it is driven here
  $('arrow').style.transform = left && name !== 'uturn' && name !== 'arrive' ? 'scaleX(-1)' : '';
}

function render() {
  const s = state, i = s.instruction;
  $('card').hidden = !s.destination;
  if (s.destination) {
    const turn = i && i.type;
    $('turn').hidden = !turn;
    if (turn) {
      arrow(i.type, i.modifier || '');
      $('distance').textContent = far(i.distance, s.isMetric);
      $('street').textContent = i.text;
    }
    const arrival = i && new Date(Date.now() + i.timeRemaining * 1000);
    $('trip').textContent = !i ? 'ממתין למסלול' :
      `הגעה ${arrival.getHours()}:${String(arrival.getMinutes()).padStart(2, '0')} · ${long(i.timeRemaining)} · ${far(i.distanceRemaining, s.isMetric)}`;
    $('place').textContent = s.destination.name;
  }
  notice(mapFailed ? 'המפה לא נטענה בדפדפן הזה. הפנייה הבאה וזמן ההגעה מוצגים למעלה.' : !s.position ? 'אין עדיין מיקום מה-GPS.' : '');
}

function notice(text, link) {
  const box = $('notice');
  box.textContent = text;
  if (link) {
    const a = document.createElement('a');
    a.href = '/';
    a.textContent = link;
    box.append(' ', a);
  }
  box.hidden = !text;
}

function legend() {
  const kinds = new Set(layers.reports.features.map((f) => f.properties.kind));
  const items = [...(camerasLoaded ? [CAMERA] : []), ...Object.keys(KINDS).filter((k) => kinds.has(Number(k))).map((k) => KINDS[k])];
  const box = $('legend');
  box.replaceChildren(...items.map(([name, color]) => {
    const item = document.createElement('span'), dot = document.createElement('i');
    dot.style.background = color;
    item.append(dot, name);
    return item;
  }));
  box.hidden = !items.length || !map;
}

function setData(name, data) {
  layers[name] = data;
  const source = map && map.getSource(name);
  if (source) source.setData(data);
}

async function load(path) {
  const response = await fetch(path);
  if (!response.ok) throw new Error(path);
  return response.json();
}

async function poll() {
  if (busy || document.hidden) return;
  busy = true;
  try {
    const next = await load('/api/map');
    failures = 0;
    if (!next.paired) {
      notice('הדפדפן הזה עוד לא מחובר למכשיר. מזינים את הקוד פעם אחת, ב"עדכון תוכנה":', 'לדף היעדים');
      $('card').hidden = true;
      return;
    }
    state = next;
    render();
    if (state.position) moveTo(state.position);
    place(state.destination);
    if (state.route !== routeId) {
      const route = state.route ? await load('/api/map/route') : {coordinates: []};
      routeId = state.route;
      setData('route', line(route.coordinates || []));
    }
    if (state.reports !== reportsId) {
      const found = state.reports ? await load('/api/map/reports') : {reports: []};
      reportsId = state.reports;
      setData('reports', points((found.reports || []).map(([latitude, longitude, kind, age]) => point(longitude, latitude, {kind, age}))));
      legend();
    }
    if (!camerasLoaded) {
      const found = await load('/api/map/cameras');
      if (found.cameras) {
        camerasLoaded = true;
        setData('cameras', points(found.cameras.map(([latitude, longitude, , limit]) => point(longitude, latitude, {limit}))));
        legend();
      }
    }
  } catch (e) {
    if (++failures >= 3) notice('אין קשר למכשיר. בדוק שהדפדפן והמכשיר באותה רשת.');
  } finally {
    busy = false;
  }
}

// the car moves to each new fix over the second until the next one, and the map with it
function moveTo(position) {
  const jumped = !shown || Math.abs(position.latitude - shown.latitude) + Math.abs(position.longitude - shown.longitude) > 0.01;
  const bearing = position.live && position.speed > 1.5 ? position.bearing : shown ? shown.bearing : 0;
  to = {latitude: position.latitude, longitude: position.longitude, bearing, speed: position.live ? position.speed : 0, live: position.live};
  from = jumped ? to : shown;
  started = performance.now();
  settled = false;
  if (jumped && map) zoom = followZoom(to.speed);
}

function followZoom(speed) {
  for (const [limit, level] of FOLLOW_ZOOM) if (speed < limit) return level;
  return 13.8;
}

function frame(now) {
  requestAnimationFrame(frame);
  if (!map || !to || settled) return;
  const k = Math.min((now - started) / 1000, 1);
  const turn = ((to.bearing - from.bearing + 540) % 360) - 180;
  shown = {latitude: from.latitude + (to.latitude - from.latitude) * k, longitude: from.longitude + (to.longitude - from.longitude) * k,
           bearing: from.bearing + turn * k};
  if (!car) {
    const element = document.createElement('div');
    element.className = 'car';
    car = new gl.Marker({element, rotationAlignment: 'map', pitchAlignment: 'map'}).setLngLat([shown.longitude, shown.latitude]).addTo(map);
  }
  car.getElement().classList.toggle('parked', !to.live);
  car.setLngLat([shown.longitude, shown.latitude]).setRotation(to.live ? shown.bearing : 0);
  if (following) {
    zoom += (followZoom(to.speed) - zoom) * 0.03;
    map.jumpTo({center: [shown.longitude, shown.latitude], bearing: to.live ? shown.bearing : 0, pitch: to.live ? 50 : 0, zoom,
                padding: {top: to.live ? Math.round(innerHeight * 0.35) : 0, bottom: 0, left: 0, right: 0}});
  }
  settled = k >= 1 && Math.abs(followZoom(to.speed) - zoom) < 0.01;
}

function place(destination) {
  const at = destination ? `${destination.longitude},${destination.latitude}` : '';
  if (!map || at === flagAt) return;
  flagAt = at;
  if (flag) flag.remove();
  flag = destination ? new gl.Marker({color: '#ff5a5f'}).setLngLat([destination.longitude, destination.latitude]).addTo(map) : null;
}

function follow(on) {
  following = on;
  settled = false;
  $('center').hidden = on;
}

async function style() {
  const found = await (await fetch(STYLES[theme])).json();
  found.layers = found.layers.filter((layer) => layer.type !== 'fill-extrusion');  // flat: tall buildings hide the road, and cost the most to draw
  for (const layer of found.layers) {  // the names in Hebrew where the map has them, else as they are written locally
    const field = layer.layout && layer.layout['text-field'];
    if (field && JSON.stringify(field).includes('name:latin')) layer.layout['text-field'] = ['coalesce', ['get', 'name:he'], ['get', 'name']];
  }
  return found;
}

function addLayers() {
  if (map.getSource('route')) return;
  // the route goes over every road and bridge, and under the buildings and the names
  const all = map.getStyle().layers;
  const roads = all.map((layer) => layer.type === 'line' && layer['source-layer'] === 'transportation').lastIndexOf(true);
  const next = all[roads + 1] || all.find((layer) => layer.type === 'symbol');
  const below = roads >= 0 && next ? next.id : undefined;
  const wide = (small, large) => ['interpolate', ['linear'], ['zoom'], 8, small, 16, large];
  for (const name of Object.keys(layers)) map.addSource(name, {type: 'geojson', data: layers[name]});
  const round = {'line-join': 'round', 'line-cap': 'round'};
  map.addLayer({id: 'route-edge', type: 'line', source: 'route', layout: round, paint: {'line-color': '#0a3a66', 'line-width': wide(5, 14)}}, below);
  map.addLayer({id: 'route', type: 'line', source: 'route', layout: round, paint: {'line-color': '#3d9bff', 'line-width': wide(3, 9)}}, below);
  const ring = {'circle-stroke-width': 2, 'circle-stroke-color': '#fff'};
  map.addLayer({id: 'reports', type: 'circle', source: 'reports', paint: {...ring, 'circle-radius': wide(4, 10),
    'circle-color': ['match', ['get', 'kind'], 1, KINDS[1][1], 2, KINDS[2][1], 3, KINDS[3][1], KINDS[4][1]]}});
  map.addLayer({id: 'cameras', type: 'circle', source: 'cameras', paint: {...ring, 'circle-radius': wide(4, 13), 'circle-color': CAMERA[1]}});
  map.addLayer({id: 'camera-limits', type: 'symbol', source: 'cameras', minzoom: 13, paint: {'text-color': '#10171d'},
    layout: {'text-field': ['to-string', ['get', 'limit']], 'text-size': 12, 'text-font': ['Noto Sans Bold'], 'text-allow-overlap': true}});
}

function describe(event) {
  const found = map.queryRenderedFeatures([[event.point.x - 14, event.point.y - 14], [event.point.x + 14, event.point.y + 14]],
                                          {layers: ['cameras', 'reports']})[0];
  if (!found) return;
  const p = found.properties;
  const text = found.layer.id === 'cameras' ? `${CAMERA[0]} · ${p.limit} קמ״ש` : `${KINDS[p.kind][0]} · דווח לפני ${long(p.age)}`;
  const popup = new gl.Popup({closeButton: false, maxWidth: '260px'}).setLngLat(found.geometry.coordinates).setText(text).addTo(map);
  setTimeout(() => popup.remove(), 6000);
}

async function start() {
  try {
    gl = await import('__LIBRARY__maplibre-gl.mjs');
    const first = state && state.position;
    map = new gl.Map({container: 'map', style: await style(), center: first ? [first.longitude, first.latitude] : [34.85, 32.05],
                      zoom: first ? zoom : 8, attributionControl: {compact: true}, maxPitch: 60});
    map.on('style.load', addLayers);
    map.on('movestart', (event) => { if (event.originalEvent) follow(false); });
    map.on('click', describe);
    map.on('error', () => {});  // a tile that didn't load: the map keeps what it has
    settled = false;
    if (state) place(state.destination);
    legend();
  } catch (e) {
    map = null;
    mapFailed = true;
    if (state) render();
    else notice('המפה לא נטענה בדפדפן הזה.');
  }
}

$('center').addEventListener('click', () => follow(true));
$('theme').addEventListener('click', async () => {
  theme = theme === 'dark' ? 'light' : 'dark';
  try { if (map) map.setStyle(await style(), {diff: false}); } catch (e) { /* offline: the map stays as it is */ }
});
document.addEventListener('visibilitychange', poll);
poll().then(start);
setInterval(poll, 1000);
requestAnimationFrame(frame);
</script>
</body>
</html>
"""

MAP_PAGE = TEMPLATE.replace('__LIBRARY__', LIBRARY)
