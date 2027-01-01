// Outreach: who to reach (Leads) and every research report (Research), drawn as the 2026-12-21 design boards.
// Leads: the funnel on top (a tap filters the list), the list on the left, and on the right either the overview
// (up next, never contacted, sends to OK, where the leads are, kept fresh by) or one lead's detail.
// Data: /api/outreach, read by the hub from ai-brain (hub/outreach.py). The last answer paints at once from
// localStorage, then the fresh one replaces it.
import { $, api, clock, copyText, dayMonth, h, isoDay, keepFresh, pragueToday, showError, snap } from './shared.js';
import { payTile, readPay, renderPay, writePay } from './outreach-pay.js';
import { JOBS, onHold, unsent } from './unsent.js';
let painted = '';  // the JSON last drawn: a refresh with the same data keeps the list, scroll and search as they are
// lead rows drawn before "Show more": a computer scrolls the list in its own column, on a phone the overview stands
// under it, so the list starts short there
const STEP = matchMedia('(max-width: 900px)').matches ? 10 : 40;

// ------------------------------------------------------------ words, colours, icons

// the funnel: five stages a lead moves through, plus the dropped ones on the side
const STAGES = [['new', 'Found', 'var(--faint)'], ['ready', 'Ready to send', 'var(--accent)'], ['sent', 'Sent', 'var(--violet)'],
  ['talk', 'Talking', 'var(--warn)'], ['won', 'Client', 'var(--good)']];
const DROPPED = ['out', 'Dropped', 'var(--bad)'];
const SWORD = Object.fromEntries([...STAGES, DROPPED].map(([k, w]) => [k, w]));
const SCOL = Object.fromEntries([...STAGES, DROPPED].map(([k, , c]) => [k, c]));
const ORDER5 = STAGES.map(([k]) => k);
// the files' own words for where a lead stands -> the funnel stage it sits in
const TO_STAGE = { 'not contacted': 'new', drafted: 'ready', 'in progress': 'ready', sent: 'sent', replied: 'talk', meeting: 'talk',
  client: 'won', rejected: 'out', dropped: 'out' };
const adClosed = (r) => r.ad === 'closed' && ['drafted', 'not contacted'].includes(r.status);
const stageOf = (r) => adClosed(r) ? 'out' : TO_STAGE[r.status] || 'new';  // nothing to send to a closed ad
// the State filter and the detail's stage line: where a lead stands, said as what it means for him
const BAND = { client: ['star', 'Client'], meeting: ['user', 'Meeting set'], replied: ['mail', 'They replied'],
  sent: ['check', 'Sent, waiting for a reply'], drafted: ['send', 'Draft ready to send'],
  'not contacted': ['user', 'Not contacted yet'], rejected: ['x', 'Rejected'], dropped: ['x', 'Dropped'] };
function stateWord(r) {  // the State filter's word: no date in it, or every day would be a state of its own
  if (adClosed(r)) return r.status === 'drafted' ? "Ad closed: don't send" : 'Ad closed: skip it';
  return (BAND[r.status] || [0, r.status ? r.status[0].toUpperCase() + r.status.slice(1) : 'Not contacted yet'])[1];
}
function bandWord(r) {
  const word = stateWord(r);
  return r.status === 'sent' && r.touched ? word.replace('Sent', `Sent ${fmtDate(r.touched)}`) : word;
}
const CHANCE = { high: ['High', 'var(--good)'], mid: ['Medium', 'var(--accent)'], low: ['Low', 'var(--dim)'] };
// may he call this firm with an offer (hub/callrules.py): its colour, its icon, and the short word a list row has room for
const CALL = { ok: ['var(--good)', 'phone', 'OK to call'], consent: ['var(--orange)', 'phone', 'Needs their yes'],
  check: ['var(--warn)', 'phone', 'Check first'], no: ['var(--bad)', 'ban', "Don't call"] };
const AI = { native: [3, 'AI-native'], daily: [2, 'AI daily'], mentioned: [1, 'AI mentioned'], none: [0, 'No AI'] };
// one colour per project, the same on Leads and Research
const PCOL = ['var(--teal)', 'var(--violet)', 'var(--yellow)', 'var(--orange)', 'var(--lime)', 'var(--pink)', 'var(--blue)', 'var(--sky)',
  'var(--green)', 'var(--rose)', 'var(--cyan)'];

const ICONS = {
  mail: '<rect x="3" y="5" width="18" height="14" rx="2"/><path d="m3 7 9 6 9-6"/>',
  phone: '<path d="M22 16.9v3a2 2 0 0 1-2.2 2 19.8 19.8 0 0 1-8.6-3.1 19.5 19.5 0 0 1-6-6A19.8 19.8 0 0 1 2.1 4.2 2 2 0 0 1 4.1 2h3a2 2 0 0 1 2 1.7c.1.9.4 1.8.7 2.7a2 2 0 0 1-.5 2.1L8 9.8a16 16 0 0 0 6 6l1.3-1.3a2 2 0 0 1 2.1-.5c.9.3 1.8.6 2.7.7a2 2 0 0 1 1.7 2z"/>',
  globe: '<circle cx="12" cy="12" r="9"/><path d="M3 12h18"/><path d="M12 3a14 14 0 0 1 0 18 14 14 0 0 1 0-18z"/>',
  briefcase: '<rect x="3" y="7" width="18" height="13" rx="2"/><path d="M8 7V5a2 2 0 0 1 2-2h4a2 2 0 0 1 2 2v2"/><path d="M3 13h18"/>',
  user: '<circle cx="12" cy="8" r="4"/><path d="M4 21c0-4.4 3.6-8 8-8s8 3.6 8 8"/>',
  building: '<rect x="4" y="3" width="16" height="18" rx="1.5"/><path d="M9 7h1M14 7h1M9 11h1M14 11h1M9 15h1M14 15h1"/><path d="M10 21v-3h4v3"/>',
  link: '<path d="M10 13a5 5 0 0 0 7 0l3-3a5 5 0 0 0-7-7l-1 1"/><path d="M14 11a5 5 0 0 0-7 0l-3 3a5 5 0 0 0 7 7l1-1"/>',
  send: '<path d="m22 2-7 20-4-9-9-4z"/><path d="M22 2 11 13"/>',
  file: '<path d="M14 3H6a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V9z"/><path d="M14 3v6h6"/><path d="M8 13h8M8 17h5"/>',
  star: '<path d="m12 3 2.8 5.7 6.2.9-4.5 4.4 1 6.2L12 17.3 6.5 20.2l1-6.2L3 9.6l6.2-.9z"/>',
  copy: '<rect x="9" y="9" width="12" height="12" rx="2"/><path d="M5 15V5a2 2 0 0 1 2-2h10"/>',
  target: '<circle cx="12" cy="12" r="9"/><circle cx="12" cy="12" r="5"/><circle cx="12" cy="12" r="1"/>',
  megaphone: '<path d="M3 11v2a1 1 0 0 0 1 1h3l6 4V6L7 10H4a1 1 0 0 0-1 1z"/><path d="M17 9a4 4 0 0 1 0 6"/>',
  door: '<path d="M4 21h16"/><path d="M6 21V4a1 1 0 0 1 1-1h10a1 1 0 0 1 1 1v17"/><circle cx="14" cy="12" r="1"/>',
  pin: '<path d="M12 21s-7-6.2-7-11a7 7 0 0 1 14 0c0 4.8-7 11-7 11z"/><circle cx="12" cy="10" r="2.5"/>',
  x: '<path d="M18 6 6 18M6 6l12 12"/>',
  pen: '<path d="M12 20h9"/><path d="M16.5 3.5a2.1 2.1 0 0 1 3 3L7 19l-4 1 1-4z"/>',
  bot: '<rect x="4" y="8" width="16" height="12" rx="3"/><path d="M12 4v4"/><circle cx="12" cy="3" r="1"/><path d="M9 13h.01M15 13h.01"/><path d="M9.5 17h5"/>',
  check: '<path d="M20 6 9 17l-5-5"/>',
  arrow: '<path d="M5 12h14M13 6l6 6-6 6"/>',
  spark: '<path d="M12 3l1.8 5.2L19 10l-5.2 1.8L12 17l-1.8-5.2L5 10l5.2-1.8z"/><path d="M19 15l.7 1.8L21.5 17.5l-1.8.7L19 20l-.7-1.8-1.8-.7 1.8-.7z"/>',
  laptop: '<rect x="4" y="5" width="16" height="11" rx="1.5"/><path d="M2 19h20"/>',
  chart: '<path d="M4 20V4"/><path d="M4 20h16"/><path d="m7 15 4-4 3 3 5-6"/>',
  home: '<path d="m3 11 9-7 9 7"/><path d="M5 10v10h14V10"/><path d="M10 20v-5h4v5"/>',
  map: '<path d="m3 6 6-2 6 2 6-2v14l-6 2-6-2-6 2z"/><path d="M9 4v14M15 6v14"/>',
  shapes: '<circle cx="7" cy="7" r="3.5"/><rect x="13.5" y="3.5" width="7" height="7" rx="1"/><path d="m7 13.5 4 7H3z"/><circle cx="17" cy="17" r="3.5"/>',
  gear: '<circle cx="12" cy="12" r="3"/><path d="M12 2v3M12 19v3M4.2 4.2l2.1 2.1M17.7 17.7l2.1 2.1M2 12h3M19 12h3M4.2 19.8l2.1-2.1M17.7 6.3l2.1-2.1"/>',
  refresh: '<path d="M20 11a8 8 0 0 0-14.9-3.9L3 9"/><path d="M3 4v5h5"/><path d="M4 13a8 8 0 0 0 14.9 3.9L21 15"/><path d="M21 20v-5h-5"/>',
  sort: '<path d="M7 4v16M3 16l4 4 4-4"/><path d="M17 20V4M13 8l4-4 4 4"/>',
  down: '<path d="m6 9 6 6 6-6"/>',
  prev: '<path d="m15 6-6 6 6 6"/>',
  next: '<path d="m9 6 6 6-6 6"/>',
  clock: '<circle cx="12" cy="12" r="9"/><path d="M12 7v5l3 2"/>',
  search: '<circle cx="11" cy="11" r="7"/><path d="m20 20-3.5-3.5"/>',
  filter: '<path d="M3 5h18l-7 8v6l-4 2v-8z"/>',
  flag: '<path d="M4 21V4h11l-1.5 4L15 12H4"/>',
  bars: '<path d="M5 20V10M12 20V4M19 20v-7"/>',
  tag: '<path d="M20.6 13.4 13.4 20.6a2 2 0 0 1-2.8 0L3 13V3h10l7.6 7.6a2 2 0 0 1 0 2.8z"/><circle cx="7.5" cy="7.5" r="1.5"/>',
  layers: '<path d="m12 3 9 5-9 5-9-5z"/><path d="m3 13 9 5 9-5"/>',
  alert: '<path d="M10.3 3.9 1.8 18a2 2 0 0 0 1.7 3h17a2 2 0 0 0 1.7-3L13.7 3.9a2 2 0 0 0-3.4 0z"/><path d="M12 9v4M12 17h.01"/>',
  ban: '<circle cx="12" cy="12" r="9"/><path d="m5.6 5.6 12.8 12.8"/>',
  radar: '<circle cx="12" cy="12" r="9"/><circle cx="12" cy="12" r="4.5"/><path d="M12 12 19 6"/>',
  eye: '<path d="M2 12s3.5-7 10-7 10 7 10 7-3.5 7-10 7S2 12 2 12z"/><circle cx="12" cy="12" r="3"/>',
  inbox: '<path d="M22 12h-6l-2 3h-4l-2-3H2"/><path d="M5.5 5h13L22 12v6a2 2 0 0 1-2 2H4a2 2 0 0 1-2-2v-6z"/>',
};
const ic = (name, cls) => h('span', { class: `ic${cls ? ` ${cls}` : ''}`, 'aria-hidden': 'true',
  html: `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">${ICONS[name] || ''}</svg>` });
