// What the hub's pages share (tasks.js, questions.js): elements, time, markdown, the API, toast
// and menu. Loaded first; each page's script builds on these globals. Plain JS, no build.

import { watching } from './load.js';

export { keepFresh, shape, shapeOff } from './load.js';

export const $ = (id) => document.getElementById(id);

// The last data a page showed, kept in this browser, so the next load paints at once and refreshes
// behind it instead of showing an empty page first. Storage can be full or blocked: then no snapshot.
export const snap = {
  get(k) {
    try {
      const v = JSON.parse(localStorage.getItem(SNAP + k));
      ownShown ||= v !== null && ownPage(k);
      return v;
    } catch { return null; }
  },
  set(k, v) { ownShown ||= ownPage(k); snapPut(SNAP + k, JSON.stringify(v)); },
  /** What only his login may read leaves this browser. */
  forget() {
    try { for (const k of Object.keys(localStorage)) if (k.startsWith(SNAP) && OWN.test(k.slice(SNAP.length))) localStorage.removeItem(k); } catch { /* blocked */ }
  },
};
const SNAP = 'hub.snap.', SNAP_AT = 'hub.snapAt';  // SNAP_AT: when each snapshot was last written, by key
// Kept answers the hub gives only to his login (tests/test_shared_js.py fails when one is missing here).
const OWN = /^(beacon-map$|usage-map$|usage$|events(-view)?$|factory$|meetings$|clients$|demos$|today$|logins$|week|project\.|kn\.|buildlog\.|market$|moves\.)/;
const ownPage = (k) => OWN.test(k) && !/^(logins$|usage$|moves\.)/.test(k);  // these are only a part of an open page
let ownShown = false;  // this page shows such an answer
if (document.documentElement.dataset?.own === undefined) snap.forget();  // the hub marks a page his login opened (server.py static_body)

/** A read was refused, his login is gone: the kept answers go, and a page that shows one starts again without it. */
export function signedOut() {
  snap.forget();
  if (ownShown) location.reload();
  ownShown = false;
}
// iPhone Safari keeps ~5 MB a site and every page snapshots: when it is full, the page he has not opened for longest
// gives its place (that page loads from the hub once) and the page in front keeps its instant paint.
function snapPut(key, text) {
  /** @type {Record<string, number>} */
  let at = {};
  try {
    if (localStorage.getItem(key) === text) return;  // nothing new: no write
    at = JSON.parse(localStorage.getItem(SNAP_AT) || '{}');
  } catch { /* blocked, or not ours: the write below says so */ }
  for (let i = 0; i < 12; i++) {
    // Sonar S8475 (NOSONAR below): a fixed hub.snap.* key holding the page's own API JSON; read back only via JSON.parse and drawn with the same escaping as fresh data
    try {
      localStorage.setItem(key, text);  // NOSONAR
      localStorage.setItem(SNAP_AT, JSON.stringify({ ...at, [key]: Date.now() }));
      return;
    } catch { /* full, or blocked */ }
    try {
      const old = Object.keys(localStorage).filter((k) => k !== key && k.startsWith(SNAP)).sort((x, y) => (at[x] || 0) - (at[y] || 0))[0];
      localStorage.removeItem(key);
      if (!old) return;
      localStorage.removeItem(old);
      delete at[old];
    } catch { return; }  // storage blocked: no snapshots at all
  }
}
export function setDecisionsBadge(n) {  // the shell's Decisions count (hub.js keeps it fresh between answers)
  const b = $('hub-decisions-badge');
  if (b) b.textContent = n > 0 ? String(n) : '';
  try { localStorage.setItem('hub.decisionsOpen', String(n)); } catch { /* blocked */ }
}
export const DAY = 86400;

/** Questions Labs answers well, offered where he can ask (Labs, ⌘K) before he has saved views of his own. */
export const ASK_STARTERS = ['What needs me right now?', 'Are my machines OK?', 'How much did my agents do this week?',
  'How are my users and money doing?'];

const SVG_NS = 'http://www.w3.org/2000/svg';

// Build DOM without innerHTML, so text from agents and prompts can never become markup. `svg: true` makes an SVG
// element; `html` is the one way in for markup and only ever gets escaped markdown().
export function h(tag, attrs, ...kids) {
  const el = attrs?.svg ? document.createElementNS(SVG_NS, tag) : document.createElement(tag);
  for (const [k, v] of Object.entries(attrs || {})) {
    if (v == null || v === false || k === 'svg') continue;
    if (k.startsWith('on')) el.addEventListener(k.slice(2), v);
    else if (k === 'html') el.innerHTML = v;
    else el.setAttribute(k, v === true ? '' : v);
  }
  for (const k of kids.flat()) if (k != null && k !== false) el.append(k instanceof Node ? k : String(k));
  return el;
}
/** A picture that does not load shows nothing, never the browser's broken icon. `gone` is what goes with it. @param {any} attrs @param {(img: any) => any} [gone] */
export const picture = (attrs, gone = (img) => img) => h('img', { ...attrs, onerror: (e) => { gone(e.currentTarget).hidden = true; } });

