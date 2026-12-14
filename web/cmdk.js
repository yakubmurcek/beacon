// ⌘K: one search box over the whole hub, opened from any page (⌘K / Ctrl+K, "/", or the header's search button).
// hub.js loads this module on first use, so pages pay nothing until he searches. Built the way the good ones do it
// (Linear, GitHub, Raycast, Vercel): empty box = recent things + every page + a few actions; typing ranks pages and
// actions at once in the browser, then the hub's tasks, decisions and notes (/api/find, hub/find.py) arrive below
// them; ↑↓ move, ↵ opens, ⌘↵ opens in a new tab, Esc closes and gives focus back. The last rows always offer the
// deeper searches (tasks, Knowledge, ask Labs), so a miss is never a dead end.
import { h, s } from './shared.js';
import { GROUPS, PAGES } from './nav-pages.js';
import { dropProject, pname, projectHue } from './names.js';

const RECENT = 'hub.recent';
const RECENT_MAX = 6;
// words he might type for a page that its label doesn't contain (EN and CZ)
const ALIASES = {
  team: 'home results agents výsledky', week: 'týden done', buildlog: 'changes shipped commits', tasks: 'todo úkoly backlog',
  decisions: 'questions asks cards rozhodnutí otázky', inbox: 'notifications pings alerts upozornění',
  outreach: 'leads sales clients klienti', money: 'budget spending finance peníze', knowledge: 'brain notes mail calls znalosti',
  usage: 'tokens cost limits sessions spotřeba', ai: 'models jobs cost', machines: 'servers boxes jobs stroje',
  power: 'electricity watts elektřina', labs: 'ask chart question', rank: 'leaderboard score', 'usage-map': 'my use clicks taps heatmap features parts tracking', today: 'lighthouse', wall: 'tv lighthouse',
};
const PEN = { stroke: 'currentColor', 'stroke-width': '2', fill: 'none', 'stroke-linecap': 'round', 'stroke-linejoin': 'round' };
const ICON = {
  search: '<circle cx="11" cy="11" r="7"/><path d="m20 20-3.5-3.5"/>',
  task: GROUPS.find((g) => g.key === 'tasks')?.icon || '',
  decision: GROUPS.find((g) => g.key === 'decisions')?.icon || '',
  note: '<path d="M14 3H7a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h10a2 2 0 0 0 2-2V8z"/><path d="M14 3v5h5"/><path d="M9 13h6M9 17h4"/>',
  theme: '<path d="M13 2 4 14h7l-1 8 9-12h-7z"/>',
  pen: '<path d="M12 20h9"/><path d="M16.5 3.5a2.1 2.1 0 0 1 3 3L7 19l-4 1 1-4z"/>',
  labs: '<path d="M9 3h6"/><path d="M10 3v6L4.5 18.5A1.7 1.7 0 0 0 6 21h12a1.7 1.7 0 0 0 1.5-2.5L14 9V3"/><path d="M7 15h10"/>',
  recent: '<circle cx="12" cy="12" r="9"/><path d="M12 7v5l3 2"/>',
};
// the icons are the hub's own fixed shapes (nav.py's ICONS and the ones above), never text from data
const icon = (svg) => s('svg', { viewBox: '0 0 24 24', 'aria-hidden': 'true' }, s('g', { ...PEN, html: svg }));

const GROUP_NAME = { recent: 'Recent', page: 'Pages', action: 'Actions', task: 'Tasks', decision: 'Decisions', note: 'Notes', more: 'Search deeper' };
const STATUS = { todo: 'To do', doing: 'Doing', done: 'Done', dropped: 'Dropped', open: 'Open', answered: 'Answered' };
const mac = /Mac|iPhone|iPad/.test(navigator.platform || navigator.userAgent);

/** @typedef {{kind: string, title: string, href?: string, sub?: string, project?: string, status?: string, group?: string, run?: () => void, words?: string}} Item */

const fold = (t) => String(t || '').normalize('NFD').replace(/[̀-ͯ]/g, '').toLowerCase();

/** How well q matches a label (and its extra words): 0 = not at all. Prefix > word start > inside > in order. */
export function rank(q, label, words = '') {
  const t = fold(label), w = fold(words);
  if (!q) return 1;
  if (t.startsWith(q)) return 5;
  if (new RegExp(`(?:^|[^a-z0-9])${q.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')}`).test(t)) return 4;
  if (t.includes(q)) return 3;
  if (w.split(/\s+/).some((x) => x.startsWith(q))) return 2;
  if (q.length > 1) {  // the letters in order: "bdl" finds Build log
    let i = 0;
    for (const c of t) if (c === q[i]) i++;
    if (i === q.length) return 1;
  }
  return 0;
}

