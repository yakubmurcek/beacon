// Meetings: every recorded meeting, call and dictated note, and whether it was dealt with: talked through with
// Claude, tasks made, or marked done. Each card says who it was with, the topic in one line, and suggests tasks
// (the digest's follow-ups and Wispr's next steps) that one tap files. Reads GET /api/meetings (hub/meetings.py).
// Every line on the page is one whole phrase, so the Czech switch can swap it (web/i18n-cs.js).
import { $, ago, api, clock, copyText, date, dayName, emptyState, h, keepFresh, num, showError, snap, toast } from './shared.js';
import { projectHue } from './names.js';

/** @type {any} */
let data = snap.get('meetings');
let shown = '';
let filter = 'todo';     // todo | worked | done | all
let kind = 'all';        // all | people | solo
let showShort = false;
let showMemos = false;  // the Voice Memo calls from before Wispr: folded at the bottom (his pick, 2026-12-14)
let query = '';          // what he typed to find a recording
const openMore = new Set();  // cards whose "N more" suggestions he opened
const SUGGESTED = 3;     // suggested tasks a card shows; the rest fold
const busy = new Set();  // suggestions being filed, so a double tap files one task

const SOURCE = { wispr: ['🎙️', 'Wispr'], memo: ['📱', 'Voice memo'], note: ['📝', 'Note'] };
const STATES = [['todo', '🔴', 'Not dealt with'], ['worked', '💬', 'Worked on'], ['done', '✅', 'Done'], ['all', '🗂️', 'All']];

// ------------------------------------------------------------------ helpers

const isDone = (m) => m.state === 'done' || m.state === 'skip';
const bucket = (m) => (isDone(m) ? 'done' : m.state === 'worked' ? 'worked' : 'todo');
const initials = (n) => n.replace(/\(.*?\)/g, '').trim().split(/\s+/).slice(0, 2).map((w) => w[0] || '').join('').toUpperCase() || '?';
const sessionHref = (id) => `/usage#/session/${encodeURIComponent(id)}`;
/** Is it this kind? One whose people are not known yet is neither: it shows under Everyone only. */
const isKind = (m, k) => k === 'all' || (k === 'solo' ? m.solo : m.people.length > 0);
const plural = (n, one, many) => `${num(n)} ${n === 1 ? one : many}`;

function dateBlock(m) {
  if (!m.at) return h('div', { class: 'mt-date' }, '—');
  return h('div', { class: 'mt-date' },
    h('b', null, date(m.at, { day: 'numeric' })),
    h('span', null, date(m.at, { month: 'short' })),
    h('small', null, `${dayName(m.at)} ${clock(m.at)}`));
}

function people(m) {
  if (m.people.length) {
    return h('div', { class: 'mt-people' }, m.people.slice(0, 4).map((p) =>
      h('span', { class: 'mt-person', style: `--ph:${projectHue(p)}`, title: p },
        h('span', { class: 'mt-av', 'aria-hidden': 'true' }, initials(p)), h('span', { class: 'mt-pname' }, p))));
  }
  return h('div', { class: 'mt-people' }, h('span', { class: 'mt-person solo' },
    h('span', { class: 'mt-av', 'aria-hidden': 'true' }, '🧠'), h('span', { class: 'mt-pname' }, m.solo ? 'Note to self' : 'Names not known yet')));
}

function status(m) {
  const marks = [];
  if (m.state === 'done') marks.push(h('span', { class: 'mt-badge done' }, '✅ Done'));
  else if (m.state === 'skip') marks.push(h('span', { class: 'mt-badge skip' }, '⏭️ Skipped'));
  if (m.sessions.length) {
    const s = m.sessions[0];
    marks.push(h('a', { class: 'mt-badge talk', href: sessionHref(s.id), title: s.line }, '💬 Talked through with Claude'));
  }
  if (m.tasks.length) {
    const open = m.tasks.filter((t) => !['done', 'dropped'].includes(t.status)).length;
    marks.push(h('span', { class: 'mt-badge tasks' }, `🗂️ ${plural(m.tasks.length, 'task', 'tasks')}${open ? `, ${num(open)} open` : ', all closed'}`));
  }
  return marks.length ? h('div', { class: 'mt-status' }, marks) : null;  // only what happened: the card's edge says what did not
}

