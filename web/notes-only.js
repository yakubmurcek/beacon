// Notes only: the second brain a stranger may look at. It asks /api/shown/* (hub/shownotes.py) and nothing else, keeps
// nothing in the browser and reads nothing another page kept there.
import { flow, marked, markInside, noteHtml, when } from './brain-parts.js';
import { $, api, emptyState, h, num } from './shared.js';

const TRY = ['Which changes always need a human?', 'How can approval gates be bypassed?', 'When is a second agent worth it?',
  'When does one session get too big?', 'Why does an MCP server time out?'];
const COLORS = ['var(--s1)', 'var(--s2)', 'var(--s3)', 'var(--s4)', 'var(--s5)', 'var(--s7)'];

let all = null;  // {notes, words}
let topic = '';
let asked = { q: '', got: null };  // the last question and its answer ({items, marks} or {error})

const box = () => /** @type {HTMLInputElement} */ ($('q'));
const colorOf = (name) => COLORS[Math.max(0, topics().indexOf(name)) % COLORS.length];
const topics = () => [...new Set(all.notes.map((n) => n.topic))].sort((a, b) => a.localeCompare(b));
const failed = (text, again) => h('section', { class: 'panel' }, h('p', { class: 'lane-err' }, text, ' ', h('button', { type: 'button', class: 'kn-btn', onclick: again }, 'Try again')));

function route() {
  const [path, qs] = location.hash.replace(/^#\/?/, '').split('?');
  let [view, id = ''] = path.split('/');
  try { id = decodeURIComponent(id); } catch { /* a broken link: use it as written */ }
  return { note: view === 'n' ? id : '', q: new URLSearchParams(qs || '').get('q') || '' };
}

const meta = (n) => h('div', { class: 'note-meta' }, h('i', { class: 'src-dot', style: `background:${colorOf(n.topic)}` }), h('span', { class: 'topic' }, n.topic),
  h('span', { class: 'when' }, `changed ${when(n.changed)}`));

const card = (n) => h('a', { class: 'note-card', href: `#/n/${encodeURIComponent(n.id)}` }, meta(n),
  h('div', { class: 'note-title' }, n.title), h('p', { class: 'note-blurb' }, n.blurb));

function home() {
  const list = all.notes.filter((n) => !topic || n.topic === topic);
  const chip = (name, count) => h('button', { type: 'button', class: `kchip${topic === name ? ' on' : ''}`, 'aria-pressed': String(topic === name), onclick: () => { topic = name; render(); } },
    name ? h('i', { class: 'src-dot', style: `background:${colorOf(name)}` }) : null, name || 'All', h('span', { class: 'count' }, String(count)));
  return [
    h('nav', { class: 'kn-try', 'aria-label': 'Try asking' }, TRY.map((q) => h('a', { class: 'kchip', href: `#/?q=${encodeURIComponent(q)}` }, q))),
    h('section', { class: 'panel kn-flow' }, h('h2', {}, 'How a question travels'), flow(),
      h('p', { class: 'kn-honest' }, 'This box finds by words, for free. AI tools ask through MCP, which adds meaning.')),
    h('section', { class: 'kn-hero' }, h('div', {}, h('h1', {}, `${num(list.length)} notes`), h('p', {}, h('b', {}, num(all.words)), ' words of research, written down once')),
      h('nav', { class: 'kn-chips', 'aria-label': 'Topics' }, chip('', all.notes.length), topics().map((t) => chip(t, all.notes.filter((n) => n.topic === t).length)))),
    h('section', { class: 'note-grid' }, list.map(card)),
  ];
}

function answers(q) {
  if (asked.q !== q) void ask(q);
  const got = asked.got;
  if (!got) return [h('p', { class: 'muted lane-wait', role: 'status' }, 'Reading the notes…')];
  if (got.error) return [failed(got.error, () => { void ask(q); render(); })];
  const back = h('a', { class: 'back', href: '#/' }, '← All notes');
  if (!got.items.length) return [back, emptyState('🔎', 'No note answers that.', 'Only the notes on this page are searched. Try one of these: ', h('a', { href: `#/?q=${encodeURIComponent(TRY[0])}` }, TRY[0]))];
  return [back, h('section', { class: 'panel kn-lane' },
    h('div', { class: 'panel-head' }, h('h2', {}, 'Notes that answer it', h('span', { class: 'count' }, String(got.items.length)))),
    h('div', { class: 'hits' }, got.items.map((n) => h('a', { class: 'kn-hit', href: `#/n/${encodeURIComponent(n.id)}?q=${encodeURIComponent(q)}` }, meta(n),
      h('div', { class: 'hit-title' }, marked(n.title, got.marks)), h('div', { class: 'hit-snip' }, marked(n.snippet, got.marks))))))];
}

async function ask(q) {
  asked = { q, got: null };
  const mine = asked;
  try { mine.got = await api(`/api/shown/search?${new URLSearchParams({ q })}`); } catch (e) { mine.got = { error: e.message }; }
  if (asked === mine && !route().note) render();
}

async function openNote(id, q) {
  $('view').replaceChildren(h('p', { class: 'muted lane-wait', role: 'status' }, 'Opening…'));
  let n, bad = '';
  try { n = await api(`/api/shown/note?${new URLSearchParams({ id })}`); } catch (e) { bad = e.message; }
  if (route().note !== id) return;
  const back = h('a', { class: 'back', href: q ? `#/?q=${encodeURIComponent(q)}` : '#/' }, q ? '← Answers' : '← All notes');
  if (!n) return $('view').replaceChildren(back, failed(/not found/i.test(bad) ? 'No such note here.' : bad, () => void openNote(id, q)));
  const body = h('article', { class: 'md', html: noteHtml(n.text, () => null) });
  if (q && asked.q === q && asked.got && asked.got.marks) markInside(body, asked.got.marks);
  $('view').replaceChildren(h('section', { class: 'doc' }, h('div', { class: 'doc-head' }, back, meta(n), h('h1', {}, n.title), h('p', { class: 'muted' }, n.blurb)), body));
  scrollTo(0, 0);
}

function render() {
  const r = route();
  if (document.activeElement !== box()) box().value = r.q;
  if (!all) return;
  if (r.note) return void openNote(r.note, r.q);
  if (!all.notes.length) return $('view').replaceChildren(emptyState('🗒️', 'No notes are picked for this page yet.', 'Name them in the list the settings point at (knowledge.show_list).'));
  $('view').replaceChildren(...(r.q ? answers(r.q) : home()));
}

async function load() {
  $('view').replaceChildren(h('p', { class: 'muted lane-wait', role: 'status' }, 'Opening the notes…'));
  try {
    all = await api('/api/shown/overview');
    window.BEACON = /** @type {any} */ ({ timezone: all.timezone });  // the dates' zone, the one setting this page needs
    render();
  } catch (e) { $('view').replaceChildren(failed(e.message, () => void load())); }
}

$('form').addEventListener('submit', (e) => {
  e.preventDefault();
  const q = box().value.trim(), to = q ? `#/?q=${encodeURIComponent(q)}` : '#/';
  box().blur();
  if (location.hash === to) render(); else location.hash = to;
});
document.addEventListener('keydown', (e) => { if (e.key === '/' && document.activeElement !== box()) { e.preventDefault(); box().focus(); } });
addEventListener('hashchange', render);
void load();
