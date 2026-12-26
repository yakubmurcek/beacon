// Power: the PC's CPU + GPU watts (wall power estimated) and the Shelly plugs, priced by the hour.
// The data is hal-power's on the home server (the plugs are on the home LAN); the hub passes it through as /api/power.
import { api, clock, date, dayName, dayShort, isoDay, keepFresh, num, snap } from './shared.js';

const $ = (id) => document.getElementById(id);
let hours = 24;
let last = null;
let painted = '';  // the JSON last drawn: the same data again leaves the charts alone
const fmt = (n, d = 1) => num(n, d);  // kWh and Kč, in the page's language
const kc = (n) => fmt(n, n < 10 ? 2 : 0) + ' Kč';
const el = (tag, attrs, text) => {
  const e = document.createElementNS('http://www.w3.org/2000/svg', tag);
  for (const k in attrs) e.setAttribute(k, attrs[k]);
  if (text != null) e.textContent = text;
  return e;
};
const localDay = (ms) => isoDay(new Date(ms));
// Windows names a program by its file; these are what he knows them as
/** @type {Record<string, string>} */
const APP_NAMES = {
  'PC idle (always on)': 'Just being on', RobloxStudioBeta: 'Roblox Studio', UnrealEditor: 'Unreal Editor', LiveCodingConsole: 'Unreal live coding',
  PrecisionX_x64: 'EVGA Precision', MsMpEng: 'Windows Defender', System: 'Windows', dwm: 'Windows desktop', explorer: 'Windows Explorer',
  svchost: 'Windows services', WmiPrvSE: 'Windows monitoring', SearchIndexer: 'Windows search', pythonw: 'Python in the background', python: 'Python scripts',
  vmmemWSL: 'Linux on Windows', cl: 'C++ compiler', blender: 'Blender', claude: 'Claude', chrome: 'Chrome', other: 'Everything else',
};
const appName = (/** @type {string} */ a) => APP_NAMES[a] || a;
const SMALL = 0.02;  // an app under 2 % of the whole folds into one line
let allApps = false;

/** The half-price hours as bands behind the watts, on the day view: when a heavy job costs half. */
function cheapBands(svg, t0, t1, x, top, height) {
  const cheap = last?.tariff?.nt_hours || [];
  $('cheapkey').hidden = hours !== 24 || !cheap.length;
  if (hours !== 24) return;
  for (let t = Math.floor(t0 / 3600e3) * 3600e3; t < t1; t += 3600e3) {
    if (!cheap.includes(Number(clock(new Date(t)).slice(0, 2)))) continue;
    const from = x(Math.max(t, t0));
    svg.append(el('rect', { x: from, y: top, width: x(Math.min(t + 3600e3, t1)) - from, height, class: 'cheap' }));
  }
}

function lineChart(svg, series, bucketMin) {
  svg.replaceChildren();
  const W = svg.clientWidth || 900, H = W < 520 ? 200 : 260, L = 48, B = 22, T = 10;
  svg.setAttribute('viewBox', `0 0 ${W} ${H}`); svg.style.height = H + 'px';
  if (!series.length) { svg.append(el('text', { x: W / 2, y: H / 2, 'text-anchor': 'middle' }, 'No data yet')); return; }
  const ts = series.map((p) => +new Date(p.t));
  const t1 = Date.now(), t0 = t1 - hours * 3600e3;
  const ymax = Math.max(50, ...series.map((p) => p.wall)) * 1.1;
  const x = (t) => L + (t - t0) / (t1 - t0) * (W - L - 4), y = (v) => T + (1 - v / ymax) * (H - T - B);
  cheapBands(svg, t0, t1, x, T, H - T - B);
  for (let v = 0; v <= ymax; v += ymax > 300 ? 100 : ymax > 150 ? 50 : 25) {
    svg.append(el('line', { x1: L, x2: W, y1: y(v), y2: y(v), stroke: 'var(--line)' }));
    svg.append(el('text', { x: L - 6, y: y(v) + 4, 'text-anchor': 'end' }, v + ' W'));
  }
  const ticks = W < 520 ? 3 : hours <= 168 && hours > 24 ? 7 : 6;
  for (let i = 0; i <= ticks; i++) {
    const t = t0 + (t1 - t0) * i / ticks, d = new Date(t);
    const lab = hours <= 24 ? clock(d) : date(d, { day: 'numeric', month: 'numeric' });
    svg.append(el('text', { x: x(t), y: H - 6, 'text-anchor': i === 0 ? 'start' : i === ticks ? 'end' : 'middle' }, lab));
  }
  const gap = bucketMin * 60e3 * 2.5;  // break the line where the box was off
  for (const [key, color, width] of [['gpu', 'var(--gpu)', 1.5], ['cpu', 'var(--cpu)', 1.5], ['wall', 'var(--wall)', 2.2]]) {
    let d = '';
    series.forEach((p, i) => { d += (i && ts[i] - ts[i - 1] < gap ? 'L' : 'M') + x(ts[i]).toFixed(1) + ' ' + y(p[key]).toFixed(1); });
    svg.append(el('path', { d, fill: 'none', stroke: color, 'stroke-width': width, 'stroke-linejoin': 'round', 'vector-effect': 'non-scaling-stroke' }));
  }
}