/** An empty state that says what to do: an icon, what is (not) there, and the next move (a link, a button or a line).
 * A bare grey sentence on a blank page reads as broken (his notes: plain text = unfinished).
 * @param {string} icon an emoji  @param {string} text  @param {...any} next */
export function emptyState(icon, text, ...next) {
  return h('div', { class: 'empty-state' }, h('span', { class: 'empty-ic', 'aria-hidden': 'true' }, icon),
    h('p', { class: 'empty-text' }, text), next.length ? h('p', { class: 'empty-next' }, ...next) : null);
}
/** An SVG element: h() in the SVG namespace. */
export const s = (tag, attrs, ...kids) => h(tag, { ...attrs, svg: true }, ...kids);

export const esc = (s) => String(s ?? '').replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));

// Dates, times, numbers and money: every page writes them through these, in English (en-GB) and the hub's time zone
// (settings `timezone`). A timestamp is seconds and shows in the hub's zone; a 'YYYY-MM-DD' day is
// a calendar day and shows as that day wherever the browser is. tests/test_formats.py keeps every
// other module off Intl and toLocale*String.
const locale = () => 'en-GB';
const asDate = (t) => (typeof t === 'number' ? new Date(t * 1000) : t instanceof Date ? t : new Date(`${t}T12:00:00Z`));
/** A date or time in the hub's language: `opts` are Intl.DateTimeFormat options. */
export function date(t, opts) {
  const d = asDate(t);
  if (Number.isNaN(+d)) return String(t);  // not a date after all: show it as written, never break the page
  const zone = typeof t === 'string' ? 'UTC' : window.BEACON.timezone;
  return new Intl.DateTimeFormat(locale(), { timeZone: zone, ...opts }).format(d);
}
/** 14:05 */
export const clock = (t) => date(t, { hour: '2-digit', minute: '2-digit' });
/** 1 Dec (with the year when it is not this one) */
export const dayMonth = (t) => date(t, { day: 'numeric', month: 'short', year: isoDay(asDate(t)).slice(0, 4) === pragueToday().slice(0, 4) ? undefined : 'numeric' });
/** 1 Dec, never the year: axis labels and other tight spots */
export const dayShort = (t) => date(t, { day: 'numeric', month: 'short' });
/** Mon */
export const dayName = (t) => date(t, { weekday: 'short' });
/** Mon 1 Dec (with the year when asked) */
export const dayLong = (t, year) => date(t, { weekday: 'short', day: 'numeric', month: 'short', year: year ? 'numeric' : undefined });
/** 1 Dec, 14:05 */
export const dateTime = (t) => date(t, { day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit' });
/** The calendar day (YYYY-MM-DD, in the hub's zone) a timestamp or Date falls on. */
export function isoDay(t) {
  const d = asDate(t);
  return Number.isNaN(+d) ? String(t) : new Intl.DateTimeFormat('en-CA', { timeZone: window.BEACON.timezone }).format(d);
}
/** 1,234 or 1.5 in English, 1 234 or 1,5 in Czech: at most `max` decimals, at least `min`. */
export const num = (n, max = 0, min = max) => new Intl.NumberFormat(locale(), { minimumFractionDigits: min, maximumFractionDigits: max }).format(n || 0);
/** Dollars, the one way every page writes them: $0, <$0.01, $4.20, $58, $1,234 (cents only under $10;
 *  the US way in both looks, as the bills read). */
export function usd(n) {
  if (!n) return '$0';
  if (n < 0.005) return '<$0.01';
  if (n < 9.995) return '$' + n.toFixed(2);  // $9.99, then $10 (never $10.00)
  return '$' + new Intl.NumberFormat('en-US').format(Math.round(n));
}

/** An amount in a currency of the settings, its sign after it: 1,277 Kč */
export function money(n, currency) {
  const sign = new Intl.NumberFormat('en', { style: 'currency', currency, currencyDisplay: 'narrowSymbol' }).formatToParts(1).find((p) => p.type === 'currency');
  return `${num(n)} ${sign?.value}`;
}

export function pragueToday(offset = 0) {
  // Today in the hub's timezone, then whole calendar days on from it (24 h steps would skip a day at a clock change).
  const d = new Date(isoDay(new Date()) + 'T12:00:00Z');
  d.setUTCDate(d.getUTCDate() + offset);
  return d.toISOString().slice(0, 10);  // YYYY-MM-DD
}

export function ago(ts) {
  const s = Math.max(0, Date.now() / 1000 - ts);
  if (s < 90) return 'just now';
  if (s < 3600) return `${Math.round(s / 60)} min ago`;
  if (s < DAY) return `${Math.round(s / 3600)} h ago`;
  return `${Math.round(s / DAY)} d ago`;
}

// Markdown, the small subset agent runbooks use. Links are cut out of the raw text first and
// every piece is escaped on its own, so nothing in a body (from ClickUp, an agent, a paste) can
// open a tag or leave an attribute; only http(s) URLs become links.
const LINK = /\[([^\]\n]+)\]\((https?:\/\/[^\s()<>"'`\uE000]+)\)|(https?:\/\/[.,;:!?]*[^\s<>"'`().,;:!?*\uE000]+(?:[.,;:!?*]+[^\s<>"'`().,;:!?*\uE000]+)*)/g;

export function styled(text) {  // escaped text -> code, bold, italic
  return text
    .replace(/`([^`]+)`/g, '<code>$1</code>')
    .replace(/\*\*([^*]+)\*\*/g, '<strong>$1</strong>')
    .replace(/(^|[\s(])\*([^*\s][^*]*)\*/g, '$1<em>$2</em>');
}

/** One line: code spans and links come out first (each a private-use mark), then bold and italic run over the whole
 * line, so a URL never swallows a closing backtick and **bold** may hold a link. */
function inline(raw) {
  const kept = [];
  const keep = (html) => `\uE000${kept.push(html) - 1}\uE001`;
  const link = (url, words) => `<a href="${esc(url)}" target="_blank" rel="noopener">${words}</a>`;
  const text = raw.replace(/[\uE000\uE001]/g, '')
    .replace(/`([^`]+)`/g, (_, code) => {
      const html = `<code>${esc(code)}</code>`;
      return keep(/^https?:\/\/[^\s<>"']+$/.test(code) ? link(code, html) : html);  // a link he can still tap
    })
    .replace(LINK, (_, label, url, bare) => keep(link(url || bare, label ? styled(esc(label)) : esc(bare))));
  let out = styled(esc(text));
  while (/\uE000\d+\uE001/.test(out)) out = out.replace(/\uE000(\d+)\uE001/g, (_, i) => kept[Number(i)]);  // code in a link's label
  return out;
}

export function markdown(src) {
  // ClickUp escapes markdown punctuation (mouse\_event); show it as written.
  const lines = String(src ?? '').replace(/\\([\\`*_{}\[\]()#+\-.!>|~])/g, '$1').split('\n');
  const out = [];
  let list = null, code = false;
  const close = () => { if (list) { out.push(`</${list}>`); list = null; } };
  for (const line of lines) {
    if (line.startsWith('```')) { close(); out.push(code ? '</pre>' : '<pre>'); code = !code; continue; }
    if (code) { out.push(esc(line) + '\n'); continue; }
    let m;
    if ((m = line.match(/^>\s?(.*)/))) {  // a quoted text he sends as is (a mail): one box, its lines as paragraphs
      if (list !== 'blockquote') { close(); out.push('<blockquote>'); list = 'blockquote'; }
      if (m[1].trim()) out.push(`<p>${inline(m[1])}</p>`);
      continue;
    }
    if ((m = line.match(/^(#{1,4})\s+(.*)/))) { close(); out.push(`<h4>${inline(m[2])}</h4>`); continue; }
    if ((m = line.match(/^\s*[-*]\s+(.*)/))) {
      if (list !== 'ul') { close(); out.push('<ul>'); list = 'ul'; }
      out.push(`<li>${inline(m[1])}</li>`); continue;
    }
    if ((m = line.match(/^\s*(\d+)[.)]\s+(.*)/))) {  // a list picked up again after a bullet or a line goes on from its number
      if (list !== 'ol') { close(); out.push(Number(m[1]) === 1 ? '<ol>' : `<ol start="${Number(m[1])}">`); list = 'ol'; }
      out.push(`<li>${inline(m[2])}</li>`); continue;
    }
    close();
    out.push(line.trim() ? `<p>${inline(line)}</p>` : '');
  }
  close();
  if (code) out.push('</pre>');
  return out.join('');
}

// ------------------------------------------------------------------ api

// Only the hub's own API, exactly as written: another origin, a path outside /api/ or a ../ hop is refused.
function hubApiUrl(path) {
  const u = new URL(path, location.origin);
  if (u.origin !== location.origin || !u.pathname.startsWith('/api/') || !path.startsWith(u.pathname)) throw new Error(`Not a hub API path: ${path}`);
  return u.href;
}

/** Reads under way, by path: two parts of a page that ask for the same thing at once share one answer. */
const asking = new Map();
export function api(path, body) {
  if (body !== undefined) {  // a write: a read from before it is no answer after it
    asking.clear();
    return ask(path, body).finally(() => asking.clear());
  }
  if (!asking.has(path)) {
    const got = ask(path).finally(() => { if (asking.get(path) === got) asking.delete(path); });
    asking.set(path, got);
  }
  return asking.get(path);
}

function refused(read) {
  if (read) {
    signedOut();
    return new Error('Only you can read this: open it as http://beacon on your own tailnet login.');
  }
  return new Error('Not allowed to write here: open this page through its tailnet name (http://beacon) on your own tailnet login.');
}

async function ask(path, body = undefined) {
  /** @type {RequestInit} */
  // a read is asked again every time, but an answer the browser already holds costs a 304; X-Stale-Ok: hub/server.py send_cached
  const opts = body === undefined ? { cache: 'no-cache', headers: watching() ? { 'X-Stale-Ok': '1' } : {} } : { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) };
  // A deploy restarts the hub for a few seconds and the proxy answers 502 meanwhile: reads wait it out quietly.
  const url = hubApiUrl(path);
  let r;
  for (let tries = body === undefined ? 5 : 1; ; ) {
    try {
      // Sonar S7044,S8476 (NOSONAR below): url passed hubApiUrl() above: this origin, under /api/, no ../ hop
      r = await fetch(url, opts);  // NOSONAR
      if (![502, 503, 504].includes(r.status) || --tries <= 0) break;
    } catch {
      if (--tries <= 0) throw new Error('Hub unreachable. Nothing below is live until it answers again.');
    }
    await new Promise((ok) => setTimeout(ok, 1500));
  }
  if (r.headers.get('X-Stale') === '1') dispatchEvent(new Event('hub:stale'));  // keepFresh() asks again soon
  const data = await r.json().catch(() => ({}));
  if (r.status === 401) throw refused(body === undefined);
  if (r.status >= 502 && r.status <= 504) throw new Error('Hub is restarting. Back in a moment.');
  if (!r.ok) throw new Error(data.error || `HTTP ${r.status}`);
  return data;
}

export function showError(e) {
  $('error').textContent = e ? e.message || String(e) : '';
  $('error').hidden = !e;
}

// ------------------------------------------------------------------ toast + menu

let toastTimer;
export function toast(text, onUndo, ms = 6000) {
  const el = $('toast');
  el.replaceChildren(...[h('span', {}, text), onUndo && h('button', { onclick: () => { el.hidden = true; onUndo(); } }, 'Undo')].filter(Boolean));
  el.hidden = false;
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => { el.hidden = true; }, ms);
}

// Copy to the clipboard. Beacon is plain http on the tailnet, where navigator.clipboard does not exist,
// so a hidden textarea and execCommand carry it there (works on iPhone Safari too, inside a tap).
export async function copyText(text) {
  try { if (navigator.clipboard && isSecureContext) { await navigator.clipboard.writeText(text); return true; } } catch { /* fall through */ }
  const ta = h('textarea', { readonly: true, style: 'position:fixed;top:0;left:0;opacity:0' });
  ta.value = text;
  document.body.append(ta);
  ta.select();
  ta.setSelectionRange(0, text.length);
  let ok = false;
  try { ok = document.execCommand('copy'); } catch { /* old browser */ }
  ta.remove();
  return ok;
}

export function openMenu(anchor, items) {
  const menu = $('menu');
  menu.replaceChildren(...items.map(([label, fn]) => label === '-' ? h('hr') :
    h('button', { onclick: () => { closeMenu(); fn(); } }, label)));
  menu.hidden = false;
  const r = anchor.getBoundingClientRect();
  const w = menu.offsetWidth, hgt = menu.offsetHeight;
  menu.style.left = `${Math.max(8, Math.min(window.innerWidth - w - 8, r.right - w))}px`;
  menu.style.top = `${r.bottom + hgt + 8 > window.innerHeight ? Math.max(8, r.top - hgt - 4) : r.bottom + 4}px`;
  setTimeout(() => document.addEventListener('click', closeMenu, { once: true }), 0);
}
export function closeMenu() { $('menu').hidden = true; }
