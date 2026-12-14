// Loose ends on top of Team (task 2480): what his sessions left unfinished, read from GitHub and the task list, never
// from what a session said. Four tiles with one number each: unmerged PRs (and how many can never land by themselves),
// red checks, asks nobody touched for two days, decisions waiting on him. A tap opens the list behind the number.
// Reads GET /api/loose (hub/loose.py).
import { $, api, h, snap } from './shared.js';

const REFRESH_MS = 60000;
let data = snap.get('loose1');
let open = null;  // the open tile
let filter = 'all';  // the chip row inside the unmerged list
let repo = null;  // one repo picked under "Can't land"

const FILTERS = [['all', 'All'], ['none', "Can't land"], ['notask', 'No task'], ['old', 'Over a week']];
const keep = { all: () => true, none: (p) => p.path === 'none', notask: (p) => !p.tasks.length, old: (p) => p.age_days >= 7 };
const age = (d) => (d < 1 ? 'today' : d === 1 ? '1 day' : `${d} days`);

function tile(key, icon, label, n, sub, bad) {
  const isOpen = open === key;
  const attrs = { class: `res lo${n ? ' has' : ''}${bad && n ? ' bad' : ''}${isOpen ? ' open' : ''}`, type: 'button',
    'aria-expanded': String(isOpen), onclick: () => { open = isOpen ? null : key; render(); } };
  const kids = [h('span', { class: 'res-label' }, h('i', { 'aria-hidden': 'true' }, icon), label),
    h('span', { class: `res-num${n == null ? ' none' : ''}` }, n == null ? '—' : String(n)),
    h('span', { class: 'res-parts' }, sub)];
  return key === 'waiting' ? h('a', { ...attrs, href: '/decisions', onclick: null }, ...kids) : h('button', attrs, ...kids);
}

function prRow(p) {
  return h('li', null,
    h('span', { class: `lo-repo${p.path === 'none' ? ' none' : ''}` }, p.repo),
    h('a', { class: 'lo-title', href: p.url, target: '_blank', rel: 'noopener' }, (p.red ? '🔴 ' : '') + p.title),
    h('span', { class: 'lo-meta' }, [age(p.age_days), p.path === 'none' ? "can't land" : null,
      p.tasks.length ? null : 'no task'].filter(Boolean).join(' · ')),
    p.tasks.length ? h('a', { class: 'lo-task', href: `/tasks#/task/${p.tasks[0]}` }, 'Task →') : null);
}

// Under "Can't land": the repos with no merge path, biggest pile first, as chips that narrow the list to one repo.
function repoChips() {
  const all = data.no_path_repos;
  const top = all.slice(0, 6);
  const rest = all.slice(6).reduce((a, [, n]) => a + n, 0);
  return h('nav', { class: 'chips lo-repos', 'aria-label': 'No merge path yet' },
    top.map(([r, n]) => h('button', { type: 'button', class: `chip${r === repo ? ' on' : ''}`, 'aria-pressed': String(r === repo),
      onclick: () => { repo = r === repo ? null : r; render(); } }, `${r} ${n}`)),
    rest ? h('span', { class: 'lo-note' }, `+${rest} in ${all.length - 6} more repos`) : null);
}

function list() {
  if (open === 'unmerged' || open === 'red') {
    const rows = data.prs.filter(open === 'red' ? (p) => p.red : keep[filter]).filter((p) => !repo || filter !== 'none' || p.repo === repo);
    return h('div', { class: 'res-detail lo-detail' },
      open === 'unmerged' ? h('nav', { class: 'chips', 'aria-label': 'Filter' }, FILTERS.map(([k, label]) => h('button', {
        type: 'button', class: `chip${k === filter ? ' on' : ''}`, 'aria-pressed': String(k === filter),
        onclick: () => { filter = k; render(); } }, `${label} ${data.prs.filter(keep[k]).length}`))) : null,
      open === 'unmerged' && filter === 'none' ? repoChips() : null,
      h('ul', { class: 'lo-list' }, rows.slice(0, 80).map(prRow)),
      rows.length > 80 ? h('p', { class: 'lo-note' }, `${rows.length - 80} more, oldest last`) : null);
  }
  if (open === 'stalled') {
    return h('div', { class: 'res-detail lo-detail' }, h('ul', { class: 'lo-list' }, data.stalled.map((t) => h('li', null,
      h('span', { class: 'lo-repo' }, t.project),
      h('a', { class: 'lo-title', href: `/tasks#/task/${t.id}` }, t.title),
      h('span', { class: 'lo-meta' }, `untouched ${t.idle_days} days`)))));
  }
  return null;
}

function render() {
  const box = $('loose');
  if (!box || !data) return;
  const c = data.counts;
  const mins = data.read_at ? Math.round((Date.now() / 1000 - data.read_at) / 60) : 0;
  box.hidden = false;
  const tiles = [
    tile('unmerged', '🔀', 'Unmerged', c.unmerged, c.unmerged == null ? 'GitHub not read' : `${c.no_path} can't land by themselves`, true),
    tile('red', '🧯', 'Red checks', c.red, c.red == null ? 'GitHub not read' : c.red ? 'checks failing' : 'all checks pass', true),
    tile('stalled', '💤', 'Stalled', c.stalled, 'doing, untouched 2+ days', true),
    tile('waiting', '🙋', 'Waiting on you', c.waiting, 'decisions open →', false)];
  const sel = list();
  box.replaceChildren(
    h('div', { class: 'res-top' }, h('h1', null, 'Loose ends'),
      data.error ? h('span', { class: 'res-age warn' }, `⚠️ ${data.error}`)
        : mins > 15 ? h('span', { class: 'res-age' }, `PRs read ${mins < 120 ? `${mins} min` : `${Math.round(mins / 60)} h`} ago`) : null),
    h('div', { class: 'res-grid lo-grid' }, sel ? [...tiles, sel] : tiles));
}

async function load() {
  try {
    const got = await api('/api/loose');
    if (!got.read_at && data && data.read_at) return;  // the hub just started and has not read GitHub yet: keep the last numbers
    data = got;
    snap.set('loose1', data);
    render();
  } catch { /* keep the last numbers */ }
}

export function startLoose() {
  render();
  void load();
  setInterval(() => { if (!document.hidden) void load(); }, REFRESH_MS);
}