/** Every calendar day from the first to the last: a day the PC never ran is a gap, not a missing bar.
 * @param {any[]} daily */
function everyDay(daily) {
  const by = new Map(daily.map((d) => [d.day, d])), out = [];
  for (let d = new Date(`${daily[0].day}T12:00:00Z`), end = daily[daily.length - 1].day; d.toISOString().slice(0, 10) <= end; d.setUTCDate(d.getUTCDate() + 1)) {
    const day = d.toISOString().slice(0, 10);
    out.push(by.get(day) || { day, czk: 0, kwh: 0, minutes: 0 });
  }
  return out;
}

function dayBars(svg, daily) {
  svg.replaceChildren();
  const W = svg.clientWidth || 900, H = 190, B = 36, T = 20;
  svg.setAttribute('viewBox', `0 0 ${W} ${H}`); svg.style.height = H + 'px';
  if (!daily.length) { svg.append(el('text', { x: W / 2, y: H / 2, 'text-anchor': 'middle' }, 'No data yet')); return; }
  daily = everyDay(daily).slice(-Math.max(7, Math.floor(W / 48)));  // bars at least ~48 px wide
  const n = Math.max(daily.length, 7), bw = W / n, max = Math.max(...daily.map((d) => d.czk)) * 1.15 || 1;
  daily.forEach((d, i) => {
    const day = i === daily.length - 1 && d.day === localDay(Date.now()) ? 'today' : dayName(d.day);
    svg.append(el('text', { x: i * bw + bw / 2, y: H - 20, 'text-anchor': 'middle' }, day));
    // the month is written once, where it starts
    svg.append(el('text', { x: i * bw + bw / 2, y: H - 5, 'text-anchor': 'middle' }, i === 0 || d.day.endsWith('-01') ? dayShort(d.day) : date(d.day, { day: 'numeric' })));
    if (!d.minutes) {
      svg.append(el('text', { x: i * bw + bw / 2, y: H - B - 5, 'text-anchor': 'middle' }, 'no data'));
      return;
    }
    const h = d.czk / max * (H - T - B), cx = i * bw + bw / 2;
    const r = el('rect', { x: i * bw + bw * .16, y: H - B - h, width: bw * .68, height: h, rx: 6, fill: 'var(--wall)', opacity: d.minutes < 1380 ? .45 : 1 });
    r.append(el('title', {}, `${fmt(d.kwh, 2)} kWh · ${kc(d.czk)}${d.minutes < 1380 ? ` · ${fmt(d.minutes / 60, 1)} h logged` : ''}`));
    svg.append(r);
    svg.append(el('text', { x: cx, y: H - B - h - 5, 'text-anchor': 'middle', class: 'val' }, fmt(d.czk, 0) + ' Kč'));
  });
}

function ranges(h) {  // "0–5, 15–18" from [0,1,2,3,4,15,16,17]
  const out = [];
  for (const x of h) { const r = out[out.length - 1]; if (r && r[1] === x) r[1] = x + 1; else out.push([x, x + 1]); }
  return out.map(([a, b]) => `${a}–${b}`).join(', ');
}

function td(text, cls) { const c = document.createElement('td'); c.textContent = text; if (cls) c.className = cls; return c; }
// a table never stands as a bare header: one row says why it has nothing
function emptyRow(text, cols) { const tr = document.createElement('tr'); const c = td(text, 'empty'); c.colSpan = cols; tr.append(c); return tr; }

/** @param {number} min */
const agoWords = (min) => `${min < 120 ? Math.round(min) + ' min' : Math.round(min / 60) + ' h'} ago`;