/** @type {[RegExp, string][]} */
const SECTION_IC = [[/mail/i, 'mail'], [/application/i, 'file'], [/found by|history/i, 'clock'], [/found/i, 'target'], [/role/i, 'briefcase'],
  [/contact|reach/i, 'user'], [/source|comes from/i, 'link'], [/website|site/i, 'globe'], [/review/i, 'star'], [/ads/i, 'megaphone'],
  [/walk/i, 'door'], [/question/i, 'inbox'], [/offer|plan/i, 'check'], [/number/i, 'bars']];
const sectionIc = (title) => ic((SECTION_IC.find(([re]) => re.test(title || '')) || [0, 'building'])[1]);
/** @type {[RegExp, string][]} */
const LABEL_IC = [[/^(person|decision maker|contact|who)/i, 'user'], [/mail/i, 'mail'], [/phone|tel/i, 'phone'], [/found on|source/i, 'link'],
  [/web|site|domain/i, 'globe'], [/career|role|hiring/i, 'briefcase'], [/where|address|seat|town|branch/i, 'pin'],
  [/rating|review|google|maps/i, 'star'], [/ads?\b|meta/i, 'megaphone'], [/what|kind|legal|name|form|founded|size|employ|revenue|profit|ico/i, 'building'],
  [/date|cv|status|draft|checked/i, 'clock'], [/note/i, 'file']];
const labelIc = (label) => ic((LABEL_IC.find(([re]) => re.test(label || '')) || [0, 'tag'])[1]);
const domainOf = (url) => { try { return new URL(url).hostname.replace(/^www\./, ''); } catch { return ''; } };
const initials = (name) => String(name || '?').replace(/[^\p{L}\p{N} ]/gu, ' ').trim().split(/\s+/).slice(0, 2).map((w) => w[0]).join('').toUpperCase() || '?';
function avatar(name, url, cls) {  // the firm's own logo when its site has one, else its initials in its group's colour
  const box = h('span', { class: `la${cls ? ` ${cls}` : ''}` }, h('b', null, initials(name)));
  const d = domainOf(url);
  if (d) {
    const img = h('img', { src: `/outreach/logo?d=${encodeURIComponent(d)}`, alt: '', loading: 'lazy' });
    img.onload = () => { if (img.naturalWidth > 8) box.classList.add('has-logo'); };
    img.onerror = () => img.remove();
    box.append(img);
  }
  return box;
}
const bars3 = (n, col) => h('span', { class: 'meter', style: `--cc:${col}` }, [1, 2, 3].map((i) => h('i', { class: i <= n ? 'on' : '' })));
const meter = (level) => bars3({ high: 3, mid: 2, low: 1 }[level] || 0, (CHANCE[level] || [])[1] || 'var(--dim)');  // chance as three bars
const aiChip = (level) => {  // how much AI a role asks for, read from its ad
  const [n, word] = AI[level] || [0, level];
  return h('span', { class: `aichip lv${n}` }, ic('spark'), bars3(n, 'var(--cyan)'), word);
};
const fieldIc = (v) => /\bIT\b|software|dev/i.test(v || '') ? 'laptop' : /econom|business|financ|sales/i.test(v || '') ? 'chart'
  : /engineer|tech|research|science/i.test(v || '') ? 'gear' : 'shapes';
const placeIc = (v) => /remote|home/i.test(v || '') ? 'home' : /elsewhere|abroad|other/i.test(v || '') ? 'map' : 'pin';
const REACH_IC = { 'E-mail': 'mail', Phone: 'phone', 'Web form': 'file', 'Website only': 'globe', 'No contact yet': 'x' };
const FACET_IC = { State: 'send', Reach: 'phone', Calls: 'phone', Posted: 'clock', Age: 'clock', AI: 'spark', Where: 'pin', Field: 'briefcase', 'Open role': 'briefcase', Chance: 'target', Type: 'building', Town: 'pin' };
function valueGlyph(k, v) {
  if (k === 'State') {
    const hit = Object.entries(BAND).find(([, x]) => x[1] === v);
    const closed = /closed/i.test(v);
    return h('span', { class: 'stglyph', style: `--sc:${closed ? 'var(--bad)' : SCOL[TO_STAGE[(hit || [])[0]] || 'new']}` }, ic(closed ? 'x' : hit ? hit[1][0] : 'target'));
  }
  if (k === 'Chance') { const lv = { High: 'high', Medium: 'mid', Low: 'low' }[v.split(' ')[0]]; return lv ? meter(lv) : null; }
  if (k === 'AI') {
    const lv = Object.keys(AI).find((x) => AI[x][1] === v);
    return lv ? h('span', { class: 'aiglyph' }, ic('spark'), bars3(AI[lv][0], 'var(--cyan)')) : ic('spark');
  }
  if (k === 'Reach') return ic(REACH_IC[v] || 'phone');
  if (k === 'Calls') {
    const [col, icon] = Object.values(CALL).find((x) => x[2] === v) || ['var(--dim)', 'x'];
    return h('span', { class: 'callg', style: `--cl:${col}` }, ic(icon));
  }
  if (k === 'Field') return ic(fieldIc(v));
  if (k === 'Where' || k === 'Town') return ic(placeIc(v));
  if (k === 'Posted' || k === 'Age') return ic('clock', /today|week/i.test(v) ? 'fresh' : '');
  if (k === 'Open role') return ic(/no /i.test(v) ? 'x' : 'briefcase');
  return ic(FACET_IC[k] || 'target');
}

let data = null;
let late = false;  // fresh data came in while he typed a note: the page is drawn again once the note is done
const st = { view: 'leads', project: '', q: '', stage: '', lead: '', facets: {}, sort: '', shown: STEP, filters: false, up: 0,
  openFacet: '', moving: null, kind: 'all', open: {} };

const daysAgo = (d) => Math.round((Date.parse(`${pragueToday()}T12:00:00Z`) - Date.parse(`${String(d).slice(0, 10)}T12:00:00Z`)) / 864e5);
const fmtDate = (d) => {  // a YYYY-MM-DD day (or the start of an ISO time) as today / yesterday / 3 days ago / 1 Dec
  if (!d) return '';
  const days = daysAgo(d);
  if (days <= 0) return 'today';
  if (days === 1) return 'yesterday';
  if (days < 7) return `${days} days ago`;
  return dayMonth(String(d).slice(0, 10));
};
const ageOfDay = (d) => (!d ? '' : daysAgo(d) <= 0 ? 'today' : `${daysAgo(d)} d`);  // the list's short age
const pname = (id) => (data.projects.find((p) => p.id === id) || {}).name || id;
const pcolor = (id) => PCOL[Math.max(0, data.projects.findIndex((p) => p.id === id)) % PCOL.length];
const norm = (s) => String(s || '').toLowerCase().normalize('NFD').replace(/[̀-ͯ]/g, '');

function readHash() {
  const [v, qs] = location.hash.slice(1).split('?');
  st.view = v === 'research' || v === 'pay' ? v : 'leads';
  const p = new URLSearchParams(qs || '');
  if (st.view === 'pay') readPay(p);
  st.project = p.get('p') || '';
  st.stage = p.get('g') || TO_STAGE[p.get('s') || ''] || '';  // s: the old status filter, read as its stage
  st.lead = p.get('l') || '';
  st.sort = p.get('o') || '';
  st.facets = Object.fromEntries((p.get('f') || '').split('|').filter(Boolean).map((x) => x.split('~')));
}
function writeHash() {
  const p = new URLSearchParams();
  if (st.view === 'pay') writePay(p);
  else if (st.project) p.set('p', st.project);
  if (st.view === 'leads') {
    if (st.stage) p.set('g', st.stage);
    const f = Object.entries(st.facets).filter(([, v]) => v).map(([k, v]) => `${k}~${v}`).join('|');
    if (f) p.set('f', f);
    if (st.sort) p.set('o', st.sort);
    if (st.lead) p.set('l', st.lead);
  }
  const want = `#${st.view}${p.toString() ? `?${p}` : ''}`;
  if (location.hash !== want) history.replaceState(null, '', want);
}

// ------------------------------------------------------------ leads: filters (stage, project, search, facets, sort)

const leadOf = (id) => id && data.leads.find((r) => r.id === id);
/** A link from before ids had a town names a group and a firm: it opens that firm while only one has the name. */
function fromOldLink(id) {
  const hits = data.leads.filter((r) => [r.project, r.home].some((p) => p && norm(`${p}-${r.name}`).replace(/[^a-z0-9]+/g, '-') === id));
  return hits.length === 1 ? hits[0] : null;
}
const inProject = (r) => !st.project || r.project === st.project;
const counts = () => {
  const n = { new: 0, ready: 0, sent: 0, talk: 0, won: 0, out: 0 };
  for (const r of data.leads) if (inProject(r)) n[stageOf(r)]++;
  return n;
};
function stageNow() {  // the stage shown: the one picked, else the first one with something to act on
  if (st.stage) return st.stage;
  const n = counts();
  return ['ready', 'talk', 'sent', 'won', 'new', 'out'].find((k) => n[k]) || 'ready';
}
function reachOf(r) {  // how he can get to them today
  const direct = [emailOf(r) && 'E-mail', phoneOf(r) && 'Phone', formOf(r) && 'Web form'].filter(Boolean);
  if (direct.length) return direct;
  return [r.web ? 'Website only' : 'No contact yet'];
}
function facetsOf(r) {
  const f = { State: [stateWord(r)], Reach: reachOf(r), ...(r.facets || {}) };
  if (r.project !== JOBS) f.Calls = [r.call ? CALL[r.call.state][2] : 'No number'];
  if (r.chance && !f.Chance) f.Chance = [`${(CHANCE[r.chance] || [r.chance])[0]} chance`];
  if (r.segment && !f.Type) f.Type = [r.segment];
  const town = (r.town || '').split(/[·,]/)[0].trim();
  if (town && !f.Where && !f.Town) f.Town = [town];
  if ('posted' in r) { if (r.posted) f.Posted = [r.posted === 'unknown' ? 'Date unknown' : postedAge(r.posted)]; }
  else if (r.touched && !f.Age) f.Age = [ageOf(r.touched)];
  return f;
}
const POSTED = ['This week', 'This month', '1-3 months', 'Older', 'Date unknown'];
function postedAge(when) {
  const days = (Date.now() - +new Date(when)) / 864e5;
  return POSTED[days < 7 ? 0 : days < 31 ? 1 : days < 92 ? 2 : 3];
}
const AGES = ['Today', 'This week', 'This month', 'Older'];
function ageOf(when) {
  const days = (Date.now() - +new Date(when)) / 864e5;
  return AGES[days < 1 ? 0 : days < 7 ? 1 : days < 31 ? 2 : 3];
}
const ORDER = {
  get Age() { return AGES; }, get Posted() { return POSTED; },
  get State() { return [...Object.values(BAND).map((x) => x[1]), "Ad closed: don't send", 'Ad closed: skip it']; },
  Reach: Object.keys(REACH_IC), Calls: [...Object.values(CALL).map((x) => x[2]), 'No number'],
  get AI() { return [...Object.values(AI).map((x) => x[1]), 'Not rated']; }, Chance: ['High chance', 'Medium chance', 'Low chance'] };
