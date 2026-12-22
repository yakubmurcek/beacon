// Meetings: every recorded meeting, call and dictated note, and whether it was dealt with: talked through with
// Claude, tasks made, or marked done. Each card says who it was with, the topic in one line, and suggests tasks
// (the digest's follow-ups and Wispr's next steps) that one tap files. Reads GET /api/meetings (hub/meetings.py).
// Every line on the page is one whole phrase, so the Czech switch can swap it (web/i18n-cs.js).
import { $, api, clock, copyText, date, dayName, emptyState, h, num, showError, snap, toast } from './shared.js';
import { projectHue } from './names.js';

/** @type {any} */
let data = snap.get('meetings');
let shown = '';
let filter = 'todo';     // todo | worked | done | all
let kind = 'all';        // all | people | solo
let showShort = false;
let showMemos = false;  // the Voice Memo calls from before Wispr: folded at the bottom (his pick, 2026-12-14)
const busy = new Set();  // suggestions being filed, so a double tap files one task

const SOURCE = { wispr: ['🎙️', 'Wispr'], memo: ['📱', 'Voice memo'], note: ['📝', 'Note'] };
const STATES = [['todo', '🔴', 'Not dealt with'], ['worked', '💬', 'Worked on'], ['done', '✅', 'Done'], ['all', '🗂️', 'All']];

// ------------------------------------------------------------------ helpers

const isDone = (m) => m.state === 'done' || m.state === 'skip';
const bucket = (m) => (isDone(m) ? 'done' : m.state === 'worked' ? 'worked' : 'todo');
const initials = (n) => n.replace(/\(.*?\)/g, '').trim().split(/\s+/).slice(0, 2).map((w) => w[0] || '').join('').toUpperCase() || '?';
const sessionHref = (id) => `/usage#/session/${encodeURIComponent(id)}`;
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
  } else if (!isDone(m)) {
    marks.push(h('span', { class: 'mt-badge warn' }, '🔴 Not talked through yet'));
  }
  if (m.tasks.length) {
    const open = m.tasks.filter((t) => !['done', 'dropped'].includes(t.status)).length;
    marks.push(h('span', { class: 'mt-badge tasks' }, `🗂️ ${plural(m.tasks.length, 'task', 'tasks')}${open ? `, ${num(open)} open` : ', all closed'}`));
  } else if (!isDone(m)) {
    marks.push(h('span', { class: 'mt-badge none' }, 'No tasks yet'));
  }
  return h('div', { class: 'mt-status' }, marks);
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
  return h('div', { class: 'mt-sug' },
    h('h3', null, '✨ Suggested tasks'),
    h('ul', null, m.suggested.map((s) => h('li', { class: s.made ? 'made' : null },
      h('span', { class: 'mt-sug-t' }, s.text),
      s.made ? h('span', { class: 'mt-made' }, '✓ Task made')
        : h('button', { type: 'button', class: 'mt-add', onclick: (ev) => void makeTask(m, s.text, ev.currentTarget) }, '+ Make task')))));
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
        h('span', { class: 'mt-src', title: label }, icon, ' ', label, m.minutes ? ` · ${num(m.minutes)} min` : ''),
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

function hero(list) {
  const real = list.filter((m) => !m.short && !isMemo(m));
  const todo = real.filter((m) => bucket(m) === 'todo').length;
  const talked = real.filter((m) => m.sessions.length).length;
  const withTasks = real.filter((m) => m.tasks.length).length;
  const done = real.filter(isDone).length;
  const kpi = (n, label, cls) => h('div', { class: `mt-kpi ${cls || ''}` }, h('b', null, num(n)), h('span', null, label));
  return h('section', { class: 'mt-hero' },
    h('h1', { class: 'mt-h1' }, todo ? `${plural(todo, 'recording', 'recordings')} not dealt with yet.` : 'Every recording is dealt with.'),
    h('div', { class: 'mt-kpis' },
      kpi(todo, 'Not dealt with', todo ? 'warn' : 'good'),
      kpi(talked, 'Talked through with Claude'),
      kpi(withTasks, 'Turned into tasks'),
      kpi(done, 'Marked done')));
}