function recents() {
  try { return /** @type {Item[]} */ (JSON.parse(localStorage.getItem(RECENT) || '[]')).slice(0, RECENT_MAX); } catch { return []; }
}
function remember(/** @type {Item} */ it) {
  if (!it.href) return;
  const keep = { kind: it.kind, title: it.title, href: it.href, project: it.project, sub: it.kind === 'page' ? it.sub : undefined };
  try { localStorage.setItem(RECENT, JSON.stringify([keep, ...recents().filter((x) => x.href !== it.href)].slice(0, RECENT_MAX))); } catch { /* storage blocked */ }
}

/** @returns {Item[]} */
function pages() {
  const label = Object.fromEntries(GROUPS.map((g) => [g.key, g.label]));
  return PAGES.map((p) => ({ kind: 'page', title: p.label, href: p.href, group: p.group,
    sub: label[p.group] === p.label ? '' : label[p.group], words: `${label[p.group]} ${ALIASES[p.id] || ''}` }));
}

/** @returns {Item[]} */
function actions() {
  const cyber = document.documentElement.dataset.theme === 'cyber';
  const click = (sel) => () => /** @type {HTMLElement | null} */ (document.querySelector(sel))?.click();
  const out = [
    { kind: 'theme', title: cyber ? 'Day theme' : 'Night theme', words: 'dark light mode theme tmavý', run: click('.top .theme-toggle') },
  ];
  if (document.querySelector('.fb-toggle')) out.push({ kind: 'pen', title: 'Feedback on this page', words: 'draw bug change report', run: click('.fb-toggle') });
  return out;
}

/** The deeper searches, last in the list: they always work, even when nothing above matched. */
function deeper(q) {
  const e = encodeURIComponent(q);
  return [
    { kind: 'task', title: `Search tasks for “${q}”`, href: `/tasks#/search/${e}` },
    { kind: 'note', title: `Search Knowledge for “${q}”`, href: `/knowledge#/?q=${e}` },
    { kind: 'labs', title: `Ask Labs: ${q}`, href: `/labs?q=${e}` },
  ].map((x) => ({ ...x, group: 'more' }));
}

let dlg = /** @type {HTMLDialogElement | null} */ (null);
let input = /** @type {HTMLInputElement} */ (/** @type {unknown} */ (null));
let list = /** @type {HTMLElement} */ (/** @type {unknown} */ (null));
let items = /** @type {Item[]} */ ([]);
let active = 0;
let back = /** @type {Element | null} */ (null);
let failed = '';
let picked = false;  // he moved the highlight himself since the last keystroke
let opened = false;  // he opened something from the box this time (a search that opened nothing is a miss: web/ux.js)
let timer = 0, ctrl = /** @type {AbortController | null} */ (null);
const cache = new Map();  // query -> {at, groups}: fresh for 30 s, so a task filed meanwhile shows up
const FRESH = 30000;
const cached = (q) => { const c = cache.get(q); return c && Date.now() - c.at < FRESH ? c : null; };

