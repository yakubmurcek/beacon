// Team: what each project's AI team is doing right now, in at most five plain words, the answer you'd give your manager
// at the coffee machine ("Animating the paywall"; his spec 2026-11-22 and 2026-12-14). Its sessions sit folded under
// the line as dots, one per helper (his note 2026-12-14: "much less detailed, just dots"); a tap lists them.
// Results and Projects now lead; Your asks sits under them, short.
// Projects untouched this week have no card and no line (his note 2026-12-15: the Resting line was useless).
// Reads GET /api/team (hub/studio.py).
// On top: the results strip, only what reached people (reach, users, paying, Kč, shipped, emails, calls), all with
// equal weight, for today / this week / this month. Reads GET /api/outcomes (hub/outcomes.py); fills itself.
import { $, api, h, keepFresh, num as fmtNum, snap } from './shared.js';
import { rankChip } from './rank-badge.js';
import { startLoose } from './loose.js';
import { shownValue, standIns } from './outcomes.js';

const REFRESH_MS = 15000;

// A product's card or one of the team's own tools.
const KIND = {
  update: { who: '👷', c: '#5b9dff' },
  hq: { who: '🧑‍💻', c: '#94a3b8' },
};
const AMBER = '#f5a524';

let data = snap.get('team2');
let shown = '';
let out = snap.get('outcomes1');
let period = (() => { try { return localStorage.getItem('hub.outcomes.period') || 'week'; } catch { return 'week'; } })();
let open = null;  // the card whose sources are shown
const PERIODS = [['today', 'Today'], ['week', 'This week'], ['month', 'This month']];
const MON = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];

function num(v, unit) {
  if (v == null) return '—';
  const s = Math.abs(v) >= 10000 ? (v / 1000).toFixed(v >= 100000 ? 0 : 1).replace(/\.0$/, '') + 'k' : fmtNum(v);
  return unit === 'kc' ? s + ' Kč' : s;
}
const kShort = (v) => (v >= 10000 ? Math.round(v / 1000) + 'k' : v >= 1000 ? (v / 1000).toFixed(1).replace(/\.0$/, '') + 'k' : String(v));
const BURN_WORD = { today: 'daily costs', week: 'costs so far this week', month: 'monthly costs' };
const dayShort = (d) => `${+d.slice(8, 10)} ${MON[+d.slice(5, 7) - 1]}`;

// one line under the number: a source that failed (orange); else one that reports late or is held back (grey);
// else that it is current
function ageLine(c) {
  const bad = c.parts.filter((p) => p.state === 'down');
  if (bad.length) return { warn: true, text: bad.map((p) => `${p.short || p.label}: ${p.age}`).join(' · ') };
  const held = c.parts.filter((p) => p.ok && p.counted === false && p.value).map((p) => `${p.short || p.label} not cashable yet`);
  const late = c.parts.filter((p) => p.state === 'late' || /^(through|counted)/.test(p.age)).map((p) => p.age);
  // a current number needs no line: only what is late or held back is worth reading
  return { warn: false, text: [...held, ...oneRange([...new Set(late)])].join(' · ') };
}

// Two sources a day apart read as one range: "through 21 Dec · through 22 Dec" -> "through 21–22 Dec".
function oneRange(ages) {
  const days = ages.map((a) => /^through (\d{1,2}) ([A-Z][a-z]{2})$/.exec(a));
  if (ages.length < 2 || days.some((d) => !d) || new Set(days.map((d) => d?.[2])).size > 1) return ages;
  const n = days.map((d) => Number(d?.[1]));
  if (Math.max(...n) - Math.min(...n) > 1) return ages;  // further apart it would hide that one source is behind
  return [`through ${Math.min(...n)}–${Math.max(...n)} ${days[0]?.[2]}`];
}

// A period the platforms haven't reported yet (nothing known above 0) still says something: their newest day (or 7 days), dated.
function stand(c) {
  const lp = standIns(c);
  if (!lp) return null;
  const span = (l) => (l.from === l.to ? dayShort(l.to) : `${dayShort(l.from)}–${dayShort(l.to)}`);
  return { value: shownValue(c), parts: lp.map((p) => `${p.short || p.label} ${num(p.last.value, p.unit)}`),
    when: [...new Set(lp.map((p) => span(p.last)))].join(' · ') };
}

// under the number: the dates of the stand-in numbers, else the last ship before an empty period, else ageLine
function cardAge(c, st) {
  if (st) return { warn: false, text: `newest: ${st.when}` };
  if (c.last) return { warn: false, text: `last: ${c.last.what}, ${dayShort(c.last.day)}` };
  return ageLine(c);
}