function plugTable(j) {
  const today = localDay(Date.now()), ym = today.slice(0, 7), wk = localDay(Date.now() - 6 * 864e5);
  const sum = (ds, f) => ds.reduce((a, d) => a + f(d), 0);
  const tot = { now: 0, d: 0, w: 0, m: 0, mk: 0, mn: 0 };
  const rows = j.plugs.map((p) => {
    const age = (Date.now() - new Date(p.t).getTime()) / 60e3;
    const d = sum(p.daily.filter((x) => x.day === today), (x) => x.czk);
    const w = sum(p.daily.filter((x) => x.day >= wk), (x) => x.czk);
    const mo = p.daily.filter((x) => x.day.startsWith(ym));
    const m = sum(mo, (x) => x.czk), mk = sum(mo, (x) => x.vt_kwh + x.nt_kwh), mn = sum(mo, (x) => x.nt_kwh);
    Object.assign(tot, { now: tot.now + (age < 15 ? p.now_w : 0), d: tot.d + d, w: tot.w + w, m: tot.m + m, mk: tot.mk + mk, mn: tot.mn + mn });
    const now = age < 15 ? fmt(p.now_w, 0) + ' W' : `off · ${agoWords(age)}`;
    return { name: /^Plug [0-9a-f]{4}$/i.test(p.name) ? `Unnamed plug (${p.name.slice(5)})` : p.name, cells: [now, kc(d), kc(w), kc(m), fmt(mk, 2)], mn, mk };
  });
  if (rows.length > 1) rows.push({ name: 'All plugs', total: true, cells: [fmt(tot.now, 0) + ' W', kc(tot.d), kc(tot.w), kc(tot.m), fmt(tot.mk, 2)], mn: tot.mn, mk: tot.mk });
  if (!rows.length) {
    return $('plugs').replaceChildren(emptyRow('No plugs found yet. A Shelly plug on the home WiFi shows up within the hour.', 7));
  }
  $('plugs').replaceChildren(...rows.map((r) => {
    const tr = document.createElement('tr'); if (r.total) tr.className = 'total';
    tr.append(td(r.name), ...r.cells.map((v, k) => td(v, k === 4 ? 'kwh' : '')));
    const c = document.createElement('td'), share = r.mk ? r.mn / r.mk : 0;
    const bar = document.createElement('span'); bar.className = 'nt'; bar.style.setProperty('--w', `${Math.round(share * 100)}%`);
    c.append(bar, Math.round(share * 100) + ' %'); tr.append(c);
    return tr;
  }));
}

/** The apps, biggest first; the many that barely draw anything are one line he can open. @param {any} j */
function appTable(j) {
  const all = j.apps.reduce((/** @type {number} */ a, /** @type {any} */ x) => a + x.kwh, 0), top = Math.max(...j.apps.map((/** @type {any} */ a) => a.kwh), 1e-9);
  const big = j.apps.filter((/** @type {any} */ a) => a.kwh >= all * SMALL), small = j.apps.slice(big.length);
  const fold = small.length > 1;
  const rows = (fold && !allApps ? big : j.apps).map((/** @type {any} */ a) => {
    const tr = document.createElement('tr'); if (a.app.startsWith('PC idle')) tr.className = 'idle';
    const h = a.active_min / 60;
    const name = td(appName(a.app)); name.title = a.app;
    const bar = document.createElement('span'); bar.className = 'bar'; bar.style.width = (a.kwh / top * 100) + '%'; name.append(bar);
    tr.append(name, td(kc(a.czk)), td(fmt(a.kwh, 2), 'kwh'), td(fmt(a.avg_w, 0) + ' W'), td(h < 1 ? Math.round(a.active_min) + ' min' : fmt(h, 1) + ' h'));
    return tr;
  });
  $('apps').replaceChildren(...(rows.length ? rows : [emptyRow('No data yet', 5)]));
  const more = $('appsmore');
  more.hidden = !fold;
  more.setAttribute('aria-expanded', String(allApps));
  more.textContent = allApps ? 'Show fewer' : `${small.length} small ones, ${kc(small.reduce((/** @type {number} */ a, /** @type {any} */ x) => a + x.czk, 0))} together`;
}

/** What the watts are made of, and how far the month is: a tile's number with its own small picture. @param {any} j @param {number} asleep minutes since the last reading */
function tilePictures(j, asleep) {
  const part = (/** @type {string} */ c, /** @type {number} */ w) => { const i = document.createElement('i'); i.className = c; i.style.flexGrow = String(Math.max(w, 0)); return i; };
  $('nowsplit').replaceChildren(...(j.now && asleep <= 12 ? [part('cpu', j.now.cpu), part('gpu', j.now.gpu), part('rest', j.now.wall - j.now.cpu - j.now.gpu)] : []));
  $('winmeter').style.setProperty('--w', `${Math.min(100, 100 * j.window.minutes / (hours * 60))}%`);
  const [y, m, d] = localDay(Date.now()).split('-').map(Number);
  $('monthmeter').style.setProperty('--w', `${100 * d / new Date(y, m, 0).getDate()}%`);
}