function build() {
  input = /** @type {HTMLInputElement} */ (h('input', { type: 'search', class: 'cmdk-input', placeholder: 'Search pages, tasks, decisions…',
    'aria-label': 'Search Beacon', role: 'combobox', 'aria-expanded': 'true', 'aria-controls': 'cmdk-list', 'aria-autocomplete': 'list',
    autocomplete: 'off', autocapitalize: 'off', spellcheck: 'false', enterkeyhint: 'go' }));
  list = h('div', { class: 'cmdk-list', id: 'cmdk-list', role: 'listbox', 'aria-label': 'Results' });
  const close = h('button', { type: 'button', class: 'cmdk-close', onclick: () => dlg?.close() }, h('kbd', { class: 'cmdk-esc' }, 'Esc'), h('span', { class: 'cmdk-cancel' }, 'Cancel'));
  const keys = h('div', { class: 'cmdk-foot', 'aria-hidden': 'true' },
    h('span', {}, h('kbd', {}, '↑'), h('kbd', {}, '↓'), 'move'), h('span', {}, h('kbd', {}, '↵'), 'open'),
    h('span', {}, h('kbd', {}, mac ? '⌘' : 'Ctrl'), h('kbd', {}, '↵'), 'new tab'), h('span', {}, h('kbd', {}, mac ? '⌘' : 'Ctrl'), h('kbd', {}, 'K'), 'hide'));
  dlg = /** @type {HTMLDialogElement} */ (h('dialog', { class: 'cmdk', 'aria-label': 'Search' },
    h('div', { class: 'cmdk-box' }, h('div', { class: 'cmdk-bar' }, icon(ICON.search), input, close), list, keys)));
  dlg.addEventListener('click', (e) => { if (e.target === dlg) dlg?.close(); });  // a tap on the dimmed page
  // Keys typed here are the box's own: the page's shortcuts ("/" to its search, Esc to close its drawer) never see
  // them. ⌘K (Ctrl+K off the Mac) closes the box, as it opened it.
  dlg.addEventListener('keydown', (e) => {
    e.stopPropagation();
    if ((mac ? e.metaKey : e.ctrlKey) && e.key.toLowerCase() === 'k') { e.preventDefault(); dlg?.close(); }
  });  // a tap on the dimmed page
  dlg.addEventListener('close', () => {
    clearTimeout(timer); ctrl?.abort();
    const q = input.value.trim();
    if (q) window.hubUx?.log('search', { q: q.slice(0, 80), opened });
    document.documentElement.classList.remove('cmdk-open');
    if (back instanceof HTMLElement && back.isConnected) back.focus({ preventScroll: true });
  });
  input.addEventListener('input', () => { active = 0; picked = false; draw(); fetchSoon(); });
  input.addEventListener('keydown', onKey);
  list.addEventListener('pointermove', (e) => {
    const el = /** @type {HTMLElement} */ (e.target).closest('[role=option]');
    if (el) { picked = true; setActive(Number(/** @type {HTMLElement} */ (el).dataset.i), false); }
  });
  list.addEventListener('click', (e) => {
    const el = /** @type {HTMLElement} */ (e.target).closest('[role=option]');
    if (!el) return;
    e.preventDefault();
    go(items[Number(/** @type {HTMLElement} */ (el).dataset.i)], e.metaKey || e.ctrlKey);
  });
  document.body.append(dlg);
}

/** @param {KeyboardEvent} e */
function onKey(e) {
  if (e.isComposing) return;
  const move = (d) => { e.preventDefault(); picked = true; if (items.length) setActive((active + d + items.length) % items.length, true); };
  if (e.key === 'ArrowDown' || (e.ctrlKey && e.key === 'n')) move(1);
  else if (e.key === 'ArrowUp' || (e.ctrlKey && e.key === 'p')) move(-1);
  else if (e.key === 'Escape') { e.preventDefault(); dlg?.close(); }  // a search field would only clear itself
  else if (e.key === 'Enter') { e.preventDefault(); if (items[active]) go(items[active], e.metaKey || e.ctrlKey); }
}

function setActive(i, scroll) {
  const old = list.querySelector('[aria-selected="true"]');
  if (old) old.setAttribute('aria-selected', 'false');
  active = i;
  const el = document.getElementById(`cmdk-${i}`);
  if (!el) return input.removeAttribute('aria-activedescendant');
  el.setAttribute('aria-selected', 'true');
  input.setAttribute('aria-activedescendant', el.id);
  if (scroll) el.scrollIntoView({ block: 'nearest' });
}

/** @param {Item} it @param {boolean} newTab */
function go(it, newTab) {
  if (!it) return;
  opened = true;
  if (it.run) { dlg?.close(); it.run(); return; }
  if (!it.href) return;
  if (it.group !== 'more') remember(it);
  if (newTab) { window.open(it.href, '_blank', 'noopener'); return; }
  dlg?.close();
  const url = new URL(it.href, location.href);
  if (url.pathname === location.pathname && url.search === location.search && url.hash === location.hash) return;
  location.href = url.href;
}

function fetchSoon() {
  clearTimeout(timer); ctrl?.abort();
  const q = input.value.trim();
  if (!q || cached(q)) return;
  timer = window.setTimeout(async () => {
    ctrl = new AbortController();
    try {
      const r = await fetch(`/api/find?q=${encodeURIComponent(q)}`, { signal: ctrl.signal, cache: 'no-store' });
      if (!r.ok) throw new Error(String(r.status));
      cache.set(q, { ...(await r.json()), at: Date.now() });
      failed = '';
    } catch (e) {
      if (/** @type {Error} */ (e).name === 'AbortError') return;
      failed = q;  // said once, not kept: the next keystroke asks again
    }
    if (input.value.trim() === q) draw();
  }, 120);
}