function partsLine(c, st, parts) {
  if (st) return st.parts.join(' · ');
  if (parts.length) return parts.join(' · ');
  if (c.value != null) return '';  // the 0 above already says none
  return c.parts.some((p) => p.state === 'down') ? 'not read' : 'not reported yet';
}

function card(c) {
  const parts = c.parts.filter((p) => p.ok && p.value && p.counted !== false).map((p) => `${p.short || p.label} ${num(p.value, p.unit)}`);
  const st = stand(c);
  const age = cardAge(c, st);
  const under = partsLine(c, st, parts);
  const isOpen = open === c.key;
  let bar = null;
  if (c.key === 'money' && c.burn && c.value != null) {  // no amount read: no bar, or the line would start with "of"
    const pct = Math.min(100, Math.max(c.value ? 2 : 0, ((c.value || 0) / c.burn.low) * 100));
    bar = h('div', { class: 'burn' },
      h('div', { class: 'burn-track' }, h('i', { style: `width:${pct}%` })),
      h('span', null, `of ${kShort(c.burn.low)}–${kShort(c.burn.high)} Kč ${BURN_WORD[period] || ''}`));
  }
  return h('button', { class: 'res' + (c.value ? ' has' : '') + (isOpen ? ' open' : ''), type: 'button', 'aria-expanded': String(isOpen),
    onclick: () => { open = isOpen ? null : c.key; renderResults(); } },
    h('span', { class: 'res-label' }, h('i', { 'aria-hidden': 'true' }, c.icon), c.label),
    h('span', { class: 'res-num' + (c.value == null ? ' none' : '') + (st ? ' old' : '') }, num(st ? st.value : c.value, c.unit)),
    bar,
    under ? h('span', { class: 'res-parts' }, under) : null,
    age.text ? h('span', { class: 'res-age' + (age.warn ? ' warn' : '') }, age.text) : null);
}

function detail(c) {
  const rows = c.parts.map((p) => h('li', { class: p.ok ? '' : 'down' },
    h('span', { class: 'd-what' }, p.label),
    h('b', { class: p.counted === false ? 'not-counted' : null }, p.ok ? num(p.value, p.unit) : 'not read'),
    h('a', { href: p.link, target: p.link.startsWith('/') ? null : '_blank', rel: 'noopener' }, p.source + ' ↗'),
    h('span', { class: 'd-age' }, p.age)));
  const items = (c.items || []).slice(0, 12).map((x) => h('li', null, h('span', { class: 'd-day' }, dayShort(x.day)), x.what));
  const note = { money: 'App Store proceeds after Apple\'s cut, bank inflows except his own transfers, and his half of the Robux at Roblox\'s cash-out rate once 30,000 R$ can be cashed out.',
    paying: 'People who paid: App Store purchases and subscriptions, Roblox buyers (counted per day: someone who buys on two days counts twice).',
    reach: `Views of his own TikTok videos, ${window.BEACON.game} visits, App Store listing impressions.`,
    shipped: 'What went live: App Store versions, Roblox updates, sites deployed to production (Vercel, Cloudflare; not a timer\'s daily refresh), his TikTok videos.',
    users: 'New people: Roblox first-time players, App Store first downloads. Roblox reports about 2 days late, Apple 1; until a day is in, the card shows their newest days.' }[c.key];
  return h('div', { class: 'res-detail' },
    h('div', { class: 'd-head' }, h('b', null, `${c.icon} ${c.label}`), note ? h('span', null, note) : null),
    h('ul', { class: 'd-parts' }, rows),
    items.length ? h('ul', { class: 'd-items' }, items) : null);
}

function renderResults() {
  const box = $('results');
  if (!box || !out) return;
  const p = out.periods[period] || out.periods.week;
  const cards = p.cards;
  const sel = cards.find((c) => c.key === open);
  const mins = out.collected_at ? Math.round((Date.now() / 1000 - out.collected_at) / 60) : null;
  box.replaceChildren(...[  // replaceChildren would print a null
    h('div', { class: 'res-top' },
      h('h1', null, 'Results'),
      h('nav', { class: 'period', 'aria-label': 'Period' }, PERIODS.map(([k, label]) => h('button', { type: 'button', class: k === period ? 'on' : null,
        'aria-pressed': String(k === period), onclick: () => { period = k; try { localStorage.setItem('hub.outcomes.period', k); } catch { /* blocked */ } renderResults(); } }, label)))),
    out.stale ? h('p', { class: 'res-stale' }, mins == null ? '⚠️ No numbers have come in yet: the rank collector has not reported'
      : `⚠️ Numbers last came in ${mins < 120 ? mins + ' min' : Math.round(mins / 60) + ' h'} ago: the rank collector stopped`) : null,
    // the open card's sources right under its own row (the grid backfills the row around it)
    h('div', { class: 'res-grid' }, cards.flatMap((c) => (c === sel ? [card(c), detail(c)] : [card(c)])))].filter(Boolean));
}