function facetList(rows) {  // [name, [[value, count]...]] for filters that split these rows into 2-14 useful parts
  const out = {};
  for (const r of rows) for (const [k, vs] of Object.entries(facetsOf(r))) for (const v of [].concat(vs)) {
    out[k] = out[k] || {};
    out[k][v] = (out[k][v] || 0) + 1;
  }
  return Object.entries(out).map(/** @returns {[string, [string, number][]]} */ ([k, m]) => [k, Object.entries(m).sort((a, b) => ORDER[k] ? ORDER[k].indexOf(a[0]) - ORDER[k].indexOf(b[0]) : b[1] - a[1])])
    .filter(([k, vals]) => st.facets[k] || (vals.length >= 2 && vals.length <= 14 && vals[0][1] < rows.length));
}
const facetOk = (r, skip) => Object.entries(st.facets).every(([k, v]) => k === skip || !v || [].concat(facetsOf(r)[k] || []).includes(v));
function baseRows() {
  const q = norm(st.q).trim(), g = stageNow();
  return data.leads.filter((r) => inProject(r) && (!!q || stageOf(r) === g) &&  // a search looks in every stage
    (!q || norm([r.name, r.town, r.segment, r.know, r.next, r.person].join(' ')).includes(q)));
}
const STATUS_RANK = ['client', 'meeting', 'replied', 'sent', 'drafted', 'in progress', 'not contacted', 'rejected', 'dropped'];
const dated = (x) => (x && x !== 'unknown' ? x : '');
const CRANK = (r) => ({ high: 3, mid: 2, low: 1 })[r.chance] || 0;
const mailOf = (r) => ((r.detail || []).find((x) => x.mail) || {}).mail;
/** @type {[string, string, ((a: any, b: any) => number) | null, (rows: any[]) => boolean][]} */  // rows are free-form JSON from /api/outreach
const SORTS = [
  ['', 'Next move first', null, () => true],
  ['new', 'Newest ad', (a, b) => dated(b.posted).localeCompare(dated(a.posted)), (rows) => rows.some((r) => dated(r.posted))],
  ['recent', 'Recently active', (a, b) => (b.touched || '').localeCompare(a.touched || ''), () => true],
  ['chance', 'Best chance', (a, b) => CRANK(b) - CRANK(a), (rows) => rows.some((r) => r.chance)],
  ['ai', 'Most AI', (a, b) => ((AI[b.ai] || [-1])[0]) - ((AI[a.ai] || [-1])[0]), (rows) => rows.some((r) => r.ai)],
];
function leadRows() {
  const rows = baseRows().filter((r) => facetOk(r));
  const by = (SORTS.find(([k]) => k === st.sort) || [])[2];
  if (by) rows.sort((a, b) => by(a, b) || (b.touched || '').localeCompare(a.touched || ''));
  // next move first: a written mail before an idea, a firm with a chance before one without, the newest within
  else rows.sort((a, b) => STATUS_RANK.indexOf(a.status) - STATUS_RANK.indexOf(b.status) || Number(!!mailOf(b)) - Number(!!mailOf(a))
    || CRANK(b) - CRANK(a) || (b.touched || '').localeCompare(a.touched || ''));
  return rows;
}
const optOn = (key, v) => key === '_sort' ? (st.sort || '_default') === v : key === '_list' ? st.project === v : (st.facets[key] || '') === v;
// a filter: one compact dropdown showing what is picked; a tap opens its options with counts
function fselect(key, label, icon, current, glyph, options, pick) {
  const open = st.openFacet === key;
  const btn = h('button', { type: 'button', class: `fbtn${current ? ' on' : ''}${open ? ' open' : ''}`, 'data-k': `filter:${key}`, 'aria-expanded': String(open),
    onclick: (e) => { e.stopPropagation(); st.openFacet = open ? '' : key; refreshFacets(); } },
  ic(icon), h('span', { class: 'fl' }, label), current ? h('span', { class: 'fval' }, glyph, current) : h('span', { class: 'fany' }, 'All'), ic('down'));
  const pop = open ? h('div', { class: 'fpop', role: 'listbox', onclick: (e) => e.stopPropagation() },
    options.map(([v, word, g, n, off]) => h('button', { type: 'button', class: `fopt${optOn(key, v) ? ' on' : ''}`, 'data-k': `filter:${key}`, disabled: !!off,
      onclick: () => { st.openFacet = ''; pick(v); st.shown = STEP; renderList(); refreshFacets(); } },
    g || h('span', { class: 'ic' }), h('span', { class: 'fw' }, word), n == null ? null : h('b', null, String(n))))) : null;
  if (pop) requestAnimationFrame(() => {  // keep the open list on screen near the right edge
    const r = pop.getBoundingClientRect(), over = r.right - (window.innerWidth - 12);
    if (over > 0) pop.style.left = `${-over}px`;
  });
  return h('div', { class: 'fsel' }, btn, pop);
}
const activeFilters = () => Object.values(st.facets).filter(Boolean).length + (st.sort ? 1 : 0);
function pickProject(id) {  // a stage with nobody in it for this list would show an empty page: the list's own first stage then
  st.project = id;
  const stage = st.stage && counts()[st.stage] ? st.stage : '';
  pick({ stage });
}
function listPicker() {  // which lead list is shown, always at hand above the rows (the bars that also pick it sit far below on a phone)
  const ps = data.projects.filter((p) => p.leads).sort((a, b) => b.leads - a.leads);
  if (ps.length < 2) return null;
  const dot = (id) => h('i', { class: 'pdot', style: `--pc:${pcolor(id)}` });
  return fselect('_list', 'List', 'layers', st.project ? pname(st.project) : '', st.project ? dot(st.project) : null,
    [['', 'All lists', null, data.leads.length], ...ps.map((p) => [p.id, p.name, dot(p.id), p.leads])], pickProject);
}
function facetBar() {
  if (!st.filters && !activeFilters()) return h('div', { class: 'facets' }, listPicker());
  const base = baseRows();
  const list = facetList(base);
  const sorts = SORTS.filter(([, , , show]) => show(base));
  const sortWord = (sorts.find(([k]) => k === st.sort) || sorts[0])[1];
  return h('div', { class: 'facets' }, listPicker(),
    fselect('_sort', 'Sort', 'sort', st.sort ? sortWord : '', null, sorts.map(([k, word]) => [k || '_default', word, null, null]),
      (v) => { st.sort = v === '_default' ? '' : v; }),
    list.map(([k, vals]) => {
      const here = base.filter((r) => facetOk(r, k));  // counts as they would be with this filter changed
      const cur = st.facets[k] || '';
      return fselect(k, k, FACET_IC[k] || 'target', cur, cur ? valueGlyph(k, cur) : null,
        [['', 'All', null, here.length], ...vals.map(([v]) => {
          const n = here.filter((r) => [].concat(facetsOf(r)[k] || []).includes(v)).length;
          return [v, v, valueGlyph(k, v), n, !n && cur !== v];
        })],
        (v) => { st.facets = { ...st.facets, [k]: v }; });
    }),
    activeFilters() ? h('button', { type: 'button', class: 'fclear', 'data-k': 'filters',
      onclick: () => { st.facets = {}; st.sort = ''; st.openFacet = ''; st.shown = STEP; renderList(); refreshFacets(); } }, ic('x'), 'Clear') : null);
}
document.addEventListener('click', () => { if (st.openFacet) { st.openFacet = ''; refreshFacets(); } });
document.addEventListener('keydown', (e) => {  // one Escape closes the dropdown only, the open lead stays
  if (e.key === 'Escape' && st.openFacet) { e.stopPropagation(); st.openFacet = ''; refreshFacets(); }
});
function filterToggle() {
  const n = activeFilters();
  return h('button', { type: 'button', class: `ftog${st.filters || n ? ' on' : ''}`, 'data-k': 'filters', 'aria-expanded': String(st.filters || !!n),
    onclick: () => { st.filters = !st.filters; refreshFacets(); } }, ic('filter'), n ? h('b', null, String(n)) : 'Filter');
}
/** Drawing again replaces the button he pressed: `draw`, then the keyboard goes back to the button with the same `data-k`. */
function keepingFocus(draw) {
  const key = document.activeElement?.closest('[data-k]')?.getAttribute('data-k');
  draw();
  if (key) /** @type {HTMLElement | null} */ (document.querySelector(`[data-k="${CSS.escape(key)}"]`))?.focus({ preventScroll: true });
}
const refreshFacets = () => keepingFocus(drawFacets);
function drawFacets() {
  const old = document.querySelector('.facets');
  if (old) old.replaceWith(facetBar());
  const t = document.querySelector('.ftog');
  if (t) t.replaceWith(filterToggle());
  writeHash();
}

// ------------------------------------------------------------ leads: the page

const pick = (patch) => { Object.assign(st, { shown: STEP, facets: {}, sort: '', openFacet: '', lead: '' }, patch); render(); };

function funnel() {
  const n = counts(), g = stageNow();
  const max = Math.log(Math.max(...Object.values(n)) + 1) || 1;
  return h('div', { class: 'fun', role: 'tablist', 'aria-label': 'Stages', 'data-total': String(data.leads.filter(inProject).length) },
    STAGES.map(([k, word, col], i) => h('button', { type: 'button', role: 'tab', 'aria-selected': String(g === k), class: `fs${g === k ? ' on' : ''}`, 'data-k': `stage:${k}`,
      style: `--sc:${col};--i:${i};--w:${Math.round(14 + 86 * Math.log(n[k] + 1) / max)}`, onclick: () => pick({ stage: k }) },
    h('b', null, String(n[k])), h('span', null, word), h('i'))),
    h('button', { type: 'button', class: `fout${g === 'out' ? ' on' : ''}`, 'data-k': 'stage:out', onclick: () => pick({ stage: 'out' }) }, h('b', null, String(n.out)), ' dropped'));
}

const isBusy = (r) => !!r.agent && r.agent.status !== 'done';
/** The next step most of these rows share: said once over the list, so a row's own step is the one he sees.
 * @param {any[]} rows @returns {[string, number] | null} the step and how many rows share it */
function sharedNext(rows) {
  const n = /** @type {Record<string, number>} */ ({});
  for (const r of rows) if (r.next && !isBusy(r) && stageOf(r) !== 'new') n[r.next] = (n[r.next] || 0) + 1;
  const top = Object.entries(n).sort((a, b) => b[1] - a[1])[0];
  if (!top || top[1] < 5 || top[1] <= rows.length / 2) return null;
  return [top[0], rows.filter((r) => !isBusy(r) && r.next === top[0]).length];  // a new lead with that step shows no line of its own either
}

/** A job board's town field drags its ad text along ("Ostrava – Hrabová | Možnost občasné práce …"): the place is what stands before it. */
const townOf = (r) => (r.town || '').split('|')[0].trim();

function leadRow(r, i, shared = '') {
  const id = r.id, g = stageOf(r);
  const busy = isBusy(r);
  return h('button', { type: 'button', class: `lr${st.lead === id ? ' on' : ''}`, 'data-id': id,
    style: `--pc:${pcolor(r.project)};--i:${Math.min(i, 16)}`, onclick: () => { if (st.lead === id) closeLead(); else openLead(r); } },
  avatar(r.name, r.web),
  h('span', { class: 'lb' },
    h('span', { class: 'ln' }, r.name),
    // the role or trade first: on a phone the line is cut, and the town was all that was left of it
    h('span', { class: 'ls', title: [r.segment, r.town].filter(Boolean).join(' · ') }, [r.segment, townOf(r)].filter(Boolean).join(' · ') || r.group || pname(r.project)),
    rowLine(r, g, busy, shared)),
  rowEdge(r, g));
}
/** The agent on it, else the next step; a found firm says what we saw there, so he can choose without opening it.
 * Under a shared step only the rows that share it stay silent, else a lead with no step reads as one of them. */