async function makeTask(m, text, btn) {
  const key = `${m.base}\n${text}`;
  if (busy.has(key)) return;
  busy.add(key);
  btn.disabled = true;
  try {
    const r = await api('/api/meetings/task', { base: m.base, text });
    toast(`Task made: ${r.title}`);
    await load(true);
  } catch (e) {
    showError(e);
    btn.disabled = false;
  } finally {
    busy.delete(key);
  }
}

async function mark(m, state) {
  try {
    await api('/api/meetings/mark', { base: m.base, state });
    toast(state === 'open' ? 'Back on the list' : state === 'done' ? 'Marked done' : 'Skipped',
      state === 'open' ? null : () => void mark(m, m.mark || 'open'));  // undo puts back his earlier mark
    await load(true);
  } catch (e) { showError(e); }
}

function suggested(m) {
  if (!m.suggested.length) {
    return m.digested || m.short ? null
      : h('p', { class: 'mt-nosug' }, '⏳ Suggested tasks show once the summary is ready.');
  }
  const row = (s) => h('li', { class: s.made ? 'made' : null },
      h('span', { class: 'mt-sug-t' }, s.text),
      s.made ? h('span', { class: 'mt-made' }, '✓ Task made')
        : h('button', { type: 'button', class: 'mt-add', onclick: (ev) => void makeTask(m, s.text, ev.currentTarget) }, '+ Make task'));
  const rest = m.suggested.slice(SUGGESTED);
  return h('div', { class: 'mt-sug' },
    h('h3', null, '✨ Suggested tasks'),
    h('ul', null, m.suggested.slice(0, SUGGESTED).map(row)),
    rest.length ? h('details', { open: openMore.has(m.base), ontoggle: (e) => { if (e.currentTarget.open) openMore.add(m.base); else openMore.delete(m.base); } },
      h('summary', null, `${num(rest.length)} more`), h('ul', null, rest.map(row))) : null);
}

function taskList(m) {
  if (!m.tasks.length) return null;
  return h('details', { class: 'mt-tasks' }, h('summary', null, 'Tasks from this recording'),
    h('ul', null, m.tasks.map((t) => h('li', { class: `st-${t.status}` },
      h('a', { href: `/tasks#/task/${t.id}` }, t.title), h('span', { class: 'mt-tstat' }, t.status)))));
}

function talkPrompt(m) {
  const what = m.title || m.base;
  return `Let's talk through my recording "${what}": output-scribe/${m.base}.txt in the calls repo. `
    + 'What should we do with it: tasks for which projects, or changes to how we work?';
}

function actions(m) {
  const row = [];
  if (!m.sessions.length && !isDone(m)) {
    row.push(h('button', { type: 'button', class: 'primary', onclick: async () => {
      const ok = await copyText(talkPrompt(m));
      toast(ok ? 'Copied: paste it into a Claude session' : 'Could not copy');
    } }, '💬 Talk it through'));
  }
  if (isDone(m)) row.push(h('button', { type: 'button', onclick: () => void mark(m, 'open') }, '↩️ Not done'));
  else {
    row.push(h('button', { type: 'button', onclick: () => void mark(m, 'done') }, '✅ Done'));
    row.push(h('button', { type: 'button', class: 'linkish', onclick: () => void mark(m, 'skip') }, 'Skip'));
  }
  if (m.wispr_link) row.push(h('a', { class: 'mt-link', href: m.wispr_link, target: '_blank', rel: 'noopener' }, 'Open in Wispr ↗'));
  if (m.sessions.length > 1) {
    row.push(h('span', { class: 'mt-more-s' }, m.sessions.slice(1).map((s) => h('a', { href: sessionHref(s.id), title: s.line }, '💬'))));
  }
  return h('div', { class: 'mt-actions' }, row);
}