// A running task's own plan (hub/progress.py): one thin bar, a segment per step, and the step words. One bar per card,
// for the job worked last, under that job's title so the bar says what it measures (two bars in one card read as noise,
// his note 2026-11-23); another running job on the project is one plain line under it.
function job(j) {
  const now = j.steps[j.at];
  const left = j.left === 'waiting for you' ? 'Waiting for you'
    : j.left ? `⏱️ ${j.left} left${j.first_guess ? ' (first guess)' : ''}` : null;
  return h('div', { class: 'job' },
    // the title opens the task itself: what it is, why, and whether it finished (task 2407)
    j.task ? h('a', { class: 'job-title', href: `/tasks#/task/${j.task}` }, j.title) : h('span', { class: 'job-title' }, j.title),
    h('div', { class: 'job-bar', role: 'img', 'aria-label': `Step ${j.at + 1} of ${j.steps.length}` },
      j.steps.map((_, i) => h('i', { class: i < j.at ? 'done' : i === j.at ? 'now' : null }))),
    h('span', { class: 'job-step' }, h('b', null, `Step ${j.at + 1} of ${j.steps.length}`), ` · ${now}`),
    left || j.then ? h('span', { class: 'job-left' + (j.owner[j.at] ? ' wait' : '') },
      [left, j.then ? `then ${j.then}` : null].filter(Boolean).join(' · ')) : null);
}

function guessLine(g) {
  if (!g) return null;
  if (!g.jobs) return h('p', { class: 'resting' }, h('b', null, '⏱️ Time guesses'), 'learning: graded when the first guessed jobs finish');
  return h('p', { class: 'resting' }, h('b', null, '⏱️ Time guesses'), `off by ~${g.off_pct}% on the last ${g.jobs} ${g.jobs === 1 ? 'job' : 'jobs'}`);
}

// One session as itself: its task (else its own title), working or waiting, tapping into the task and the session.
function session(x) {
  return h('li', { class: `sess ${x.working ? 'live' : 'wait'}` },
    h('i', { 'aria-hidden': 'true' }),
    h('a', { class: 'sess-title', href: x.task ? `/tasks#/task/${x.task}` : `/usage#/session/${encodeURIComponent(x.id)}` }, x.title),
    h('a', { class: 'sess-open', href: `/usage#/session/${encodeURIComponent(x.id)}`, 'aria-label': `Open the session: ${x.title}` }, x.working ? 'working' : 'waiting'));
}

// A milestone the project reached on the road to money (settings `stage`) and how long the current job has left; the
// dots already say how many work, so no "1 working" (his note 2026-12-14: "completely redundant"). Not yet out
// ('build') shows nothing: "Building v1" was jargon that said nothing (his note 2026-12-15: "useless and unecesary info").
const STAGE = { out: '🚀 Live', players: '👥 Has players', money: '💰 Earning' };
function ago(day) {
  if (!day) return null;
  const d = Math.round((Date.parse(new Date().toISOString().slice(0, 10)) - Date.parse(day)) / 864e5);
  return d <= 0 ? 'today' : d === 1 ? 'yesterday' : `${d} days ago`;
}

function facts(p) {
  const j = p.jobs?.[0];
  const left = j?.left && j.left !== 'waiting for you' ? `⏱️ ${j.left} left` : null;
  const quiet = p.state === 'quiet' ? ago(p.last_day) : null;
  // no "Your call" chip: the question button under the title already says it (his note 2026-12-15: "useless")
  const bits = [STAGE[p.stage] ? h('span', { class: 'tag' }, STAGE[p.stage]) : null,
    p.state === 'working' && left ? h('span', { class: 'tag' }, left) : null,
    p.state === 'quiet' ? h('span', { class: 'tag' }, quiet ? `💤 Last worked ${quiet}` : '💤 Quiet') : null].filter(Boolean);
  return bits.length ? h('div', { class: 'facts' }, bits) : null;
}

// His call, one tap away: the oldest open question of this project opens on Decisions; more go to the list.
function askLink(p) {
  if (!p.asks_n) return null;
  const q = p.asks[0];
  return h('div', { class: 'ask-row' },
    h('a', { class: 'ask-btn', href: `/decisions#/q/${q.id}`, title: q.question }, h('span', null, q.question), h('b', { 'aria-hidden': 'true' }, '→')),
    // the rest of this project's questions; the tools card holds several projects' questions, so it opens the whole deck
    p.asks_n > 1 ? h('a', { class: 'ask-rest', href: p.asks_project ? `/decisions?project=${encodeURIComponent(p.asks_project)}` : '/decisions' },
      `${p.asks_n - 1} more ${p.asks_n === 2 ? 'question' : 'questions'}`) : null);
}