/** Bold the matched part of a title (the first place it matches, accents ignored). */
function marked(text, q) {
  const i = q ? fold(text).indexOf(q) : -1;
  if (i < 0) return [text];
  return [text.slice(0, i), h('mark', {}, text.slice(i, i + q.length)), text.slice(i + q.length)];
}

function row(/** @type {Item} */ it, i, q) {
  const g = it.kind === 'page' ? GROUPS.find((x) => x.key === it.group) : null;
  const svg = g ? g.icon : ICON[it.kind] || ICON.search;
  const meta = [];
  if (it.project) meta.push(h('span', { class: 'cmdk-proj', style: `--ph:${projectHue(it.project)}` }, pname(it.project)));
  if (it.status) meta.push(h('span', { class: `cmdk-status st-${it.status}` }, STATUS[it.status] || it.status));
  return h('a', { class: `cmdk-item k-${it.kind}`, id: `cmdk-${i}`, role: 'option', 'aria-selected': String(i === active), 'data-i': i,
    href: it.href || '#', tabindex: '-1' },
  h('span', { class: 'cmdk-ic' }, icon(svg)),
  h('span', { class: 'cmdk-txt' }, h('span', { class: 'cmdk-title' }, ...marked(it.title, it.group === 'more' ? '' : q)), it.sub ? h('span', { class: 'cmdk-sub' }, it.sub) : null),
  meta.length ? h('span', { class: 'cmdk-meta' }, ...meta) : null);
}

/** Where the hub's answer stands, as one line: searching (above the deeper searches), failed, or nothing at all. */
function addNote(kids, raw, onlyDeeper) {
  const found = cached(raw);
  const note = (...k) => h('div', { class: 'cmdk-note', role: 'status' }, ...k);
  if (!found && failed !== raw) kids.splice(kids.length - 1, 0, note(h('span', { class: 'cmdk-spin', 'aria-hidden': 'true' }), 'Searching tasks and decisions…'));
  else if (!found) kids.splice(kids.length - 1, 0, note('The hub didn’t answer; pages still work.'));
  else if (!found.groups.length && onlyDeeper) kids.unshift(note(`Nothing found for “${raw}”.`));
}

function draw() {
  const raw = input.value.trim(), q = fold(raw);
  /** @type {[string, Item[]][]} */
  const groups = [];
  if (!q) {
    const rec = recents();
    if (rec.length) groups.push(['recent', rec]);
    groups.push(['page', pages()], ['action', actions()]);
  } else {
    const best = (xs) => xs.map((x) => [rank(q, x.title, x.words), x]).filter(([r]) => r > 0)
      .sort((a, b) => Number(b[0]) - Number(a[0])).map(([, x]) => /** @type {Item} */ (x));
    const pg = best(pages()).slice(0, 5), ac = best(actions());
    const found = cached(raw);
    if (pg.length) groups.push(['page', pg]);
    for (const g of (found?.groups || [])) groups.push([g.kind, g.hits.map((x) => ({ ...x, kind: g.kind, title: dropProject(x.title, x.project)[0] }))]);
    if (ac.length) groups.push(['action', ac]);
    groups.push(['more', deeper(raw)]);
  }
  const key = (/** @type {Item | undefined} */ x) => x && `${x.kind}|${x.href || x.title}`;
  const was = picked ? key(items[active]) : null;
  items = groups.flatMap(([, xs]) => xs);
  const same = was ? items.findIndex((x) => key(x) === was) : -1;  // results landing above keep his pick where it is
  active = same >= 0 ? same : picked ? Math.min(active, Math.max(0, items.length - 1)) : 0;
  let i = 0;
  const kids = groups.map(([key, xs]) => h('div', { class: 'cmdk-group', role: 'group', 'aria-label': GROUP_NAME[key] },
    h('div', { class: 'cmdk-head', 'aria-hidden': 'true' }, key === 'recent' ? icon(ICON.recent) : null, GROUP_NAME[key]),
    ...xs.map((x) => row(x, i++, q))));
  if (q) addNote(kids, raw, groups.length === 1);
  list.replaceChildren(...kids);
  setActive(active, false);
}

/** Open the box (hub.js calls it); with it already open, ⌘K closes it, like everywhere else. */
export function toggle() {
  if (!dlg) build();
  const d = /** @type {HTMLDialogElement} */ (dlg);
  if (d.open) { d.close(); return; }
  back = document.activeElement;
  input.value = '';
  active = 0;
  picked = false;
  opened = false;
  draw();
  document.documentElement.classList.add('cmdk-open');
  d.showModal();
  input.focus();
}
