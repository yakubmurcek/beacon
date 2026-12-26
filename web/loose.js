// "Your asks" on top of Team (task 2486, his pick 2026-12-14 over four count tiles that "made me feel lost"): only what
// he asked for in the last few days, one row each with its true state, read from the task list, GitHub and the live
// sessions (never from what a session said), and where a tap goes: the decision, the red or open PR, the session,
// the task. Chips with counts filter the list; jobs' own tasks and the old PR pile stay out.
// Reads GET /api/loose (hub/loose.py, `asks`).
import { $, api, h, keepFresh, snap } from './shared.js';
import { pname } from './names.js';

const REFRESH_MS = 60000;
const SHOWN = 5;  // under Results and Projects now, short so they stay the page (his note 2026-12-14)
let data = snap.get('loose1');
let filter = 'all';
let all = false;  // every row, not just the first SHOWN

// state -> [word on the row, colour token, chip]
const STATE = {
  needs_you: ['Needs you', 'bad', 'needs'],
  red: ['Checks red', 'bad', 'merge'],
  stuck: ['Stuck', 'warn', 'stuck'],
  unmerged: ['Not merged', 'warn', 'merge'],
  working: ['Working', 'good', 'working'],
  between: ['Between steps', 'muted', 'working'],
  queued: ['Not started', 'muted', 'queued'],
  done: ['Done', 'good', 'done'],
};
const CHIPS = [['all', 'All'], ['needs', '🙋 Needs you'], ['merge', '🔀 Not merged'], ['stuck', '💤 Stuck'],
  ['working', '🟢 Working'], ['queued', '🕒 Not started'], ['done', '✅ Done']];
const hours = (n) => (n < 1 ? 'just now' : n < 48 ? `${n} h` : `${Math.round(n / 24)} days`);
const session = (id) => `/usage#/session/${encodeURIComponent(id)}`;

// where the row's state chip goes: what he would open next
function action(a) {
  if (a.state === 'needs_you') return ['Answer →', a.question ? `/decisions#/q/${a.question}` : '/decisions'];
  if ((a.state === 'red' || a.state === 'unmerged') && a.pr) return [a.state === 'red' ? 'Open the PR →' : 'PR →', a.pr];
  if (a.state === 'working' && a.session) return ['Session →', session(a.session)];
  if (a.state === 'stuck') return [`quiet ${hours(a.hours)}`, a.session ? session(a.session) : `/tasks#/task/${a.id}`];
  return [null, null];
}

function row(a) {
  const [word, tone] = STATE[a.state];
  const [go, href] = action(a);
  return h('li', { class: `ask t-${tone}` },
    h('i', { 'aria-hidden': 'true' }),
    h('div', { class: 'ask-main' },
      h('a', { class: 'ask-title', href: `/tasks#/task/${a.id}` }, a.title),
      h('span', { class: 'ask-meta' }, h('b', null, word), ` · ${pname(a.project)}`,
        // how long nothing moved, where that is what he weighs (a stuck row says it on its chip)
        ['needs_you', 'red', 'unmerged', 'queued'].includes(a.state) && a.hours >= 1 ? ` · ${hours(a.hours)}` : null)),
    go ? h('a', { class: 'ask-go', href, target: href.startsWith('http') ? '_blank' : null, rel: 'noopener' }, go) : null);
}

function render() {
  const box = $('loose');
  if (!box || !data || !data.asks) return;
  box.hidden = false;
  const asks = data.asks;
  const count = (k) => (k === 'all' ? asks.length : asks.filter((a) => STATE[a.state][2] === k).length);
  const rows = asks.filter((a) => filter === 'all' || STATE[a.state][2] === filter);
  box.replaceChildren(
    h('div', { class: 'res-top' }, h('h2', null, 'Your asks'), h('span', { class: 'res-age' }, 'last 3 days')),
    h('nav', { class: 'chips', 'aria-label': 'Filter' }, CHIPS.filter(([k]) => k === 'all' || count(k)).map(([k, label]) =>
      h('button', { type: 'button', class: `chip${k === filter ? ' on' : ''}`, 'aria-pressed': String(k === filter),
        onclick: () => { filter = k; all = false; render(); } }, `${label} ${count(k)}`))),
    rows.length ? h('ul', { class: 'asks' }, (all ? rows : rows.slice(0, SHOWN)).map(row))
      : h('p', { class: 'quiet' }, 'Nothing here'),
    ...(rows.length > SHOWN && !all ? [h('button', { type: 'button', class: 'ask-more', onclick: () => { all = true; render(); } },
      `Show all ${rows.length}`)] : []));  // replaceChildren prints a null as the word "null"
}

async function load() {
  try {
    const got = await api('/api/loose');
    if (!got.read_at && data && data.read_at) return;  // the hub just started and has not read GitHub yet: keep the last list
    data = got;
    snap.set('loose1', data);
    render();
  } catch { /* keep the last list */ }
}

export function startLoose() {
  render();
  keepFresh(load, REFRESH_MS);
  void load();
}