function card(m) {
  const [icon, label] = SOURCE[m.source] || SOURCE.memo;
  return h('article', { class: `mt-card st-${bucket(m)}` },
    dateBlock(m),
    h('div', { class: 'mt-body' },
      h('div', { class: 'mt-top' },
        h('span', { class: 'mt-src', title: label }, icon, ' ', label, m.minutes ? ` · ${num(m.minutes)} min` : '', m.at && bucket(m) === 'todo' ? ` · ${ago(m.at)}` : ''),
        people(m)),
      h('h2', { class: 'mt-title' }, m.title || 'Untitled recording'),
      m.gist ? h('p', { class: 'mt-gist' }, m.gist) : null,
      status(m),
      m.sessions.length ? h('p', { class: 'mt-sline' }, h('a', { href: sessionHref(m.sessions[0].id) }, `“${m.sessions[0].line}”`)) : null,
      suggested(m),
      taskList(m),
      actions(m)));
}

// ------------------------------------------------------------------ page

const isMemo = (m) => m.source === 'memo';
/** Letters without their accents, so "schuzka" finds "schůzka". @param {string} t */
const bare = (t) => t.normalize('NFD').replace(/[\u0300-\u036f]/g, '').toLowerCase();
const found = (m) => bare([m.title, m.gist, ...m.people].filter(Boolean).join(' ')).includes(bare(query.trim()));

function hero(list, corpus) {
  const real = list.filter((m) => !m.short && !isMemo(m));
  const todo = real.filter((m) => bucket(m) === 'todo').length;
  const talked = real.filter((m) => m.sessions.length).length;
  const withTasks = real.filter((m) => m.tasks.length).length;
  const done = real.filter(isDone).length, worked = real.length - todo - done;
  const part = (cls, n) => n ? h('i', { class: cls, style: `flex:${n}` }) : null;
  return h('section', { class: 'mt-hero' },
    h('h1', { class: 'mt-h1' }, todo ? `${plural(todo, 'recording', 'recordings')} not dealt with yet.` : 'Every recording is dealt with.'),
    real.length ? h('div', { class: 'mt-way', role: 'img', 'aria-label': `${num(todo)} not dealt with, ${num(worked)} worked on, ${num(done)} done` },
      part('todo', todo), part('worked', worked), part('done', done)) : null,
    h('p', { class: 'mt-sub' }, `${corpus ? `${num(talked)} of ${num(real.length)} talked through with Claude · ` : ''}${num(withTasks)} turned into tasks`));
}

// One field for the whole visit: a redraw of the page never takes the letters he is typing.
const find = /** @type {HTMLInputElement} */ (h('input', { type: 'search', id: 'mt-q', class: 'mt-find', placeholder: 'Find by name or topic', 'aria-label': 'Find a recording',
  oninput: () => { query = find.value; $('mt-results')?.replaceChildren(...results(data.meetings)); } }));
/** A filter picked while a search is on: the search looks everywhere, so it ends first. */
function unfind() {
  query = find.value = '';
  render();
}

function chips(list) {
  const real = list.filter((m) => !m.short && !isMemo(m));
  const count = (f) => real.filter((m) => f === 'all' || bucket(m) === f).length;
  const stateRow = h('div', { class: 'filters mt-filters', role: 'group', 'aria-label': 'State' },
    STATES.map(([k, icon, label]) => h('button', { type: 'button', class: `chip${filter === k ? ' on' : ''}`, 'aria-pressed': String(filter === k),
      onclick: () => { filter = k; unfind(); } }, `${icon} ${label}`, h('b', { class: 'mt-n' }, num(count(k))))));
  const kinds = [['all', 'Everyone'], ['people', '👥 With people'], ['solo', '🧠 Notes to self']];
  const kcount = (k) => real.filter((m) => (filter === 'all' || bucket(m) === filter) && isKind(m, k)).length;
  const kindRow = h('div', { class: 'filters mt-filters', role: 'group', 'aria-label': 'Who' },
    kinds.map(([k, label]) => h('button', { type: 'button', class: `chip${kind === k ? ' on' : ''}`, 'aria-pressed': String(kind === k),
      onclick: () => { kind = k; unfind(); } }, label, h('b', { class: 'mt-n' }, num(kcount(k))))));
  return h('div', { class: 'mt-chips' }, stateRow, h('div', { class: 'mt-chiprow' }, kindRow, find));
}