function chips(list) {
  const real = list.filter((m) => !m.short && !isMemo(m));
  const count = (f) => real.filter((m) => f === 'all' || bucket(m) === f).length;
  const stateRow = h('div', { class: 'filters mt-filters', role: 'group', 'aria-label': 'State' },
    STATES.map(([k, icon, label]) => h('button', { type: 'button', class: `chip${filter === k ? ' on' : ''}`, 'aria-pressed': String(filter === k),
      onclick: () => { filter = k; render(); } }, `${icon} ${label}`, h('b', { class: 'mt-n' }, num(count(k))))));
  const kinds = [['all', 'Everyone'], ['people', '👥 With people'], ['solo', '🧠 Notes to self']];
  const kcount = (k) => real.filter((m) => (filter === 'all' || bucket(m) === filter) && (k === 'all' || (k === 'solo') === !m.people.length)).length;
  const kindRow = h('div', { class: 'filters mt-filters', role: 'group', 'aria-label': 'Who' },
    kinds.map(([k, label]) => h('button', { type: 'button', class: `chip${kind === k ? ' on' : ''}`, 'aria-pressed': String(kind === k),
      onclick: () => { kind = k; render(); } }, label, h('b', { class: 'mt-n' }, num(kcount(k))))));
  return h('div', { class: 'mt-chips' }, stateRow, kindRow);
}

function fresh() {
  return h('p', { class: 'mt-fresh' },
    h('span', null, h('span', { class: 'dot fresh mt-dot' }), 'Kept fresh by the Wispr sync on the home server: a new meeting shows here a few minutes after it ends.'),
    h('a', { href: '/machines' }, 'Machines →'));
}

function page(x) {
  const list = x.meetings || [];
  if (!x.folder) {
    return [emptyState('🎙️', 'No recordings on this box yet.', 'They show once the hub can read the calls repo (settings: paths.calls_repo).')];
  }
  const pick = list.filter((m) => !m.short && !isMemo(m) && (filter === 'all' || bucket(m) === filter)
    && (kind === 'all' || (kind === 'solo') === !m.people.length));
  const short = list.filter((m) => m.short && !isMemo(m));
  const memos = list.filter(isMemo);
  const memoFold = memos.length ? h('section', { class: 'mt-short' },
    h('button', { type: 'button', class: 'linkish', onclick: () => { showMemos = !showMemos; render(); } },
      showMemos ? 'Hide the older Voice Memo calls' : `📱 ${plural(memos.length, 'older Voice Memo call', 'older Voice Memo calls')}`),
    showMemos ? h('div', { class: 'mt-list' }, memos.map(card)) : null) : null;
  const cards = pick.length ? h('div', { class: 'mt-list' }, pick.map(card))
    : emptyState('🎉', filter === 'todo' ? 'Nothing left to deal with.' : 'No recording here.', 'Pick another filter above.');
  const fold = short.length ? h('section', { class: 'mt-short' },
    h('button', { type: 'button', class: 'linkish', onclick: () => { showShort = !showShort; render(); } },
      showShort ? 'Hide the short fragments' : `${plural(short.length, 'short fragment', 'short fragments')} under 2 minutes`),
    showShort ? h('div', { class: 'mt-list' }, short.map(card)) : null) : null;
  return [hero(list), chips(list), fresh(), cards, fold, memoFold,
    x.corpus ? null : h('p', { class: 'mt-fresh' }, '⚠️ Session transcripts are not on this box, so "talked through" cannot be seen.')];
}

function render() {
  const view = $('view');
  if (!data) {
    view.replaceChildren(h('p', { class: 'mt-loading' }, 'Loading…'));
    return;
  }
  view.replaceChildren(...page(data).filter(Boolean));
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
    if (!data) $('view').replaceChildren();
    showError(e);
  }
}

render();
void load();
setInterval(() => { if (!document.hidden) void load(); }, 60000);