function render(j) {
  last = j;
  const t = j.tariff;
  $('tariff').textContent = `Prices: day ${fmt(t.vt, 2)} Kč/kWh, night ${fmt(t.nt, 2)} Kč/kWh (${ranges(t.nt_hours)} h), plus about ${fmt(t.fixed_month, 0)} Kč a month in fixed fees whatever you use. Plugs are read every 2 min by the always-on Pi at home, so they keep counting while the PC sleeps. Name a plug in its own web page (Settings → Device name).`;
  const age = j.now ? (Date.now() - new Date(j.now.t).getTime()) / 60e3 : Infinity;
  if (j.now) {
    const off = age > 12;  // the last sample is old: its watts are not what the PC draws now
    $('now').textContent = off ? 'Off' : fmt(j.now.wall, 0) + ' W';
    $('nowparts').textContent = off ? `asleep or off · ${fmt(j.now.wall, 0)} W ${agoWords(age)}` : `CPU ${fmt(j.now.cpu, 0)} W · GPU ${fmt(j.now.gpu, 0)} W`;
  }
  const lab = hours === 24 ? 'Last 24 h' : hours === 168 ? 'Last 7 days' : 'Last 30 days';
  $('winlabel').textContent = lab;
  $('winkwh').textContent = kc(j.window.czk);
  $('winczk').textContent = `${fmt(j.window.kwh, 2)} kWh · ${fmt(j.window.minutes / 60, 1)} h on`;
  const ym = localDay(Date.now()).slice(0, 7);  // days are the hub's local days
  const month = j.daily.filter((d) => d.day.startsWith(ym));
  const mk = month.reduce((a, d) => a + d.kwh, 0), mc = month.reduce((a, d) => a + d.czk, 0), mm = month.reduce((a, d) => a + d.minutes, 0);
  $('month').textContent = fmt(mc, 0) + ' Kč'; $('monthkwh').textContent = fmt(mk, 1) + ' kWh, the PC';
  if (mm > 60) {
    const days = new Date(+ym.slice(0, 4), +ym.slice(5), 0).getDate();
    $('proj').textContent = fmt(mc / mm * 1440 * days, 0) + ' Kč';
    $('projs').textContent = `${fmt(mk / mm * 1440 * days, 0)} kWh if always on`;
    $('projfee').textContent = `+ ${fmt(t.fixed_month, 0)} Kč fixed fees`;
  }
  tilePictures(j, age);
  lineChart($('chart'), j.series, j.window.bucket_min);
  dayBars($('days'), j.daily);
  plugTable(j);
  $('appstitle').textContent = 'What used it · ' + lab.toLowerCase();
  appTable(j);
  $('model').textContent = `The PC's whole watts = (CPU + GPU + ${j.model.base_w} W for the rest) ÷ ${j.model.psu_eff} power-supply efficiency; CPU and GPU are measured. Apps share the power above idle by their CPU time and GPU use. Monitor not included. Updates every 5 min.`;
}

async function load() {
  const asked = hours;  // he may pick another period before this one answers: its numbers belong to its own label only
  try {
    const j = await api('/api/power?hours=' + asked);
    if (asked !== hours) return;
    $('error').hidden = true;
    const s = JSON.stringify(j);
    if (s === painted) return;  // nothing new: no redraw, no blink
    painted = s;
    render(j);
    if (asked === 24) snap.set('power', j);
  } catch {
    if (asked !== hours) return;
    console.warn('power: the meter did not answer');
    // "the last numbers" only when some are on the page; with none, the charts and tables say so instead of standing blank
    $('error').textContent = last ? 'The power meter is not answering. Showing the last numbers.'
      : 'The power meter is not answering. Nothing to show until it does.';
    $('error').hidden = false;
    if (!last) {
      lineChart($('chart'), [], 1); dayBars($('days'), []);
      $('plugs').replaceChildren(emptyRow('No data yet', 7)); $('apps').replaceChildren(emptyRow('No data yet', 5));
    }
  }
}

$('appsmore').onclick = () => { allApps = !allApps; if (last) appTable(last); };
$('seg').onclick = (e) => {
  const b = /** @type {Element} */ (e.target).closest('button'); if (!b) return;
  hours = +b.dataset.h;
  for (const x of $('seg').children) x.classList.toggle('on', x === b);
  void load();
};
let rt;
addEventListener('resize', () => { clearTimeout(rt); rt = setTimeout(() => { if (last) { lineChart($('chart'), last.series, last.window.bucket_min); dayBars($('days'), last.daily); } }, 150); });
// paint the last 24 h snapshot at once, then the fresh data only if it differs
try {
  const kept = snap.get('power');
  if (kept) { render(kept); painted = JSON.stringify(kept); }
} catch { painted = ''; /* one that no longer fits */ }
keepFresh(load, 60e3);
void load();