function fresh() {
  return h('p', { class: 'mt-fresh' },
    h('span', null, h('span', { class: 'dot fresh mt-dot' }), 'Kept fresh by the Wispr sync on the home server: a new meeting shows here a few minutes after it ends.'),
    h('a', { href: '/machines' }, 'Machines →'));
}

/** The cards under the filters; with a search, whatever matches in every recording, short ones and old calls too. */
function results(list) {
  if (query.trim()) {
    const hits = list.filter(found);
    return hits.length ? [h('p', { class: 'mt-hits' }, `${plural(hits.length, 'match', 'matches')} in all ${num(list.length)} recordings`), h('div', { class: 'mt-list' }, hits.map(card))]
      : [emptyState('🔎', 'No recording matches that.', `Looked at names and topics of all ${num(list.length)} recordings.`)];
  }
  const pick = list.filter((m) => !m.short && !isMemo(m) && (filter === 'all' || bucket(m) === filter) && isKind(m, kind));
  const short = list.filter((m) => m.short && !isMemo(m));
  const memos = list.filter(isMemo);
  const memoFold = memos.length ? h('section', { class: 'mt-short' },
    h('button', { type: 'button', class: 'linkish', onclick: () => { showMemos = !showMemos; render(); } },
      showMemos ? 'Hide the older Voice Memo calls' : `📱 ${plural(memos.length, 'older Voice Memo call', 'older Voice Memo calls')}`),
    showMemos ? h('div', { class: 'mt-list' }, memos.map(card)) : null) : null;
  const fold = short.length ? h('section', { class: 'mt-short' },
    h('button', { type: 'button', class: 'linkish', onclick: () => { showShort = !showShort; render(); } },
      showShort ? 'Hide the short fragments' : `${plural(short.length, 'short fragment', 'short fragments')} under 2 minutes`),
    showShort ? h('div', { class: 'mt-list' }, short.map(card)) : null) : null;
  return [pick.length ? h('div', { class: 'mt-list' }, pick.map(card))
    : emptyState('🎉', filter === 'todo' ? 'Nothing left to deal with.' : 'No recording here.', 'Pick another filter above.'), fold, memoFold].filter(Boolean);
}

function page(x) {
  const list = x.meetings || [];
  if (!x.folder) {
    return [emptyState('🎙️', 'No recordings on this box yet.', 'They show once the hub can read the calls repo (settings: paths.calls_repo).')];
  }
  return [hero(list, x.corpus), chips(list), h('div', { id: 'mt-results', class: 'mt-results' }, results(list)), fresh(),
    x.corpus ? null : h('p', { class: 'mt-fresh' }, '⚠️ Session transcripts are not on this box, so "talked through" cannot be seen.')];
}

function render() {
  if (!data) return;
  const typing = document.activeElement === find;
  $('view').replaceChildren(...page(data).filter(Boolean));
  if (typing) find.focus({ preventScroll: true });
}

async function load(force = false) {
  try {
    const x = await api('/api/meetings');
    showError(null);
    snap.set('meetings', x);
    const sig = JSON.stringify(x);
    if (sig === shown && !force) return;  // nothing new: no repaint, open folds stay
    shown = sig;
    data = x;
    render();
  } catch (e) {
    showError(e);
  }
}

render();
keepFresh(load, 60000);
void load();