function rowLine(r, g, busy, shared) {
  if (busy) return h('span', { class: 'lx busy' }, h('em', null, 'Agent'), r.agent.waiting ? 'An agent needs you' : 'An agent is on it');
  const saw = g === 'new' ? (r.know || '').replace(/^site(?: \d+\/100)?:\s*/i, '') : '';
  if (saw) return h('span', { class: 'lx why' }, cap(saw));
  const own = g === 'new' ? '' : r.next;
  const next = shared ? (r.next === shared ? '' : r.next || 'None yet') : own;
  return next ? h('span', { class: 'lx' }, h('em', null, 'Next'), next) : null;
}
function rowEdge(r, g) {  // the right edge: the stage while searching (a search looks in every stage), the age, the chance
  const chance = CHANCE[r.chance];
  return h('span', { class: 'lr-r' }, st.q.trim() ? h('span', { class: 'lstage', style: `--sc:${SCOL[g]}` }, SWORD[g]) : null,
    h('span', { class: 'lage', title: r.touched ? `Last touched ${dayMonth(r.touched)}` : '' }, ageOfDay(r.touched)),
    chance ? h('span', { class: 'lch', title: `${chance[0]} chance` }, meter(r.chance), chance[0]) : null,
    r.call ? callChip(r.call) : null);
}
function callChip(c) {
  const [col, icon, word] = CALL[c.state];
  return h('span', { class: 'lcall', style: `--cl:${col}`, title: c.why }, ic(icon), word);
}

function renderList() {
  const box = $('list');
  if (!box) return;
  const rows = leadRows();
  const pages = document.querySelector('.pager');
  if (pages) pages.replaceWith(pager());  // a search, sort or filter changes what comes next
  const note = $('lnote');
  if (note) note.textContent = rows.length === 1 ? '1 firm' : `${rows.length} firms`;
  const same = sharedNext(rows);
  box.replaceChildren(...(rows.length ? [
    ...(same ? [h('p', { class: 'lsame' }, h('em', null, 'Next'), same[0], h('span', null, same[1] === rows.length ? 'for all of them' : `for ${same[1]} of ${rows.length}`))] : []),
    ...rows.slice(0, st.shown).map((r, i) => leadRow(r, i, same ? same[0] : ''))]
    : [h('p', { class: 'none' }, st.q || activeFilters() ? 'No lead matches.' : `Nothing here${st.project ? ` for ${pname(st.project)}` : ''}.`)]));
  if (rows.length > st.shown) box.append(h('button', { type: 'button', class: 'lmore', onclick: () => { st.shown += STEP * 2; renderList(); } },
    `Show more (${rows.length - st.shown} left)`));
}

function leftColumn() {
  const inp = h('input', { type: 'search', id: 'q', placeholder: 'Search leads', value: st.q, autocomplete: 'off', 'aria-label': 'Search leads' });
  inp.addEventListener('input', () => { st.q = inp.value; st.shown = STEP; renderList(); refreshFacets(); });
  return h('section', { class: 'tcol' },
    h('div', { class: 'lhead' },
      h('label', { class: 'lsearch' }, ic('search'), inp),
      filterToggle(),
      h('span', { class: 'lnote', id: 'lnote' })),
    facetBar(),
    h('div', { class: 'tscroll' }, h('div', { class: 'list', id: 'list' })));
}