// The card's face: the project's own app icon or logo, else its emoji, else its initial; the tools card keeps 🧑‍💻.
function face(p, k) {
  const ic = p.icon || {};
  if (ic.img) return h('span', { class: 'tile pic', 'aria-hidden': 'true' }, h('img', { src: ic.img, alt: '', width: '42', height: '42' }));
  return h('span', { class: `tile${ic.emoji ? '' : ' letter'}`, 'aria-hidden': 'true' }, ic.emoji || (p.kind === 'hq' ? k.who : (p.name || '?').trim().charAt(0).toUpperCase()));
}

function node(p) {
  const k = KIND[p.kind] || KIND.update;
  const state = p.state || (p.working ? 'working' : 'quiet');
  const c = state === 'you' ? AMBER : k.c;
  const ss = p.sessions || [];
  // no line until the team's words are in: a filler like "On the next step" said nothing (his "???" 2026-12-15);
  // the glowing icon and green dot already say it works
  const line = p.doing || null;
  return h('article', { class: `node ${{ working: 'busy', you: 'waiting', quiet: 'quiet' }[state]}`,
    style: `--c:${c};--dots:${Math.min(ss.length, DOTS_ROW)}` },
    h('div', { class: 'node-top' },
      face(p, k),
      h('div', { class: 'id' }, h('h3', null, p.name), facts(p))),
    line ? h('p', { class: 'doing' }, line) : null,
    askLink(p),
    // the sessions as dots, one per helper (green working, amber waiting); a tap opens who they are
    ss.length ? h('details', { class: 'who' },
      h('summary', { 'aria-label': `${ss.length} ${ss.length === 1 ? 'helper' : 'helpers'}: ${p.busy} working` },
        h('span', { class: 'dots', 'aria-hidden': 'true' }, ss.map((x) => h('i', { class: x.working ? 'live' : null })))),
      h('ul', { class: 'sessions' }, ss.map(session)),
      p.jobs && p.jobs.length ? job(p.jobs[0]) : null) : null);
}

const DOTS_ROW = 7;  // helpers' dots per row in a card's corner (team.css --dots)

// How the projects below stand, in words: the heading said "Live" (which on a card means published) while most cards
// waited for him.
function standing(real) {
  const n = (state) => real.filter((p) => (p.state || (p.working ? 'working' : 'quiet')) === state).length;
  return h('p', { class: 'standing' }, [['working', 'working', 'good'], ['you', 'waiting for you', 'warn'], ['quiet', 'resting', 'dim']]
    .filter(([state]) => n(state)).map(([state, word, tone]) => h('span', { class: `st-${tone}` }, h('i', { 'aria-hidden': 'true' }), h('b', null, String(n(state))), ` ${word}`)));
}

function render() {
  if (!data) { if (out && !$('results')) $('view').replaceChildren(h('section', { class: 'results', id: 'results' })); renderResults(); return; }
  const key = JSON.stringify([data.projects || [], data.guesses]);
  if (key === shown && $('results')) { renderResults(); return; }
  shown = key;
  const real = data.projects || [];

  $('view').replaceChildren(
    h('section', { class: 'results', id: 'results', 'aria-label': 'Results' }),
    h('section', { class: 'studio', 'aria-label': 'Projects now' },
      h('div', { class: 'res-top' }, h('h2', null, 'Projects now'), real.length ? standing(real) : null),
      h('div', { class: 'crew' }, real.map(node)),
      real.length ? null : h('p', { class: 'quiet' }, '☕ Quiet right now: no helper at work'),
      guessLine(data.guesses)));
  renderResults();
}

async function loadResults() {
  try {
    out = await api('/api/outcomes');
    renderResults();
    snap.set('outcomes1', out);
  } catch { /* keep the last numbers; the team view shows the error */ }
}

async function load() {
  const results = loadResults();
  try {
    const got = await api('/api/team');
    if (!data) await results;  // a first visit draws both parts at once: the numbers stand above the team
    $('error').hidden = true;
    if (got.warming && data) return;  // the hub just started: keep the last picture, never an empty team
    data = got;
    render();
    snap.set('team2', data);
  } catch (e) {
    $('error').textContent = e.message;
    $('error').hidden = false;
  }
}

render();
keepFresh(load, REFRESH_MS);
void load();
void rankChip();
startLoose();