// Up next: the one lead to act on now. Ready, the mail written and a way to reach them first.
const rowsOf = (r) => (r.detail || []).flatMap((x) => x.rows || []);
const addressIn = (text) => (/[\w.+-]+@[\w-]+(?:\.[\w-]+)+/.exec(text || '') || [''])[0];  // "Ann Lee <ann@firm.cz>" -> ann@firm.cz
const emailOf = (r) => addressIn(mailOf(r)?.to) || addressIn(rowsOf(r).find((y) => /^mailto:/.test(y.url || ''))?.url);
const formOf = (r) => mailOf(r)?.where?.match(/https?:\/\/\S+/)?.[0] || '';
/** A firm that said no has no number to tap, also in details kept from before it said so. */
function silence(r) {
  if (r.call?.state !== 'no') return;
  r.detail = (r.detail || []).map((x) => (x.rows ? { ...x, rows: x.rows.map((y) => (/^tel:/.test(y.url || '') ? { ...y, url: '' } : y)) } : x));
}
function phoneOf(r) {  // the first number only, to call and to read: a row may name two
  const x = rowsOf(r).find((y) => /^tel:/.test(y.url || ''));
  if (!x) return null;
  const url = x.url.split(/[;,/]/)[0];
  return { url, text: x.text.split(/[,;(/]/)[0].trim() || url.slice(4) };
}
/** The number to offer as the next step: only where the firm said yes, or a call sells nothing (the job search). */
const dialOf = (r) => (!r.call || r.call.state === 'ok' ? phoneOf(r) : null);
function upNext() {
  const cand = data.leads.filter((r) => inProject(r) && stageOf(r) === 'ready' && !onHold(r) && !(r.agent && r.agent.status !== 'done'))
    .map((r) => [r, Number(!!mailOf(r)) * 2 + Number(!!(emailOf(r) || dialOf(r))) + CRANK(r) / 10]).sort((a, b) => b[1] - a[1]).map(([r]) => r);
  if (!cand.length) return null;
  const at = st.up % cand.length, u = cand[at];
  const mail = mailOf(u), email = emailOf(u), phone = dialOf(u);
  const line = mail ? (email ? `Mail is written · send it to ${email}` : 'Mail is written · find where to send it') : (u.next || 'Write the first message');
  const go = mail ? h('button', { type: 'button', class: 'btn pri', onclick: () => openLead(u, false, 'mail') }, 'Send the mail')
    : phone ? h('a', { class: 'btn pri', href: phone.url }, `Call ${phone.text}`)
      : h('button', { type: 'button', class: 'btn pri', onclick: () => openLead(u) }, 'Write it');
  const group = u.group || pname(u.project);
  return h('div', { class: 'upn', style: `--pc:${pcolor(u.project)}` },
    h('div', { class: 'upt' }, h('span', { class: 'pchip' }, h('span', { class: 'pav' }, initials(group)), group),
      h('span', { class: 'upl' }, 'Up next'), h('span', { class: 'upc' }, `${at + 1} of ${cand.length}`)),
    h('div', { class: 'upb' },
      h('div', { class: 'upm' }, h('h2', null, u.name), h('div', { class: 'upw' }, h('i', { class: 'upi' }), h('span', null, line))),
      h('div', { class: 'upa' }, go,
        h('button', { type: 'button', class: 'btn', onclick: () => openLead(u) }, 'Open'),
        cand.length > 1 ? h('button', { type: 'button', class: 'btn ghost', onclick: () => { st.up++; renderSide(); } }, 'Skip') : null)));
}

function unsentTile() {  // finished pitches that never went out, the longest wait first; job applications are one line
  const u = unsent(data.leads.filter(inProject), daysAgo);
  if (st.project === JOBS || !(u.count || u.held || u.jobs)) return null;  // the job search has its own Ready list
  const wait = (d) => d === null ? '' : d === 0 ? 'today' : d === 1 ? '1 day' : `${d} days`;
  const sub = [`${u.count === 1 ? 'pitch is' : 'pitches are'} finished and not sent`, u.days ? `the oldest last moved ${wait(u.days)} ago` : '',
    u.held ? `${u.held} more on hold` : ''].filter(Boolean).join(' · ');
  return h('section', { class: 'tile wide uns', 'aria-label': 'Finished, not sent' },
    h('div', { class: 'thead' }, h('span', { class: 'lab' }, 'Finished, not sent')),
    h('div', { class: 'tline' }, h('span', { class: `big ${u.count ? 'bad' : 'good'}` }, String(u.count)), h('span', { class: 'tsub' }, sub)),
    h('div', { class: 'unl' },
      u.items.map(({ lead: r, days }) => h('button', { type: 'button', class: 'unr', style: `--pc:${pcolor(r.project)}`, onclick: () => openLead(r) },
        avatar(r.name, r.web),
        h('span', { class: 'lb' }, h('span', { class: 'ln' }, r.name), h('span', { class: 'unx' }, r.next || 'No next step written: decide to send it or drop it')),
        h('span', { class: `und${(days || 0) >= 14 ? ' late' : ''}` }, wait(days)))),
      u.jobs ? h('button', { type: 'button', class: 'unr ung', onclick: () => pick({ project: JOBS, stage: 'ready' }) },
        h('span', { class: 'lb' }, h('span', { class: 'ln' }, `${pname(JOBS)}: ${u.jobs} application${u.jobs === 1 ? '' : 's'} not sent`)),
        h('span', { class: 'und' }, wait(u.jobDays))) : null));
}

function neverTile() {  // how much of the list nobody has written to yet, the stages as one bar
  const n = counts(), all = Object.values(n).reduce((a, b) => a + b, 0), g = stageNow();
  const segs = ['won', 'talk', 'sent', 'ready', 'new', 'out'].map((k) => ({ k, word: SWORD[k], col: SCOL[k], n: n[k] }));
  return h('div', { class: 'tile wide' },
    h('div', { class: 'tline' }, h('span', { class: n.new + n.ready ? 'big bad' : 'big' }, all ? `${Math.round(100 * (n.new + n.ready) / all)}%` : '–'),
      h('span', { class: 'tsub' }, all ? `of ${all} ${all === 1 ? 'firm' : 'firms'} never contacted` : 'no firms on the list yet')),
    h('div', { class: 'sbar2', role: 'img', 'aria-label': segs.map((x) => `${x.n} ${x.word}`).join(', ') },
      segs.filter((x) => x.n).map((x) => h('button', { type: 'button', class: `sg2${g === x.k ? ' on' : ''}`, 'data-k': `bar:${x.k}`, style: `--sc:${x.col};flex:${x.n} 0 0`,
        title: `${x.word}: ${x.n}`, 'aria-label': `${x.word}: ${x.n}`, onclick: () => pick({ stage: x.k }) }))));  // the counts stand in the funnel above
}

function waitTile() {  // open decision cards these lead groups wait on him for
  const rows = (data.waiting || []).filter((q) => !st.project || q.project === st.project);
  return h('div', { class: 'tile' },
    h('div', { class: 'thead' }, h('span', { class: 'lab' }, 'Sends to OK'), h('a', { class: 'tlink', href: '/decisions' }, 'Decisions', ic('arrow'))),
    h('div', { class: 'tline' }, h('span', { class: `big ${rows.length ? 'warn' : 'good'}` }, String(rows.length)),
      h('span', { class: 'tsub' }, rows.length ? (rows.length === 1 ? 'send needs your OK' : 'sends need your OK') : 'nothing waits on you')),
    rows.length ? h('div', { class: 'wl' }, rows.slice(0, 3).map((q) => h('a', { class: 'wq', href: `/decisions#/q/${q.id}`, style: `--pc:${pcolor(q.project)}` },
      h('i'), h('span', null, q.question), ic('arrow'))),
    rows.length > 3 ? h('a', { class: 'wmore', href: '/decisions' }, `+ ${rows.length - 3} more`) : null) : null);
}

function whereTile() {  // leads per project: the bars are the project filter
  const ps = data.projects.filter((p) => p.leads).sort((a, b) => b.leads - a.leads);
  const max = Math.max(1, ...ps.map((p) => p.leads));
  return h('div', { class: 'tile' },
    h('div', { class: 'thead' }, h('span', { class: 'lab' }, 'Where the leads are'),
      h('span', { class: 'tnote' }, st.project ? 'Tap again for all' : 'Tap one to filter')),
    h('div', { class: 'pbs' }, ps.map((p) => h('button', { type: 'button', class: `pb${st.project === p.id ? ' on' : st.project ? ' dim' : ''}`, 'data-k': `project:${p.id}`,
      style: `--pc:${pcolor(p.id)}`, onclick: () => pickProject(st.project === p.id ? '' : p.id) },
    h('span', null, p.name), h('span', { class: 'pbar' }, h('i', { style: `width:${Math.max(3, Math.round(100 * p.leads / max))}%` })), h('b', null, String(p.leads))))));
}

// the jobs that keep these lists fresh, each with its day (the hour it ran) and when it runs next: nothing updates unseen
const when = (t, ahead) => {
  if (!t) return ahead ? 'not scheduled' : 'never seen';
  const mins = Math.round(Math.abs(Date.now() / 1000 - t) / 60);
  const k = isoDay(t), hm = clock(t);
  if (mins < 60) return ahead ? `in ${mins} min` : `${mins} min ago`;
  return k === pragueToday() ? `today ${hm}` : k === pragueToday(1) ? `tomorrow ${hm}` : k === pragueToday(-1) ? `yesterday ${hm}` : dayMonth(t);
};
const FEED_WORD = { ok: ['OK', 'var(--good)'], running: ['Running now', 'var(--accent)'], failed: ['Failed', 'var(--bad)'],
  overdue: ['Overdue', 'var(--warn)'], gone: ['Gone', 'var(--bad)'], never: ['Never ran', 'var(--dim)'], unknown: ['Not seen', 'var(--dim)'] };
const feedIc = (job) => /scout|find|search/i.test(job) ? 'radar' : /check|watch/i.test(job) ? 'eye' : /mail|sent/i.test(job) ? 'mail' : 'refresh';
const hourOf = (t) => Number(clock(t).slice(0, 2));
function feedsTile() {
  const rows = (data.feeds || []).filter((f) => !st.project || f.project === st.project);
  if (!rows.length) return null;
  const ok = rows.filter((f) => ['ok', 'running'].includes(f.status)).length;
  const now = hourOf(Date.now() / 1000);
  return h('div', { class: 'tile wide' },
    h('div', { class: 'thead' }, h('span', { class: 'lab' }, 'Kept fresh by'),
      h('span', { class: 'tnote' }, h('b', { class: ok === rows.length ? 'good' : 'warn' }, String(ok)), ` of ${rows.length} healthy`),
      h('a', { class: 'tlink', href: '/machines#/jobs' }, 'All jobs', ic('arrow'))),
    h('div', { class: 'fgrid' }, rows.map((f) => {
      const [word, col] = FEED_WORD[f.status] || [f.status || 'Unknown', 'var(--dim)'];
      const ran = f.last_run ? hourOf(f.last_run) : -1;
      return h('a', { class: 'fnd', style: `--fc:${col}`, href: f.machine ? `/machines#/m/${encodeURIComponent(f.machine)}` : '/machines#/jobs', title: f.what },
        h('div', { class: 'fh' }, h('span', { class: 'fic' }, ic(feedIc(f.job))), h('b', null, f.job.replace(/-/g, ' ')),
          h('span', { class: 'fst' }, word), h('i', { class: 'fok' })),
        h('span', { class: 'fwhat' }, f.what),
        h('div', { class: 'day', 'aria-hidden': 'true' }, Array.from({ length: 24 }, (_, i) => h('span', { class: (i === ran ? 'run' : '') + (i === now ? ' now' : '') }))),
        h('div', { class: 'fwhen' }, h('span', null, `Ran ${when(f.last_run)}`), h('span', null, `next ${when(f.next_run, true)}`)));
    })));
}

function overview() {
  return h('aside', { class: 'side2' }, unsentTile(), upNext(), neverTile(), waitTile(), jobsHere() ? payTile({ ic, go: () => jobTab('pay') }) : null, whereTile(), feedsTile());
}
function renderSide() {
  const slot = $('side');
  if (!slot) return;
  const r = leadOf(st.lead);
  slot.replaceChildren(r ? leadPanel(r) : overview());
  document.body.classList.toggle('lead-open', !!r);
  for (const x of document.querySelectorAll('.lr')) x.classList.toggle('on', x.getAttribute('data-id') === st.lead);
}

// the job search's two tabs: the firms to write to, and what the work pays (outreach-pay.js)
const jobsHere = () => (!st.project || st.project === JOBS) && data.projects.some((p) => p.id === JOBS);
function jobTab(view) {
  Object.assign(st, { view, project: JOBS, stage: '', lead: '', q: '', facets: {}, shown: STEP });
  render();
  scrollTo(0, 0);
}
function jobTabs() {
  return h('div', { class: 'pay-tabs', role: 'tablist', 'aria-label': 'Job search' }, [['leads', 'building', 'Firms'], ['pay', 'chart', 'Pay']].map(([view, icon, word]) =>
    h('button', { type: 'button', role: 'tab', class: st.view === view ? 'on' : '', 'aria-selected': String(st.view === view), 'data-k': `jobs:${view}`, onclick: () => { if (st.view !== view) jobTab(view); } }, ic(icon), word)));
}

function renderLeads(v) {
  v.append(h('div', { class: 'bzw' },
    h('div', { class: 'bhead' }, h('h1', null, 'Who to reach'), st.project === JOBS ? jobTabs() : null, funnel()),
    h('div', { class: 'bz', onclick: (e) => { if (st.lead && !e.target.closest('button, a, input, textarea, label, .lpanel, .facets')) closeLead(); } },
      leftColumn(), h('div', { class: 'sideslot', id: 'side' }))));
  renderList();
  renderSide();
}

// ------------------------------------------------------------ one lead, everything we know

function openLead(r, quiet, focus) {
  st.lead = r.id;
  if (st.moving && st.moving.key !== r.id) st.moving = null;
  if (late || stageOf(r) !== stageNow() || !inProject(r)) {  // a lead opened from a link or Up next shows in its own list
    st.stage = stageOf(r);
    if (!inProject(r)) st.project = '';
    render();
  } else renderSide();
  if (!quiet) writeHash();
  const panel = document.querySelector('.lpanel .dscroll');
  if (panel) {
    panel.scrollTop = 0;
    const at = focus && panel.querySelector(`[data-kind="${focus}"]`);
    if (at) requestAnimationFrame(() => at.scrollIntoView({ behavior: 'smooth', block: 'start' }));
  }
  const row = document.querySelector(`.lr[data-id="${st.lead}"]`);
  if (row) row.scrollIntoView({ block: 'nearest' });
}
function closeLead() {
  if (!st.lead) return;
  const row = $('side')?.contains(document.activeElement) ? st.lead : '';  // the keyboard goes back to the lead's row
  st.lead = '';
  st.moving = null;  // its note goes with the panel: an open one holds every refresh back
  if (late) render();
  else { writeHash(); renderSide(); }
  if (row) /** @type {HTMLElement | null} */ (document.querySelector(`.lr[data-id="${row}"]`))?.focus({ preventScroll: true });
}
addEventListener('keydown', (e) => { if (e.key === 'Escape' && !st.openFacet && st.lead) closeLead(); });
// go through the list without closing the lead: the buttons in the panel's foot, or the left and right arrow keys
function stepLead(by) {
  const rows = leadRows(), at = rows.findIndex((r) => r.id === st.lead), to = rows[at + by];
  if (at < 0 || !to) return;
  if (st.moving && (st.moving.note || st.moving.quote)) {  // words for the agent not handed over yet: back to them, never lost
    const box = /** @type {HTMLElement | null} */ (document.querySelector('.mv-note'));
    if (box) { box.focus(); return; }
  }
  if (st.moving) { st.moving = null; render(); }  // an empty ask closes, and what came in meanwhile is drawn
  if (at + by >= st.shown) { st.shown = at + by + STEP; renderList(); }
  openLead(to);
  document.querySelector('.lpanel')?.classList.add('still');  // it slid in once: no slide per step
}
addEventListener('keydown', (e) => {
  const by = { ArrowLeft: -1, ArrowRight: 1 }[e.key];
  if (!by || !st.lead || st.view !== 'leads' || st.openFacet || e.metaKey || e.ctrlKey || e.altKey || e.shiftKey || e.defaultPrevented) return;
  if (/** @type {HTMLElement} */ (e.target).closest?.('input, textarea, select, [contenteditable], dialog')) return;
  e.preventDefault();
  stepLead(by);
});
function pager() {
  const rows = leadRows(), at = rows.findIndex((r) => r.id === st.lead);
  if (at < 0 || rows.length < 2) return h('div', { class: 'pager' });  // the open lead is not in the list as filtered
  const go = (by, icon, word) => h('button', { type: 'button', class: 'btn sm pg', 'aria-label': `${word} lead`, title: `${word} lead (${by < 0 ? '←' : '→'})`, disabled: !rows[at + by],
    onclick: () => {
      stepLead(by);
      const again = /** @type {HTMLButtonElement | null} */ (document.querySelector(`.pager [aria-label="${word} lead"]`));
      if (again) again.focus({ preventScroll: true });
    } }, ic(icon));
  return h('div', { class: 'pager' }, go(-1, 'prev', 'Previous'), h('span', null, `${at + 1} of ${rows.length}`), go(1, 'next', 'Next'));
}

// the open roles of a lead, those in the chosen field first
function openRoles(r) {
  const rows = ((r.detail || []).find((x) => /open roles/i.test(x.title || '')) || { rows: [] }).rows;
  const f = st.facets.Field, a = st.facets.AI;
  return rows.filter((x) => x.live !== 'closed' && (!f || !x.field || x.field === f) && (!a || !x.ai || (AI[x.ai] || [])[1] === a));
}

// what kind of section a lead file holds, so each gets the shape that reads best
function kindOf(sec) {
  const t = sec.title || '', rows = sec.rows || [];
  if (sec.mail) return 'mail';
  if (/open roles/i.test(t) || rows.some((x) => x.fit || x.field || x.ai)) return 'roles';
  if (/(?:^sources)|(?:comes from)/i.test(t) || (rows.length && rows.every((x) => x.url && !x.label))) return 'links';
  if (/loses? them/i.test(t)) return 'loss';
  if (/walk-in check/i.test(t) || (rows.length && rows.every((x) => /^G\d$/.test(x.label || '')))) return 'gates';
  if (/not to offer|don.t offer/i.test(t)) return 'cross';
  if (/question/i.test(t)) return 'ask';
  if (/in numbers/i.test(t)) return 'stats';
  if (/^what we found/i.test(t)) return 'cells';
  if (/plan|offer/i.test(t)) return 'check';
  if (/found by|so far|history|how to/i.test(t) || (rows.length > 1 && rows.every((x) => /^\d/.test(x.label || '')))) return 'steps';
  return 'facts';
}
const ext = (url) => /^https?:/.test(url) ? { target: '_blank', rel: 'noopener' } : {};
const linked = (text, url) => url ? h('a', { href: url, ...ext(url) }, text) : text;
const gate = (text) => /^pass/i.test(text) ? 'good' : /^fail/i.test(text) ? 'bad' : 'mid';
const cap = (s) => s ? s[0].toUpperCase() + s.slice(1) : s;
function step(x, i) {  // a numbered step: "2 · Head office phone" reads as 2, its title, then what to do
  const m = (x.label || '').match(/^(\d+)\s*·\s*(.*)$/);
  const short = !m && x.label && x.label.length <= 8;
  const [tn, head, body] = m ? [m[1], m[2] || x.text, m[2] ? x.text : ''] : short ? [x.label, x.text, ''] : [String(i + 1), x.label || x.text, x.label ? x.text : ''];
  return h('div', { class: 'tr2' }, h('span', { class: 'tn' }, tn),
    h('div', null, h('b', null, head), body ? h('span', null, linked(body, x.url)) : null, x.note ? h('em', null, x.note) : null));
}
const SHAPES = {
  facts: (rows) => h('div', { class: 'kv' }, rows.map((x) => h('div', { class: 'kvr' }, h('span', { class: 'kic' }, labelIc(x.label)),
    h('div', null, x.label ? h('small', null, x.label) : null, x.url ? h('a', { href: x.url, ...ext(x.url) }, x.text) : h('span', null, x.text),
      x.note ? h('em', null, x.note) : null)))),
  steps: (rows) => h('div', { class: 'tl' }, rows.map(step)),
  check: (rows) => h('div', { class: 'ck' }, rows.map((x) => h('div', { class: 'ckr' }, h('span', { class: 'cki' }, ic('check')),
    h('div', null, x.label ? h('small', null, x.label) : null, h('b', null, x.text), x.note ? h('span', null, x.note) : null)))),
  cross: (rows) => h('div', { class: 'ck' }, rows.map((x) => h('div', { class: 'ckr no' }, h('span', { class: 'cki' }, ic('ban')),
    h('div', null, h('b', null, [x.label, x.text].filter(Boolean).join(': ')), x.note ? h('span', null, x.note) : null)))),
  ask: (rows) => h('div', { class: 'qs2' }, rows.map((x) => h('div', { class: 'q2' }, h('i', null, '?'), h('span', null, [x.label, x.text].filter(Boolean).join(': '))))),
  links: (rows) => h('div', { class: 'lk' }, rows.map((x) => h(x.url ? 'a' : 'div', { class: 'lkc', ...(x.url ? { href: x.url, ...ext(x.url) } : {}) },
    ic(x.url ? 'link' : 'file'), h('span', null, x.label ? h('b', null, `${x.label} `) : null, x.label || !x.url ? x.text : domainOf(x.url) || x.text)))),
  gates: (rows) => h('div', { class: 'gts' }, rows.map((x) => h('div', { class: `gt ${gate(x.text)}` }, h('b', null, x.label), h('span', null, x.text)))),
  loss: (rows) => h('div', { class: 'ls2' }, rows.map((x) => h('div', { class: 'lsc' }, ic('alert'),
    h('div', null, h('b', null, cap(x.label || x.text)), x.label && x.text ? h('span', null, x.text) : null)))),
  stats: (rows) => h('div', { class: 'stt' }, rows.map((x) => h('div', { class: 'st1' }, h('small', null, x.label),
    h('b', { class: x.text.length > 26 ? 'sm' : '' }, x.text), x.note ? h('span', null, x.note) : null))),
  cells: (rows) => h('div', { class: 'cells' }, rows.map((x) => h('div', { class: 'cell' }, x.label ? h('span', { class: 'cl' }, x.label) : null,
    h('span', { class: 'cx' }, x.text), x.note ? h('span', { class: 'cn' }, x.note) : null))),
};
function roleMeta(x) {
  const bits = [x.field ? h('span', { class: 'fld' }, x.field) : null, x.ai ? aiChip(x.ai) : null, x.fit ? h('span', { class: 'fitm' }, meter(x.fit), 'fit') : null,
    x.live === 'closed' ? h('span', { class: 'adclosed' }, ic('x'), `Closed${x.closed_since ? ` ${fmtDate(x.closed_since)}` : ''}`) : null,
    x.live === 'open' && x.checked ? h('span', { class: 'checked', title: 'The morning ad check found it still open' }, ic('refresh'), `Open, checked ${fmtDate(x.checked)}`) : null,
    x.posted ? h('span', { class: `posted${postedAge(x.posted) === POSTED[0] ? ' fresh' : ''}`, title: x.posted }, ic('clock'), `Posted ${fmtDate(x.posted)}`) : null,
    x.note ? h('span', null, x.note) : null].filter(Boolean);
  return bits.length ? h('span', { class: 'role-m' }, bits) : null;
}
function rolesShape(r, sec) {  // open roles: one card each, with how well it fits
  const keep = new Set(openRoles(r));
  const sorted = [...sec.rows].sort((a, b) => Number(keep.has(b)) - Number(keep.has(a)) || ((AI[b.ai] || [0])[0] - (AI[a.ai] || [0])[0]));
  return h('div', { class: 'rl' }, sorted.map((x) => h(x.url ? 'a' : 'div', { class: `rlc${keep.has(x) || !x.live ? '' : ' other'}`, ...(x.url ? { href: x.url, ...ext(x.url) } : {}) },
    h('span', { class: 'kic' }, ic(x.field ? fieldIc(x.field) : 'briefcase')),
    h('div', { class: 'rlb' }, h('b', null, x.label ? `${x.label}: ${x.text}` : x.text), roleMeta(x), x.ai_quote ? h('span', { class: 'role-q' }, x.ai_quote) : null),
    x.url ? ic('arrow', 'go') : null)));
}

// a mail ready to go: who, subject, the text as he will send it, and one tap to send or copy it
function mailShape(m, r) {
  const text = (m.body || '').replace(/\*\*([^*]+)\*\*/g, '$1');
  const formUrl = formOf(r);
  const copy = h('button', { type: 'button', class: 'btn sm pri' }, ic('copy'), h('span', null, 'Copy'));
  copy.onclick = async () => {
    const ok = await copyText((m.subject ? `${m.subject}\n\n` : '') + text);
    copy.lastChild.textContent = ok ? 'Copied' : 'Copy failed';
    setTimeout(() => { copy.lastChild.textContent = 'Copy'; }, 1800);
  };
  const to = addressIn(m.to);
  const mailto = to ? `mailto:${to}?subject=${encodeURIComponent(m.subject || '')}&body=${encodeURIComponent(text)}` : '';
  const meta = [['To', m.to], ['Attach', (m.attach || '').split('/').pop()]].filter(([, v]) => v);
  return h('div', { class: 'mail2' },
    h('div', { class: 'mfrom' }, h('i', null, ic('send')), h('span', null, h('b', null, 'You'), ' → ', r.name), copy),
    m.subject ? h('b', { class: 'msub' }, m.subject) : null,
    meta.length ? h('div', { class: 'mmeta' }, meta.map(([k, v]) => h('span', null, h('small', null, k), v))) : null,
    m.where && !formUrl ? h('span', { class: 'mw' }, m.where) : null,
    h('p', { class: 'mail-body' }, text),
    mailto || formUrl ? h('div', { class: 'mail-acts' },
      mailto ? h('a', { class: 'btn sm pri', href: mailto }, ic('send'), 'Open in Mail') : null,
      formUrl ? h('a', { class: 'btn sm pri', href: formUrl, target: '_blank', rel: 'noopener' }, ic('send'), 'Open the form') : null) : null,
    h('div', { class: 'mail-edit' }, movesFor(r, 'mail')));
}

function heroOf(r) {
  const email = emailOf(r), phone = phoneOf(r);
  const careers = rowsOf(r).find((x) => /career/i.test(x.label || '') && x.url);
  return h('div', { class: 'lhero' },
    avatar(r.name, r.web, 'big2'),
    h('div', { class: 'lhid' }, h('h2', null, r.name),
      h('div', { class: 'fi2' }, [[r.town, 'pin'], [r.segment, 'tag'], [r.group || pname(r.project), 'building']].filter(([t]) => t)
        .map(([t, icn]) => h('span', null, ic(icn), t)))),
    h('div', { class: 'acts2' },
      phone ? h('a', { class: 'ab', href: phone.url }, ic('phone'), phone.text) : null,
      email ? h('a', { class: 'ab', href: `mailto:${email}` }, ic('mail'), 'E-mail') : null,
      r.web ? h('a', { class: 'ab', href: r.web, target: '_blank', rel: 'noopener' }, ic('globe'), domainOf(r.web).slice(0, 30) || 'Website') : null,
      careers ? h('a', { class: 'ab', href: careers.url, ...ext(careers.url) }, ic('briefcase'), 'Careers') : null),
    h('button', { type: 'button', class: 'x', 'aria-label': 'Close', onclick: () => closeLead() }, ic('x')));
}
function signals(r, secs) {  // the stage with its progress, then up to four facts at a glance
  const g = stageOf(r), at = ORDER5.indexOf(g);
  const person = r.person && !/^not found$/i.test(r.person) ? r.person : '';
  const sigs = [
    person && ['user', 'Contact', person, ''],
    r.chance && ['target', 'Chance', h('span', { class: 'sgv' }, meter(r.chance), (CHANCE[r.chance] || [r.chance])[0]), ''],
    r.ai && ['spark', 'AI', (AI[r.ai] || [0, r.ai])[1], ''],
    mailOf(r) && ['mail', 'Mail', 'Drafted', 'ok'],
    !r.chance && secs.length > 1 && ['layers', 'Research', `${secs.length} sections`, ''],
    ['clock', 'Touched', r.touched ? fmtDate(r.touched) : 'never', ''],
  ].filter(Boolean).slice(0, 4);
  return h('div', { class: 'sig' },
    h('div', { class: 'sg stage', style: `--sc:${SCOL[g]}` }, h('div', { class: 'lab' }, ic('flag'), 'Stage'), h('b', { class: 'sc' }, bandWord(r)),
      h('div', { class: 'stg' }, ORDER5.map((_k, j) => h('i', { class: at < 0 ? '' : j < at ? 'on' : j === at ? 'now' : '' })))),
    sigs.map(([icn, label, v, cls]) => h('div', { class: 'sg' }, h('div', { class: 'lab' }, ic(icn), label), h('b', { class: cls }, v))));
}
function knowOf(r) {  // what we know: short findings as cards, a longer note as a quote
  if (!r.know) return null;
  const parts = r.know.replace(/^[a-z ]{2,12}:\s*/i, '').split(/;\s*/).map((t) => t.trim()).filter(Boolean);
  const src = r.source || {};
  if (parts.length >= 2 && parts.every((t) => t.length <= 70)) return h('div', { class: 'sec' }, h('div', { class: 'lab' }, 'What we found'),
    h('div', { class: 'ls2' }, parts.map((t) => h('div', { class: 'lsc' }, ic('alert'), h('div', null, h('b', null, cap(t)))))));
  return h('div', { class: 'sec' }, h('div', { class: 'lab' }, 'What we know'), h('div', { class: 'kq' }, r.know),
    src.label && !src.url && !src.link ? h('span', { class: 'srcl' }, src.label) : null);
}
function leadPanel(r) {
  const secs = (details ? r.detail || [] : []).filter((x) => x.mail || (x.rows || []).length).map((x, j) => ({ ...x, kind: kindOf(x), id: `ls${j}` }));
  const stats = secs.find((x) => x.kind === 'stats'), cells = secs.find((x) => x.kind === 'cells');
  const hi = [...(stats ? stats.rows.slice(0, 2).map((x) => ({ t: x.text, s: x.label, tc: 'var(--accent)' })) : []),
    ...(cells ? cells.rows.filter((x) => x.note).slice(0, 1).map((x) => ({ t: x.note, s: x.label, tc: 'var(--good)' })) : [])];
  const src = r.source || {};
  const srcLinks = [src.url && [src.label || 'Source', src.url], src.link && [src.url ? (src.path_label || 'Notes') : (src.label || 'Notes'), src.link]].filter(Boolean);
  const why = (icon, title, text) => h('div', { class: 'sec' }, h('div', { class: 'lab' }, ic(icon), title), h('div', { class: 'kq' }, text));
  return h('aside', { class: 'lpanel', style: `--pc:${pcolor(r.project)}`, 'aria-label': r.name },
    h('div', { class: 'dscroll' },
      heroOf(r),
      signals(r, secs),
      h('div', { class: 'nbox' }, h('span', { class: 'ni' }, ic('arrow')),
        h('div', null, h('div', { class: 'lab' }, 'Next step'), h('p', null, r.next || (stageOf(r) === 'out' ? 'Nothing: dropped' : 'No step set yet')),
          h('div', { class: 'ld-moves' }, movesFor(r, 'detail')))),
      h('div', { class: 'callslot' }, callBox(r)),
      hi.length ? h('div', { class: 'his' }, hi.map((x) => h('div', { class: 'hi', style: `--tc:${x.tc}` }, ic('spark'), h('b', null, x.t), h('span', null, x.s)))) : null,
      knowOf(r),
      r.ai && r.ai_why ? why('spark', `AI in this job: ${(AI[r.ai] || [0, r.ai])[1]}`, r.ai_why) : null,
      r.chance_why ? why('target', `Why the chance is ${(CHANCE[r.chance] || [r.chance])[0].toLowerCase()}`, r.chance_why) : null,
      secs.length > 2 ? h('nav', { class: 'snav', 'aria-label': 'Sections' }, secs.map((x) => h('button', { type: 'button',
        onclick: () => { const el = document.getElementById(x.id); if (el) el.scrollIntoView({ behavior: 'smooth', block: 'start' }); } },
      sectionIc(x.title), x.title))) : null,
      secs.map((x) => h('section', { class: 'lsec', id: x.id, 'data-kind': x.kind },
        h('h3', null, h('span', { class: 'hic' }, sectionIc(x.title)), x.title, (x.rows || []).length > 1 ? h('em', null, String(x.rows.length)) : null),
        x.kind === 'mail' ? mailShape(x.mail, r) : x.kind === 'roles' ? rolesShape(r, x) : SHAPES[x.kind](x.rows)))),
    h('div', { class: 'acts' }, pager(),
      srcLinks.map(([t, u]) => h('a', { class: 'btn sm src', href: u, title: t, ...ext(u) }, ic('link'), h('span', null, t))),
      h('button', { type: 'button', class: 'btn sm back', onclick: () => closeLead() }, 'Back to overview')));
}

// ------------------------------------------------------------ may he call them
// Where the number came from, what that means for a call with an offer, and what the firm itself said (hub/callrules.py).
// He writes the answer down here; the open note uses st.moving, so a refresh waits for it like for a move's note.
/** A note with words in it is open: back to it, so another tap never loses them. */
function typedNote() {
  if (!st.moving || !(st.moving.note || st.moving.quote)) return false;
  /** @type {HTMLElement | null} */ (document.querySelector('.lpanel .mv-note') || document.querySelector('.mv-note'))?.focus();
  return true;
}
function callBox(r) {
  if (!r.call) return null;
  const c = r.call, [col, icon] = CALL[c.state];
  const open = st.moving && st.moving.key === r.id && st.moving.where === 'call' ? st.moving : null;
  const ask = (say) => () => { if (typedNote()) return; st.moving = { key: r.id, where: 'call', say }; rerender(); /** @type {HTMLElement | null} */ (document.querySelector('.callbox .mv-note'))?.focus(); };
  const facts = [c.from ? `Number from: ${c.from}` : '', c.said ? `Noted ${dayMonth(c.at)}${c.note ? `: ${c.note}` : ''}` : ''].filter(Boolean);
  return h('div', { class: 'callbox', style: `--cl:${col}` }, h('span', { class: 'ni' }, ic(icon)),
    h('div', null, h('div', { class: 'lab' }, 'Calling them with an offer'), h('b', { class: 'cw' }, c.word), h('p', null, c.why),
      facts.map((t) => h('p', { class: 'cf' }, t)),
      c.said ? null : h('p', { class: 'cf' }, 'Asking by phone, e-mail or SMS counts as an offer too: ask in person or by letter. ',
        h('a', { href: c.rules, target: '_blank', rel: 'noopener' }, 'The rules (Czech)')),
      c.via ? null : open ? callNote(r, open) : h('div', { class: 'moves' },
        c.said === 'no' ? null : h('button', { type: 'button', class: 'mv', onclick: ask('no') }, ic('ban'), 'They said no'),
        c.said === 'yes' ? null : h('button', { type: 'button', class: 'mv', onclick: ask('yes') }, ic('check'), 'They said yes'),
        c.said ? h('button', { type: 'button', class: 'mv ghost', onclick: (e) => { if (!typedNote()) void saveCall(r, '', '', e.currentTarget); } }, 'Take it back') : null)));
}
function callNote(r, open) {
  const yes = open.say === 'yes';
  const go = h('button', { type: 'button', class: 'mv go', disabled: yes && !(open.note || '').trim(), onclick: () => saveCall(r, open.say, open.note || '', go) },
    ic(yes ? 'check' : 'ban'), yes ? 'Save their yes' : 'Never call them');
  const note = h('textarea', { class: 'mv-note', rows: '2', 'aria-label': 'Note', placeholder: yes ? 'Who said yes, when and how? (needed as proof)' : 'What did they say? (optional)',
    oninput: (e) => { open.note = e.target.value; go.disabled = yes && !open.note.trim(); } });
  note.value = open.note || '';
  return h('div', { class: 'mv-ask' }, note, h('div', { class: 'mv-row' }, go,
    h('button', { type: 'button', class: 'mv ghost', onclick: () => { st.moving = null; if (late) render(); else rerender(); } }, 'Cancel')));
}
async function saveCall(r, say, note, btn) {
  btn.disabled = true;
  const open = st.moving;
  try {
    await api('/api/outreach/call', { lead: r.id, say, note });
    if (st.moving === open) st.moving = null;  // else he opened another note meanwhile
    painted = '';
    if (say === 'no') {  // saved: the number goes now, whatever the reload does
      const now = leadOf(r.id) || r;
      now.call = { ...now.call, state: 'no', word: "Don't call", why: 'They said no.', said: 'no', note, at: Date.now() / 1000, via: '' };
      silence(now);
      if (!st.moving) renderSide();
    }
    await load();  // draws the list and the open lead again: the same number may sit on another firm's row
  } catch (e) { btn.disabled = false; showError(e); }
}

// ------------------------------------------------------------ next moves
// What the data says to do next (the list's reader offers them: no draft -> Write the draft, closed ad -> Drop it…).
// A tap asks once, with room for a note; the hub then files it for the task agent, and the lead shows that agent
// live (queued, working with its session, needs you, done) instead of the buttons.
function agentLine(a) {
  const link = `/#/task/${a.task}`;
  if (a.waiting) return h('a', { class: 'agent wait', href: link }, ic('bot'), h('span', null, h('b', null, 'Needs you'), a.note.replace(/^⏳\s*(Needs you:)?\s*/, '')), ic('arrow'));
  if (a.status === 'done') return h('a', { class: 'agent done', href: link }, ic('check'), h('span', null, h('b', null, 'Agent done'), a.note.replace(/^✅\s*/, '') || a.title), ic('arrow'));
  if (a.status === 'doing') {
    const sx = a.session;
    return h('a', { class: 'agent live', href: link }, h('i', { class: 'pulse' }), h('span', null, h('b', null, 'Agent working'),
      sx ? (sx.doing && !/^\$|^[\w-]+\(/.test(sx.doing) ? sx.doing : a.title) + (sx.machine ? ` · on ${sx.machine}` : '') : a.title), ic('arrow'));
  }
  if (a.handed) return h('a', { class: 'agent queued', href: link }, ic('bot'), h('span', null, h('b', null, 'Queued'), 'the agent starts within a minute'), ic('arrow'));
  return h('a', { class: 'agent wait', href: link }, ic('bot'), h('span', null, h('b', null, 'Back with you'), a.note || a.title), ic('arrow'));
}
function moveAsk(r, open) {
  const note = h('textarea', { class: 'mv-note', rows: '2', placeholder: open.ask || 'Anything the agent should know? (optional)',
    oninput: (e) => { st.moving.note = e.target.value; } });
  note.value = st.moving.note || '';
  const go = h('button', { type: 'button', class: 'mv go' }, ic('bot'), 'Hand to the agent');
  go.onclick = async (e) => {
    e.stopPropagation(); go.disabled = true; go.lastChild.textContent = 'Handing over…';
    try {
      await api('/api/outreach/move', { lead: r.id, move: open.id,
        note: (st.moving.quote ? `Change this part of the draft:\n> ${st.moving.quote.replace(/\n/g, '\n> ')}\n\n` : '') + note.value });
      st.moving = null; painted = ''; await load(); rerender();
    } catch (err) { go.disabled = false; go.lastChild.textContent = 'Try again'; go.title = err.message; showError(err); }
  };
  return h('div', { class: 'mv-ask', onclick: (e) => e.stopPropagation() },
    h('div', { class: 'mv-q' }, ic(open.icon || 'bot'), h('b', null, st.moving.quote ? 'Change this part' : open.label), h('span', null, 'An agent does it now and shows here; nothing is sent.')),
    st.moving.quote ? h('blockquote', { class: 'mv-quote' }, st.moving.quote) : null,
    note, h('div', { class: 'mv-row' }, go, h('button', { type: 'button', class: 'mv ghost', onclick: () => { st.moving = null; if (late) render(); else rerender(); } }, 'Cancel')));
}
function movesFor(r, where) {
  if (r.agent && r.agent.status !== 'done') return where === 'mail' ? null : agentLine(r.agent);
  // a move the agent just finished stays hidden until the lead's files show its result
  const moves = (r.moves || []).filter((m) => !(r.agent && r.agent.fresh && r.agent.move === m.id) && (where !== 'mail' || m.id === 'rewrite')
    && !(where === 'detail' && m.id === 'rewrite' && (r.detail || []).some((x) => x.mail)));  // the draft's own box offers it
  const done = r.agent && where !== 'mail' ? agentLine(r.agent) : null;
  if (!moves.length) return done;
  const open = st.moving && st.moving.key === r.id && st.moving.where === where ? moves.find((m) => m.id === st.moving.move) : null;
  if (open) return moveAsk(r, open);
  return h('div', { class: 'moves', onclick: (e) => e.stopPropagation() }, done,
    moves.map((m) => h('button', { type: 'button', class: `mv${m.primary ? ' go' : ''}`,
      onclick: () => { if (typedNote()) return; st.moving = { key: r.id, move: m.id, where }; rerender(); } }, ic(m.icon || 'bot'),
    where === 'mail' ? 'Change something…' : m.label)),
    where === 'mail' ? h('span', { class: 'mv-hint' }, 'or select a part of the text') : null);
}
function rerender() {  // the list and an open lead's moves, keeping the panel's scroll
  if (st.view !== 'leads') return;
  renderList();
  const d = document.querySelector('.lpanel');
  const r = d && leadOf(st.lead);
  if (!r) { renderSide(); return; }
  const slot = d.querySelector('.ld-moves');
  if (slot) slot.replaceChildren(movesFor(r, 'detail') || '');
  const calls = d.querySelector('.callslot');
  if (calls) calls.replaceChildren(callBox(r) || '');
  for (const x of d.querySelectorAll('.mail-edit')) x.replaceChildren(movesFor(r, 'mail') || '');
  const ask = /** @type {HTMLElement | null} */ (d.querySelector('.mail-edit .mv-note'));
  if (ask && st.moving && st.moving.where === 'mail' && st.moving.focus) { st.moving.focus = false; ask.focus(); ask.scrollIntoView({ block: 'center', behavior: 'smooth' }); }
}
// select a part of a draft: a chip offers to have the agent change just that part
let selChip = null;
function hideSelChip() { if (selChip) { selChip.remove(); selChip = null; } }
document.addEventListener('selectionchange', () => {
  const sel = document.getSelection();
  const text = sel && !sel.isCollapsed ? sel.toString().trim() : '';
  const body = text && sel.anchorNode && sel.anchorNode.parentElement && sel.anchorNode.parentElement.closest('.mail-body');
  const r = body && data && leadOf(st.lead);
  if (!r || !(r.moves || []).some((m) => m.id === 'rewrite') || (r.agent && r.agent.status !== 'done')) { hideSelChip(); return; }
  const box = sel.getRangeAt(0).getBoundingClientRect();
  hideSelChip();
  selChip = h('button', { type: 'button', class: 'sel-chip', style: `left:${Math.max(12, Math.min(innerWidth - 190, box.left + box.width / 2 - 85))}px;top:${Math.max(8, box.top - 46)}px`,
    onmousedown: (e) => e.preventDefault(),
    onclick: () => { if (typedNote()) { hideSelChip(); return; } st.moving = { key: r.id, move: 'rewrite', where: 'mail', quote: text.slice(0, 1200), focus: true }; hideSelChip(); rerender(); } },
  ic('pen'), 'Change this part');
  document.body.append(selChip);
});
addEventListener('scroll', hideSelChip, true);
let polling = 0;
function keepWatching() {  // while an agent works a lead, the page refreshes itself
  const busy = (data.leads || []).some((r) => r.agent && r.agent.status !== 'done');
  if (busy && !polling) polling = setInterval(() => { if (!document.hidden) void load(); }, 15000);
  if (!busy && polling) { clearInterval(polling); polling = 0; }
}

// ------------------------------------------------------------ research: the library

const KINDS = [['all', 'All'], ['research', 'Research'], ['plan', 'Plans'], ['report', 'Reports'], ['other', 'Other']];
const kindGroup = (k) => /research/i.test(k || '') ? 'research' : /plan|course|concept|study|interview|prep/i.test(k || '') ? 'plan'
  : /report|result|chart/i.test(k || '') ? 'report' : 'other';
const KIND_IC = { research: 'search', plan: 'flag', report: 'bars', other: 'file' };
const ofKind = () => data.research.filter((r) => st.kind === 'all' || kindGroup(r.kind) === st.kind);
function docCard(r, i, big) {
  const art = r.where === 'artifact';
  return h('a', { class: `cv${big ? ' big' : ''}`, href: r.link, ...(art || /^https?:/.test(r.link) ? { target: '_blank', rel: 'noopener' } : {}),
    style: `--pc:${pcolor(r.project)};--i:${Math.min(i, 12)}`, title: `${r.title} · ${r.kind || 'page'} · ${art ? 'Claude artifact' : 'file'}` },
  h('span', { class: 'ki' }, ic(KIND_IC[kindGroup(r.kind)])), h('h3', null, r.title),
  h('span', { class: 'cm' }, h('i'), h('span', { class: 'cp' }, pname(r.project)), h('span', null, '·'), r.date ? dayMonth(r.date) : 'no date'));
}
function renderResearch(v) {
  const all = data.research;
  const month = all.filter((r) => r.date && Date.now() - +new Date(`${r.date}T12:00`) < 30 * 864e5).length;
  const inp = h('input', { type: 'search', id: 'q', placeholder: 'Find a report… try a project, a town or a topic', value: st.q, autocomplete: 'off', 'aria-label': 'Find a report' });
  inp.addEventListener('input', () => { st.q = inp.value; renderShelves(); });
  v.append(h('div', { class: 'rs-page' },
    h('div', { class: 'bhead' }, h('h1', null, 'Library'),
      h('div', { class: 'bmeta' }, h('b', null, String(all.length)), ' reports and pages · ', h('b', { class: 'acc' }, String(month)), ' this month')),
    h('div', { class: 'rbar' },
      h('label', { class: 'rsearch' }, ic('search'), inp),
      h('div', { class: 'kseg', role: 'tablist' }, KINDS.map(([k, word]) => h('button', { type: 'button', role: 'tab', 'aria-selected': String(st.kind === k),
        class: st.kind === k ? 'on' : '', 'data-k': `kind:${k}`, onclick: () => { st.kind = k; render(); } },
      word, h('b', null, String(all.filter((r) => k === 'all' || kindGroup(r.kind) === k).length)))))),
    h('div', { class: 'rscroll', id: 'shelves' })));
  renderShelves();
}
function shelf(p, rs) {
  const open = st.open[p] || st.project === p;
  const toggle = st.project === p ? h('button', { type: 'button', onclick: () => { st.project = ''; render(); } }, 'All projects')
    : rs.length > 6 ? h('button', { type: 'button', onclick: () => { st.open = { ...st.open, [p]: !open }; renderShelves(); } }, open ? 'Show less' : `All ${rs.length} →`) : null;
  return h('div', { class: 'shelf', style: `--pc:${pcolor(p)}` },
    h('div', { class: 'sh' }, h('span', { class: 'pav' }, initials(pname(p))), h('h2', null, pname(p)), h('em', null, rs.length === 1 ? '1 page' : `${rs.length} pages`), toggle),
    h('div', { class: 'row6' }, (open ? rs : rs.slice(0, 6)).map((r, i) => docCard(r, i))));
}
function renderShelves() {
  const box = $('shelves');
  if (!box) return;
  const byK = ofKind();
  const q = norm(st.q).trim();
  if (q) {
    const hits = byK.filter((r) => (!st.project || r.project === st.project) && norm([r.title, pname(r.project), r.kind].join(' ')).includes(q));
    box.replaceChildren(h('div', { class: 'hitn' }, h('b', null, String(hits.length)), hits.length === 1 ? ' match' : ' matches'),
      hits.length ? h('div', { class: 'row6' }, hits.map((r, i) => docCard(r, i))) : h('p', { class: 'none' }, 'Nothing matches.'));
    return;
  }
  const groups = {};
  for (const r of byK) {
    groups[r.project] = groups[r.project] || [];
    groups[r.project].push(r);
  }
  const shelves = Object.entries(groups).filter(([p]) => !st.project || p === st.project).sort((a, b) => b[1].length - a[1].length);
  box.replaceChildren(...[
    st.project || !byK.length ? null : h('div', { class: 'shelf' }, h('div', { class: 'sh' }, h('h2', null, 'Latest'), h('em', null, 'the newest four')),
      h('div', { class: 'latest' }, byK.slice(0, 4).map((r, i) => docCard(r, i, true)))),
    ...shelves.map(([p, rs]) => shelf(p, rs)),
    shelves.length ? null : h('p', { class: 'none' }, 'Nothing here yet.')].filter(Boolean));
}

// ------------------------------------------------------------ the page

// the header's Business row (scripts/nav.py) holds Leads and Research of this page next to Money: it is the view switch
/** @returns {[HTMLAnchorElement, string][]} */
function viewLinks() {
  return [...document.querySelectorAll('nav.sys a[href^="/outreach#"]')].map((a) => [/** @type {HTMLAnchorElement} */ (a), a.getAttribute('href').split('#')[1]]);
}
function viewTabs() {
  for (const [a, v] of viewLinks()) {
    const on = v === (st.view === 'pay' ? 'leads' : st.view);  // the pay tab is part of the job search's leads
    a.classList.toggle('on', on);
    if (on) a.setAttribute('aria-current', 'page'); else a.removeAttribute('aria-current');
    const n = String((v === 'research' ? data.research : data.leads).length);
    const c = a.querySelector('.count') || a.appendChild(h('span', { class: 'count' }));
    c.textContent = n;
  }
}
function fitHeight() {  // the Leads board fills the window under the header; its columns scroll on their own
  const top = document.querySelector('.top');
  document.documentElement.style.setProperty('--top-h', `${top ? top.getBoundingClientRect().height : 64}px`);
}
addEventListener('resize', fitHeight);

function render() {
  if (!data) return;
  late = false;
  st.lead = (leadOf(st.lead) || (st.lead && fromOldLink(st.lead)) || { id: '' }).id;
  if (st.moving && st.moving.key !== st.lead) st.moving = null;  // the note's lead is no longer open
  writeHash();
  viewTabs();
  fitHeight();
  document.body.classList.toggle('leads-view', st.view === 'leads');
  keepingFocus(drawView);
}
function drawView() {
  const v = $('view');
  const keepFocus = document.activeElement && document.activeElement.id === 'q';
  const scrolls = [...v.querySelectorAll('.tscroll, .dscroll, .side2')].map((x) => x.scrollTop);
  v.replaceChildren();
  if (st.view === 'leads') {
    const want = leadOf(st.lead);
    if (want && !st.stage) st.stage = stageOf(want);  // a link to a lead opens its stage
    renderLeads(v);
  } else if (st.view === 'pay') renderPay(v, { ic, tabs: jobTabs(), changed: writeHash });
  else renderResearch(v);
  [...v.querySelectorAll('.tscroll, .dscroll, .side2')].forEach((x, i) => { x.scrollTop = scrolls[i] || 0; });
  if (keepFocus) { const q = /** @type {HTMLInputElement} */ ($('q')); q.focus(); q.setSelectionRange(q.value.length, q.value.length); }
}

// What a tap on a lead opens, loaded behind the list (it is over half of the data): lead id -> its sections.
let details = null;
function withDetails(d) {
  for (const r of d.leads) {
    if (details?.[r.id]) r.detail = details[r.id];
    silence(r);
  }
}
let asked = 0;  // an answer overtaken by a newer question is dropped
async function loadDetails() {
  const mine = ++asked;
  try {
    const got = (await api('/api/outreach?part=detail')).detail;
    if (mine !== asked) return;
    const open = leadOf(st.lead);
    const redraw = open && JSON.stringify(got[open.id]) !== JSON.stringify(details?.[open.id]);
    details = got;
    withDetails(data);
    if (redraw && st.moving) late = true;
    else if (redraw) renderSide();
  } catch { /* the list stands without them; the next load asks again */ }
}

async function load() {
  try {
    const d = await api('/api/outreach?part=list');
    void loadDetails();
    $('error').hidden = true;
    const s = JSON.stringify(d);
    if (s === painted) { keepWatching(); return; }
    if (st.moving) { data = d; painted = s; late = true; snap.set('outreach', d); withDetails(d); keepWatching(); return; }  // he is typing a note: redraw after
    painted = s;
    data = d;
    snap.set('outreach', d);
    withDetails(d);
    try { localStorage.removeItem('outreach.snap'); } catch { /* blocked */ }  // the key before shared.js's snap
    render();
    keepWatching();
  } catch (e) {
    showError(e);  // an old list on the screen must say that it is old
  }
}

readHash();
data = snap.get('outreach');
if (data?.leads?.some((r) => !r.id)) data = null;  // kept by an older page
try { render(); painted = data ? JSON.stringify(data) : ''; } catch { data = null; painted = ''; }  // a snapshot that no longer fits waits for fresh data
keepFresh(load, 60000, () => !st.moving);
void load();
for (const [a, v] of viewLinks()) a.addEventListener('click', (e) => {
  e.preventDefault();
  if (st.view === v) return;
  st.view = v; st.project = ''; st.stage = ''; st.lead = ''; st.q = ''; st.shown = STEP;
  render(); scrollTo(0, 0);
});
addEventListener('hashchange', () => { readHash(); render(); });
