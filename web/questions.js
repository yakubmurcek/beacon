// Decisions (http://beacon/decisions): everything the agents need him to decide, on one page, and every decision he made
// (hub/questions.py). Builds on shared.js. Views by hash: #/ (open), #/q/<id>, #/log, #/log/<kind>, #/learned[/<rule id>] (#/rules still works), #/finished.
import { $, ago, api, clock, date, dayMonth, dayShort, h, isoDay, keepFresh, markdown, openMenu, picture, pragueToday, setDecisionsBadge, showError, snap, toast } from './shared.js';
import { pname, projChip, projectColor, loadProjectColors } from './names.js';
import { cardShape, draftLeft, drafting, dropTaskOf, projectName } from './qcards.js';
import { deckCard, ico, typed } from './qdeck.js';
import { cardOrder } from './first.js';
import './viewer.js';
import { mountMoves } from './moves.js';
import { projectLink } from './project-parts.js';

mountMoves('decisions');  // the page's next moves, one tap away (hub/moves.py)

const state = { open: [], endings: [], gone: [], loaded: false, week: null, weekAt: 0 };
// Later (2026-11-24: "at least 5 hours of quiet"): the hub keeps later_until on the card, so it stays away on every
// device and after a reload, then comes back by itself. state.open holds them too; the deck and counts use awake().
const resting = (q) => (q.later_until || 0) * 1000 > Date.now();
const awake = () => state.open.filter((q) => !resting(q));

// ------------------------------------------------------------------ load + answer

async function load() {
  clearTimeout(loadSoon);
  const started = Date.now();
  try {
    const [qs, es] = await Promise.all([api('/api/questions?status=open&limit=500'),
      api('/api/endings').catch(() => ({ endings: state.endings }))]);
    // A list fetched after an answer landed is the truth; an older one still holds cards he already answered.
    for (const [id, s] of sent) if (s.done && s.done < started) sent.delete(id);
    state.open = qs.questions.filter((q) => !sent.has(q.id));
    state.endings = es.endings || [];
    state.gone = state.gone.filter((id) => state.endings.some((e) => e.id === id));
    snap.set('decisions', state.open);
    snap.set('endings', state.endings);
    state.loaded = true;
    noteFresh();
    if (Date.now() - (state.weekAt || 0) > 60000) void loadWeek();
    showError(null);
  } catch (e) {
    showError(e);
  }
  showCount();
  // Never rebuild under a half-typed answer; the log only changes when he answers.
  // Only a real change repaints (a repaint of the same card would deal it in again: 2026-11-22 "blinks twice").
  const sig = fullSig();
  const changed = sig !== state.sig;
  state.sig = sig;
  if (!changed || !['open', 'finished'].includes(current().view)) return;
  if (deck.dragging || deck.busy || flagging() || drafting() || (document.activeElement?.matches('.answer-own input, .own input') && /** @type {HTMLInputElement} */ (document.activeElement).value)) { state.sig = null; return; }
  void render();
}
// What the deck shows of each question: a new one, a reworded one or a new screenshot repaints, nothing else.
const sigOf = (qs) => qs.map((q) => `${q.id}:${q.updated_at || ''}:${q.blocking ? 1 : 0}:${q.task_priority || ''}:${(q.see || []).length}:${resting(q) ? 1 : 0}`).join(',');
// The open list changed here (an answer, a dismissal): the hub's next answer is then no change.
// The feed's cards change the page too (task 1857): one signature for both.
const endSig = (es) => (es || []).map((e) => `${e.id}:${e.updated_at}:${e.open_question || ''}`).join(',');
const fullSig = () => `${sigOf(state.open)}|${endSig(state.endings)}`;
function dropOpen(id) { state.open = state.open.filter((x) => x.id !== id); state.sig = fullSig(); showCount(); }
// The tab, the header badge and the page title say how many wait, and follow the list at once: an answered card
// used to stay counted until the hub was asked again, so the tab said one more than the deck under it.
function showCount() {
  const n = awake().length;
  $('open-count').textContent = n ? String(n) : '';
  if (state.loaded) setDecisionsBadge(n);
  document.title = n ? `(${n}) Beacon · Decisions` : 'Beacon · Decisions';
}

// A card on its own page (#/q/<id>, the link from a task or a phone ping): the deck's card, one tap from each move;
// after an answer the page shows it as decided at once, with the toast's undo.
function oneCard(q) {
  let open = false, sending = false;
  const again = () => { void render(); void load(); };
  const act = async (path, body, label, undoPath = `/api/questions/${q.id}/reopen`, undoBody = {}) => {
    if (sending) return;  // a second tap: the hub would refuse it, and the page would say nothing was sent
    sending = true;
    try {
      await api(path, body);
      typed.delete(q.id);
      toast(label, async () => { try { await api(undoPath, undoBody); } catch (e) { toast(`Too late to undo. ${refusal(e)}.`); } again(); });
    } catch (e) {
      if (!settledElsewhere(e)) { sending = false; showError(e); return void toast('Not sent. Try again.'); }  // the card stays, with his words
      toast(`Nothing sent. ${refusal(e)}.`);  // the page then shows what was decided
    }
    again();
  };
  const paint = () => {
    const c = deckCard(q, {
      onAnswer: (text) => {
        const own = /** @type {HTMLInputElement | null} */ (c.querySelector('.own input'))?.value.trim();
        void act(`/api/questions/${q.id}/answer`, { answer: text, note: own && own !== text ? own : null, ...draftLeft(c) }, `Sent: ${text}`);
      },
      onGone: again,
      onDismiss: () => act(`/api/questions/${q.id}/withdraw`, { note: 'dismissed by him: not needed' }, 'Removed: not needed'),
      onDropTask: async () => {
        try {
          const undo = await dropTaskOf(q);
          toast('Task dropped, its decisions with it', async () => { try { await undo(); } catch (e) { showError(e); } again(); });
        } catch (e) { showError(e); }
        again();
      },
      onLater: () => act(`/api/questions/${q.id}/later`, {}, `Later: back at ${clock(Date.now() / 1000 + LATER_HOURS * 3600)}`,
        `/api/questions/${q.id}/later`, { off: true }),
      open, onDetails: (o) => { open = o; c.replaceWith(paint()); },
    });
    return c;
  };
  return h('div', { class: 'one' }, paint());
}

// This week's answers for the foot of the side column: his own (a rule's are not his), per day, and the share that
// took the agent's pick. Once a minute is plenty.
async function loadWeek() {
  state.weekAt = Date.now();
  const since = Math.floor(Date.now() / 1000) - 8 * 86400;  // a day more than the bars show: only their days count, whole
  try {
    const days = [-6, -5, -4, -3, -2, -1, 0].map((d) => pragueToday(d));
    const per = new Map(days.map((d) => [d, 0]));
    const rows = (await api(`/api/questions?status=answered&since=${since}&limit=1000`)).questions
      .filter((q) => per.has(isoDay(q.answered_at)) && q.answered_via !== 'rule' && q.kind !== 'feedback');
    for (const q of rows) per.set(isoDay(q.answered_at), per.get(isoDay(q.answered_at)) + 1);
    const withPick = rows.filter((q) => q.default_answer);
    const week = { days: days.map((d) => per.get(d)), total: rows.length,
      picked: withPick.length ? Math.round((withPick.filter((q) => q.matched_default).length / withPick.length) * 100) : null };
    const changed = JSON.stringify(week) !== JSON.stringify(state.week);
    state.week = week;
    snap.set('decisions.week', week);
    if (changed && current().view === 'open' && !deck.busy && !deck.dragging && !flagging() && !drafting()) void render();
  } catch { /* the foot just waits for the next try */ }
}

// ------------------------------------------------------------------ history

function decision(q) {
  const gone = q.status === 'withdrawn';
  return h('li', { class: 'decision' },
    h('div', { class: 'q' }, h('a', { href: `#/q/${q.id}` }, q.question)),
    h('div', { class: 'ans' }, h('span', { class: `said${gone ? ' gone' : ''}` }, gone ? 'No longer needed' : q.answer),
      q.task_id && h('a', { class: 'when', href: `/tasks#/task/${q.task_id}` }, `task #${q.task_id}`),
      q.rule && h('a', { class: 'by-rule', href: `#/learned/${q.rule.id}` }, `🤖 Answered by rule: ${q.rule.summary}`),
      h('span', { class: 'when' }, `${projectName(q.project)} · ${ago(q.answered_at || q.updated_at)}`)),
    q.answer_note && !gone && h('div', { class: 'note' }, ruleNote(q.answer_note)));
}

// ------------------------------------------------------------------ the feed: every session's ending (task 1857)
// One pile (2026-11-23, ?255): a needs (❓) or stuck (⚠️) reply is a card in the deck (the hub files it); finished (✅)
// replies are a log behind one link (#/finished). A button sends the agent's suggested next step back into that
// session (hub/endings.py → answer-dispatcher); "Got it" clears the card, with undo.
const feed = { open: false };
const PILL = { needs: 'needs you', stuck: 'not yet', done: 'done' };
const DONE_SHOWN = 6;

function endingsShown() {
  return (state.endings || []).filter((e) => !e.open_question && !(state.gone || []).includes(e.id));
}

function flyOut(el, then) {
  el.style.transition = 'transform .25s ease-in, opacity .25s ease-in';
  el.style.transform = 'translateX(70px)';
  el.style.opacity = '0';
  setTimeout(then, 230);
}

function clearEnding(e, el) {
  flyOut(el, async () => {
    state.gone = [...(state.gone || []), e.id];
    void render();
    try {
      await api(`/api/endings/${e.id}/clear`, {});
      toast(e.state === 'done' ? 'Got it' : 'Dismissed', async () => {
        try { await api(`/api/endings/${e.id}/unclear`, {}); } catch (err) { showError(err); }
        state.gone = (state.gone || []).filter((x) => x !== e.id);
        void load();
      });
    } catch (err) {
      state.gone = (state.gone || []).filter((x) => x !== e.id);
      showError(err);
      void render();
    }
  });
}

// A button, or his own words typed on the card (2026-11-22: "it'd be nice if I can also reply there").
function actEnding(e, label, el, words) {
  el.querySelectorAll('button, input').forEach((b) => { b.disabled = true; });
  flyOut(el, async () => {
    state.gone = [...(state.gone || []), e.id];
    void render();
    try {
      await api(`/api/endings/${e.id}/act`, words ? { words } : { label });
      toast(`Sent ${words ? 'your reply' : `„${label}“`} to the session. Its new card lands here once it ran.`);
    } catch (err) {
      state.gone = (state.gone || []).filter((x) => x !== e.id);
      showError(err);
      void render();
    }
  });
}

function endingCard(e) {
  const name = e.title || projectName(e.project);
  const where = [e.title && e.project && projectName(e.project), e.machine, ago(e.updated_at)].filter(Boolean).join(' · ');
  const el = h('article', { class: `ecard ${e.state}` });
  const btns = e.actions.map((label, i) => h('button', { class: `ebtn${i === 0 ? ' go' : ''}`, onclick: () => actEnding(e, label, el) }, label));
  btns.push(h('button', { class: 'ebtn quiet', onclick: () => clearEnding(e, el) }, e.state === 'done' ? 'Got it' : 'Dismiss'));
  const own = h('input', { placeholder: 'Reply to this session', 'aria-label': 'Your reply', enterkeyhint: 'send' });
  const reply = () => own.value.trim() && actEnding(e, null, el, own.value.trim());
  const send = h('button', { class: 'send', 'aria-label': 'Send', disabled: true, onclick: reply }, '→');
  own.addEventListener('input', () => { send.disabled = !own.value.trim(); });
  own.addEventListener('keydown', (ev) => { if (ev.key === 'Enter' && !ev.isComposing) { ev.preventDefault(); reply(); } });
  el.append(...[  // the DOM's own append writes a null as "null": only real parts
    h('div', { class: 'etop' }, h('span', { class: 'epill' }, PILL[e.state]), h('span', { class: 'ename' }, name)),
    h('p', { class: 'eline' }, e.line),
    e.next && h('p', { class: 'enext' }, h('span', { 'aria-hidden': 'true' }, '👉 '), e.next),
    h('div', { class: 'ebtns' }, ...btns),
    h('div', { class: 'answer-own' }, own, send),
    h('p', { class: 'ewhere' }, where)].filter(Boolean));
  return el;
}

// A ⚠️ "not yet" reply with no buttons of its own is a status, not a decision: it sits here too (2026-11-23).
const finished = () => endingsShown().filter((e) => e.state !== 'needs');

// Under the deck only one quiet line: what finished lately is a log he opens, never a pile to scroll (2026-11-23, ?255).
function finishedLink() {
  const n = finished().length;
  return n ? h('p', { class: 'hub-links' }, h('a', { href: '#/finished' }, `✅ ${n} finished lately →`)) : null;
}

function viewFinished() {
  const done = finished();
  const clearAll = h('button', { class: 'ebtn quiet small', onclick: async () => {
    const ids = done.map((e) => e.id);
    state.gone = [...(state.gone || []), ...ids];
    void render();
    try {
      await api('/api/endings/clear', { ids });
      toast(`Cleared ${ids.length} finished`, async () => {
        try { await api('/api/endings/unclear', { ids }); } catch (err) { showError(err); }
        state.gone = state.gone.filter((x) => !ids.includes(x));
        void load();
      });
    } catch (err) {  // still on the hub: they come back
      state.gone = state.gone.filter((x) => !ids.includes(x));
      showError(err);
      return void render();
    }
    void load();
  } }, 'Clear all');
  const shown = feed.open ? done : done.slice(0, DONE_SHOWN);
  return [h('p', { class: 'crumb' }, h('a', { href: '#/' }, '← Decisions')),
    h('section', { class: 'feed' }, h('div', { class: 'fgroup' },
      h('div', { class: 'fhead' }, h('h2', {}, '✅ Finished lately', h('span', { class: 'n' }, String(done.length))), done.length > 1 && clearAll),
      done.length ? shown.map(endingCard) : h('p', { class: 'muted' }, 'Nothing finished lately.'),
      done.length > shown.length && h('button', { class: 'ebtn quiet more', onclick: () => { feed.open = true; void render(); } },
        `Show ${done.length - shown.length} more`)))];
}

// ------------------------------------------------------------------ views

// The deck (2026-11-22): one card at a time instead of a long list, every question in one pile,
// what matters most first (first.js), no sections. Swipes and ← → only move between cards, like photos: only a tapped button answers
// (he swiped to browse and sent 4 answers by mistake, 2026-11-22). Every answer gets the toast's undo.
const deck = { cur: null, filter: 'all', proj: null, sort: 'first', more: null, allNext: false, dragging: false, busy: false, done: 0, back: null, fresh: new Set(), primed: false };
// New decisions while he is on another card: a pill over the deck jumps to them (hub.js does it on the other pages).
const SEEN_KEY = 'hub.decisionsSeen';
const seenId = () => { try { return Number(localStorage.getItem(SEEN_KEY)) || 0; } catch { return 0; } };
function markSeen(id) { if (id > seenId()) try { localStorage.setItem(SEEN_KEY, String(id)); } catch { /* blocked */ } }
let touched = false;  // he tapped or typed since the page opened: the card in front of him stays
for (const type of ['pointerdown', 'keydown']) addEventListener(type, () => { touched = true; }, { capture: true, once: true, passive: true });
function noteFresh() {
  const top = Math.max(0, ...awake().map((q) => q.id));
  if (!deck.primed) {  // the page just opened: the deck starts on its first card, or on the one the pill named
    deck.primed = true;
    const want = Number(new URLSearchParams(location.search).get('new'));
    if (want) { deck.cur = want; history.replaceState(null, '', location.pathname + location.hash); state.sig = null; }
    const only = new URLSearchParams(location.search).get('project');  // a link from Team, or a reload: one project's cards
    if (only && awake().some((q) => projKey(q) === only)) { deck.proj = only; state.sig = null; }
    // the list kept from his last visit was painted first: its top card gives way to today's, unless he is on it already
    else if (!want && !touched && !halfTyped() && pile()[0]?.id !== deck.cur) { deck.cur = null; state.sig = null; }
    markSeen(top);
    return;
  }
  const seen = seenId();
  for (const q of awake()) if (q.id > seen) deck.fresh.add(q.id);
  for (const id of deck.fresh) if (!awake().some((q) => q.id === id)) deck.fresh.delete(id);
}
function jumpFresh() {
  const newest = [...deck.fresh].sort((a, b) => b - a)[0];
  deck.fresh.clear();
  deck.filter = 'all';
  deck.proj = null;
  deck.cur = newest;
  void render();
}
function pile() {
  const order = { first: cardOrder(Date.now() / 1000), new: (a, b) => b.created_at - a.created_at || b.id - a.id,
    old: (a, b) => a.created_at - b.created_at || a.id - b.id }[deck.sort];
  return awake().filter((q) => (deck.filter === 'all' || q.blocking) && (!deck.proj || projKey(q) === deck.proj))
    .sort(order);
}

// Which projects the waiting decisions come from (2026-11-24: "all of them are Beacon, and I want to focus on the
// game now"): one bar split by project, biggest first, with a chip per project under it; a tap narrows the deck to
// it, a second tap undoes. The four biggest have a chip each, the rest sit in Other, one menu away.
const projKey = (q) => q.project || 'personal';
const TOP_PROJECTS = 4;
/** Narrows the deck to one project (null: all). @param {string | null} p */
function showProject(p) { deck.proj = p; deck.cur = null; void render(); }
/** The address names the project the deck shows, so a reload or a link keeps it. */
function nameProject() {
  const want = deck.proj ? `?project=${encodeURIComponent(deck.proj)}` : '';
  if (deck.primed && location.search !== want) history.replaceState(null, '', location.pathname + want + location.hash);
}
function projTile() {
  const all = awake();
  const counts = new Map();
  for (const q of all) counts.set(projKey(q), (counts.get(projKey(q)) || 0) + 1);
  if (deck.proj && !counts.has(deck.proj)) deck.proj = null;
  const pick = (p) => { showProject(deck.proj === p ? null : p); };
  const ranked = [...counts].sort((a, b) => b[1] - a[1] || pname(a[0]).localeCompare(pname(b[0])));
  const top = ranked.slice(0, TOP_PROJECTS), rest = ranked.slice(TOP_PROJECTS);
  if (deck.proj && rest.some(([p]) => p === deck.proj)) top.push(rest.splice(rest.findIndex(([p]) => p === deck.proj), 1)[0]);
  const other = rest.reduce((n, [, c]) => n + c, 0);
  const cls = (p) => (deck.proj === p ? 'on' : deck.proj ? 'dim' : '');
  const otherMenu = (/** @type {MouseEvent} */ e) => {
    e.stopPropagation();
    openMenu(/** @type {HTMLElement} */ (e.currentTarget), rest.map(([p, n]) => [`${pname(p) || 'Personal'} · ${n}`, () => pick(p)]));
  };
  const seg = (p, n, label) => h('span', { class: cls(p), style: `--pc:${projectColor(p)};flex:${n}`, title: `${label}: ${n}`, onclick: () => pick(p) });
  const chip = (p, n, label) => h('button', { class: `lgb ${cls(p)}`, style: `--pc:${projectColor(p)}`, 'aria-pressed': String(deck.proj === p),
    onclick: () => pick(p) }, h('i', { 'aria-hidden': 'true' }), label, h('b', {}, String(n)));
  const shown = deck.proj ? counts.get(deck.proj) || 0 : all.length;
  const paused = all.filter((q) => q.blocking && (!deck.proj || projKey(q) === deck.proj)).length;
  const name = (p) => (p === 'personal' ? 'Personal' : pname(p));
  const first = Math.min(...all.filter((q) => !deck.proj || projKey(q) === deck.proj).map((q) => q.created_at));
  return h('div', { class: 'qtile' },
    h('div', { class: 'qcount' }, h('span', { class: 'big' }, String(shown)), h('span', { class: 'qwait' }, 'waiting'),
      paused > 0 && h('button', { class: `qpaused${deck.filter === 'waiting' ? ' on' : ''}`, 'aria-pressed': String(deck.filter === 'waiting'),
        title: deck.filter === 'waiting' ? 'Show every card' : 'Show only the cards an agent paused its work for',
        onclick: () => { deck.filter = deck.filter === 'waiting' ? 'all' : 'waiting'; deck.cur = null; void render(); } },
      ico('pause'), `${paused} paused`),
      // a tap starts the deck with the ones that waited longest
      shown > 1 && h('button', { class: 'qold', title: 'Show the longest waiting first', onclick: () => { deck.sort = 'old'; deck.cur = null; void render(); } },
        `oldest ${ago(first).replace(/ ago$/, '')}`)),
    counts.size > 1 && h('div', { class: 'pstack', role: 'img', 'aria-label': ranked.map(([p, n]) => `${name(p)} ${n}`).join(', ') },
      top.map(([p, n]) => seg(p, n, name(p))),
      other > 0 && h('span', { class: `oth${deck.proj ? ' dim' : ''}`, style: `flex:${other}`, title: `Other: ${other}`, onclick: otherMenu })),
    counts.size > 1 && h('div', { class: 'lgx', role: 'group', 'aria-label': 'Projects' },
      top.map(([p, n]) => chip(p, n, name(p))),
      other > 0 && h('button', { class: `lgb oth${deck.proj ? ' dim' : ''}`, 'aria-haspopup': 'menu', onclick: otherMenu },
        h('i', { 'aria-hidden': 'true' }), 'Other', h('b', {}, String(other)))));
}

// Later: the card stays open (its agent keeps waiting, nobody is woken) and rests LATER_HOURS on every device;
// Undo brings it back.
const LATER_HOURS = 5;
function putOff(q, el) {
  settle();
  if (sent.has(q.id)) return;
  const next = nextAfter(q);
  const until = Date.now() / 1000 + LATER_HOURS * 3600;
  send(q, `/api/questions/${q.id}/later`, {}, `Later: back at ${clock(until)}`, () => { deck.cur = q.id; },
    `/api/questions/${q.id}/later`, { off: true });
  state.open = state.open.map((x) => (x.id === q.id ? { ...x, later_until: until } : x));
  state.sig = fullSig();
  showCount();
  fly(el, 'left', () => { deck.cur = next ? next.id : null; void render(); });
}

// The cards resting under Later: one quiet line under the deck; a tap brings them all back now.
function restingLine() {
  const r = state.open.filter(resting);
  if (!r.length) return null;
  const back = async () => {
    state.open = state.open.map((x) => (resting(x) ? { ...x, later_until: null } : x));
    state.sig = fullSig();
    showCount();
    void render();
    try { await Promise.all(r.map((q) => api(`/api/questions/${q.id}/later`, { off: true }))); } catch (e) { showError(e); }
    refreshSoon();
  };
  const first = Math.min(...r.map((q) => q.later_until));
  return h('p', { class: 'hub-links' }, `⏭ ${r.length} put off till ${clock(first)} · `,
    h('a', { href: '#/', onclick: (e) => { e.preventDefault(); void back(); } }, 'bring back now'));
}

// A card flies off in 150 ms; a key, tap or swipe meanwhile lands it at once instead of being dropped
// (2026-11-22: "takes so long and doesn't update on every key").
let flying = null;
function fly(el, dir, after) {
  settle();
  deck.busy = true;
  const x = dir === 'up' ? 0 : (dir === 'right' ? 1 : -1) * (window.innerWidth + 200);
  const y = dir === 'up' ? -window.innerHeight : 40;
  el.style.pointerEvents = 'none';
  el.style.transition = 'transform .15s ease-in, opacity .15s ease-in';
  el.style.transform = `translate(${x}px, ${y}px) rotate(${dir === 'up' ? 0 : dir === 'right' ? 18 : -18}deg)`;
  el.style.opacity = '0';
  flying = { after, timer: setTimeout(settle, 150) };
}
function settle() {
  if (!flying) return;
  const f = flying;
  flying = null;
  clearTimeout(f.timer);
  deck.busy = false;
  f.after();
}

// The card after q: the next one not put off yet, else the deck ends (viewOpen shows the end).
function nextAfter(q) {
  const p = pile(), i = p.findIndex((x) => x.id === q.id), back = p.find((x) => x.id === deck.back && x.id !== q.id);
  if (back) { deck.back = null; return back; }  // an answer of his that was not sent comes first
  return [...p.slice(i + 1), ...p.slice(0, Math.max(i, 0))][0];
}

// What this page sent and the hub may not list as gone yet: id → { done: when the hub confirmed }.
// The card leaves and the toast shows at once; the hub is told behind it, one refresh after the last answer.
const sent = new Map();
let loadSoon = 0;
const refreshSoon = () => { clearTimeout(loadSoon); loadSoon = setTimeout(load, 1500); };
function send(q, path, body, label, back, undoPath = `/api/questions/${q.id}/reopen`, undoBody = {}) {
  sendWith(q, () => api(path, body).then(() => () => api(undoPath, undoBody)), label, back);
}
/** The hub's refusal in words he can read: it says which field was wrong first ("bad request: status: …"). @param {any} e */
const refusal = (e) => { const m = String(e?.message || e).replace(/^(bad request: )?\w+: /, ''); return m.charAt(0).toUpperCase() + m.slice(1); };
/** The hub no longer takes an answer to this card: he answered it on another device, or the asker took it back. */
const settledElsewhere = (e) => /^(bad request: )?status: /.test(String(e?.message || ''));
/** The 👎 box is open under his hands or holds his words: a repaint would take it away. */
const flagging = () => {
  const box = /** @type {HTMLInputElement | null} */ (document.querySelector('.deck-card .qflag-note input'));
  return !!box && (box === document.activeElement || box.value.trim() !== '');
};
/** He is writing on the card now shown: swapped under his hands, his words would go to the other card. */
const halfTyped = () => flagging() || drafting() || [.../** @type {NodeListOf<HTMLInputElement>} */ (document.querySelectorAll('.deck-card .own input'))].some((x) => x.value.trim() !== '');
/** @param {any} q @param {() => Promise<() => Promise<any>>} act does it and resolves to its undo @param {string} label @param {() => void} back */
function sendWith(q, act, label, back) {
  const s = { done: null };
  sent.set(q.id, s);
  const comeBack = (waits = false) => {
    settle();  // offline the send fails before the card has flown off: land it first, or the next card takes its place
    sent.delete(q.id);
    state.open = [{ ...q, later_until: null }, ...state.open.filter((x) => x.id !== q.id)];
    const at = deck.cur;
    back();
    state.sig = fullSig();
    showCount();
    if (waits) { deck.cur = at; deck.back = q.id; } else if (current().view === 'open') void render();
    refreshSoon();
  };
  const req = act().then((undo) => { s.done = Date.now(); return undo; },
    (e) => {
      if (settledElsewhere(e)) {  // the card stays gone: the next load says where it stands
        s.done = Date.now();
        toast(`Nothing sent. ${refusal(e)}.`);
        return null;
      }
      settle();  // the sent card is off the page before its own words are taken for the next one's
      const busy = halfTyped();
      comeBack(busy);  // not sent: the card comes back, with his words, instead of vanishing
      showError(e);
      toast(busy ? 'Not sent. That card comes next, try again.' : 'Not sent. The card is back, try again.');
      return null;
    });
  toast(label, async () => {
    const undo = await req;
    if (!undo) return;
    try { await undo(); } catch (e) { return toast(`Too late to undo. ${refusal(e)}.`); }
    comeBack();
  });
  void req.then(refreshSoon);
}

function deckAnswer(q, text, el) {
  settle();
  if (sent.has(q.id)) return;  // a second tap or key on a card already on its way
  const own = /** @type {HTMLInputElement | null} */ (el.querySelector('.own input'))?.value.trim();
  const note = own && own !== text ? own : null;
  const next = nextAfter(q);
  deck.done += 1;
  typed.delete(q.id);
  send(q, `/api/questions/${q.id}/answer`, { answer: text, note, ...draftLeft(el) }, `Sent: ${text}`,
    () => { if (own) typed.set(q.id, own); deck.cur = q.id; deck.done = Math.max(0, deck.done - 1); });
  dropOpen(q.id);
  fly(el, 'up', () => { deck.cur = next ? next.id : null; void render(); });
}

// Sent back with a 👎 and his words (already answered by the flag call): the card just leaves.
function deckGone(q, el) {
  settle();
  if (sent.has(q.id)) return;
  const next = nextAfter(q);
  deck.done += 1;
  dropOpen(q.id);
  fly(el, 'up', () => { deck.cur = next ? next.id : null; void render(); });
}

function deckDismiss(q, el) {
  settle();
  if (sent.has(q.id)) return;
  const next = nextAfter(q);
  send(q, `/api/questions/${q.id}/withdraw`, { note: 'dismissed by him: not needed' }, 'Removed: not needed',
    () => { deck.cur = q.id; });
  dropOpen(q.id);
  fly(el, 'up', () => { deck.cur = next ? next.id : null; void render(); });
}

// ⋯ > Drop the whole task: the task goes, and with it every open card on it (the others leave on the next load).
function deckDropTask(q, el) {
  settle();
  if (sent.has(q.id)) return;
  const next = nextAfter(q);
  sendWith(q, () => dropTaskOf(q), 'Task dropped, its decisions with it', () => { deck.cur = q.id; });
  dropOpen(q.id);
  fly(el, 'up', () => { deck.cur = next ? next.id : null; void render(); });
}

// One way in for keys and the round buttons: lands a flying card first, then acts on the card now shown.
function deckAct(what) {
  if (current().view !== 'open') return;
  settle();
  const c = document.querySelector('.deck-card');
  const p = pile(), i = p.findIndex((x) => x.id === deck.cur);
  if (!c || i < 0) return;
  if (what === 'later') putOff(p[i], c);
  else if (what === 'dismiss') deckDismiss(p[i], c);
  else if (p.length > 1) {
    const d = what === 'next' ? 1 : -1;
    fly(c, d > 0 ? 'left' : 'right', () => { deck.cur = p[(i + d + p.length) % p.length].id; void render(); });
  }
}

// Drag sideways to move between cards (left = next, right = previous); vertical moves stay page scroll.
function makeSwipeable(el, go) {
  const stamp = el.querySelector('.stamp');
  let x0 = null, y0 = 0, dx = 0, id = null, moved = false;
  el.addEventListener('pointerdown', (e) => {
    if (deck.busy) settle();
    if (e.target.closest('input, textarea, summary, .see-track, .see-nav, .see-dots, .qcontext blockquote') || e.button > 0) return;
    x0 = e.clientX; y0 = e.clientY; dx = 0; id = e.pointerId; moved = false;
  });
  el.addEventListener('pointermove', (e) => {
    if (x0 === null || e.pointerId !== id) return;
    dx = e.clientX - x0;
    if (!moved) {
      if (Math.abs(e.clientY - y0) > 12 && Math.abs(dx) < 12) { x0 = null; return; }  // he is scrolling
      if (Math.abs(dx) < 12) return;
      moved = true; deck.dragging = true; el.setPointerCapture(id); el.classList.add('dragging');
    }
    el.style.transform = `translateX(${dx}px) rotate(${dx / 30}deg)`;
    stamp.textContent = dx < 0 ? 'Next →' : '← Previous';
    stamp.className = `stamp ${dx > 0 ? 'right' : 'left'}`;
    stamp.style.opacity = Math.min(1, Math.abs(dx) / 110);
  });
  const end = () => {
    if (x0 === null) return;
    x0 = null; deck.dragging = false; el.classList.remove('dragging');
    if (!moved) return;
    // A drag that started on a button must not also click it. A mouse clicks right after the drag, a finger not at
    // all: the guard goes at once, or it would eat his next tap.
    const swallow = (/** @type {MouseEvent} */ e) => { e.stopPropagation(); e.preventDefault(); };
    el.addEventListener('click', swallow, { capture: true });
    setTimeout(() => el.removeEventListener('click', swallow, { capture: true }), 0);
    if (Math.abs(dx) > Math.min(110, el.offsetWidth * 0.3)) fly(el, dx > 0 ? 'right' : 'left', () => go(dx > 0 ? -1 : 1));
    else { el.style.transition = 'transform .2s ease'; el.style.transform = ''; stamp.style.opacity = 0;
      setTimeout(() => { el.style.transition = ''; }, 200); }
  };
  el.addEventListener('pointerup', end);
  el.addEventListener('pointercancel', end);
}

// The page (2026-12-21 redesign, "Your call"): the one card big on the left, glowing in its project's colour; on the
// right how many wait and from which projects, what comes next, and how this week went.
const today = () => date(Date.now() / 1000, { weekday: 'long', day: 'numeric', month: 'long' }).replace(/,? /, ' · ');
function viewOpen() {
  const waiting = awake().filter((q) => q.blocking).length;
  if (deck.filter === 'waiting' && !waiting) deck.filter = 'all';
  let p = pile();
  if (!p.length && deck.proj) { deck.proj = null; p = pile(); }  // paused + a project left nothing
  nameProject();
  const notes = [restingLine(), finishedLink()].filter(Boolean);
  let i = p.findIndex((q) => q.id === deck.cur);
  if (i < 0) i = 0;
  const q = p[i];
  if (q) { deck.cur = q.id; deck.fresh.delete(q.id); }
  const fresh = p.filter((x) => deck.fresh.has(x.id));
  if (!fresh.length) markSeen(Math.max(0, ...awake().map((x) => x.id)));
  const freshPill = fresh.length > 0 && h('button', { class: 'new-here', onclick: jumpFresh },
    h('span', { class: 'dot', 'aria-hidden': 'true' }),
    fresh.length === 1 ? `New: ${fresh[0].question}` : `${fresh.length} new decisions · show the newest`);
  const head = h('div', { class: 'dhead' },
    h('div', {}, h('div', { class: 'lab' }, today()), h('h1', {}, 'Your call')),
    h('div', { class: 'dnotes' }, freshPill, notes,
      // where he is in the pile, and the way through it for a mouse (← → and swipes do the same)
      q && p.length > 1 && h('div', { class: 'dpos', role: 'group', 'aria-label': 'Browse the cards' },
        h('button', { class: 'dstep', 'aria-label': 'Previous card', title: 'Previous (←)', onclick: () => step(-1) }, ico('prev')),
        h('span', { class: 'dcount' }, `${i + 1} of ${p.length}`),
        h('div', { class: 'deck-progress', 'aria-hidden': 'true' }, h('span', { style: `width:${Math.round(((i + 1) / p.length) * 100)}%` })),
        h('button', { class: 'dstep', 'aria-label': 'Next card', title: 'Next (→)', onclick: () => step(1) }, ico('send')))));
  let body;
  /** @param {number} d */
  function step(d) { deck.cur = p[(i + d + p.length) % p.length].id; void render(); }
  if (!q) {
    body = h('section', { class: 'allclear' }, h('div', { class: 'tick', 'aria-hidden': 'true' }, '✓'),
      h('h2', {}, deck.done ? `All clear, ${deck.done} answered` : 'All clear'),
      h('p', {}, deck.done ? 'Agents pick your answers up within a minute.' : 'Nothing needs you right now.'));
  } else {
    const c = deckCard(q, { onAnswer: (text) => deckAnswer(q, text, c), onGone: () => deckGone(q, c),
      onDismiss: () => deckDismiss(q, c), onDropTask: () => deckDropTask(q, c), onLater: () => putOff(q, c),
      open: deck.more === q.id, onDetails: (open) => { deck.more = open ? q.id : null; state.sig = null; void render(); } });
    if (deck.shown !== q.id) c.classList.add('deal');  // the same card repainted stays still
    deck.shown = q.id;
    makeSwipeable(c, step);
    body = h('div', { class: 'deck3' }, h('div', { class: 'dpile' }, p.length > 2 && h('div', { class: 'gh g2' }), p.length > 1 && h('div', { class: 'gh' }), c));
  }
  return h('div', { class: 'dl' }, h('section', { class: 'dmain' }, head, body), sideColumn(p, i));
}

// What comes after this card, in the deck's order (most important, newest or longest waiting first): a tap shows it.
function nextList(p, i) {
  const rows = p.length > 1 ? [...p.slice(i + 1), ...p.slice(0, i)] : [];
  const sortBtn = (key, label) => h('button', { class: deck.sort === key ? 'on' : '', 'aria-pressed': String(deck.sort === key),
    onclick: () => { deck.sort = key; void render(); } }, label);
  const filterChip = deck.proj && h('button', { class: 'fchip', style: `--pc:${projectColor(deck.proj)}`, title: 'Show every project',
    onclick: () => showProject(null) }, h('i', { 'aria-hidden': 'true' }),
  deck.proj === 'personal' ? 'Personal' : pname(deck.proj), h('span', { 'aria-hidden': 'true' }, '✕'));
  return [
    h('div', { class: 'nhead' }, h('span', { class: 'lab' }, 'Next'), filterChip,
      h('div', { class: 'seg', role: 'group', 'aria-label': 'Order' }, sortBtn('first', 'Top'), sortBtn('new', 'Newest'), sortBtn('old', 'Oldest'))),
    h('div', { class: 'queue' }, rows.length ? rows.slice(0, nextShown()).map((r, k) => {
      const pic = (r.see || []).find((x) => x.picture);
      return h('button', { class: 'qi', style: `--pc:${projectColor(projKey(r))};--i:${Math.min(k, 12)}`,
        onclick: () => { deck.cur = r.id; void render(); } },
      h('span', { class: 'bar3', 'aria-hidden': 'true' }),
      h('span', { class: 'qib' }, h('span', { class: 'qt2', title: cardShape(r).title }, cardShape(r).title),
        h('span', { class: 'qm' }, h('span', { class: 'pdot', 'aria-hidden': 'true' }), projKey(r) === 'personal' ? 'Personal' : pname(projKey(r)),
          r.blocking && h('span', { class: 'pa' }, '·', ico('pause'), 'paused'), h('span', {}, `· ${ago(r.created_at).replace(/ ago$/, '')}`))),
      pic && h('span', { class: 'th' }, picture({ src: pic.picture, alt: '', loading: 'lazy' }, (img) => img.parentElement)));
    }) : h('p', { class: 'qnone' }, p.length ? 'This is the last one.' : 'Nothing else waits.'),
    rows.length > nextShown() && h('button', { class: 'qmore', onclick: () => { deck.allNext = true; void render(); } },
      `Show all ${rows.length}`)),
  ];
}
// A computer scrolls the list inside its column; a phone scrolls the page, so the list starts short. Both open to all.
const narrow = matchMedia('(max-width: 1000px)');
const NEXT_PHONE = 8, NEXT_MAX = 40;
const nextShown = () => (deck.allNext ? Infinity : narrow.matches ? NEXT_PHONE : NEXT_MAX);

// How this week went: his answers per day (a 7-day spark) and how often he took the agent's pick.
function weekFoot() {
  const w = state.week;
  const links = h('span', { class: 'flinks' }, h('a', { class: 'flink', href: '#/log' }, ico('history'), 'History'), h('a', { class: 'flink', href: '#/learned' }, ico('learned'), 'Learned'));
  if (!w) return h('div', { class: 'foot2' }, links);
  const max = Math.max(1, ...w.days);
  return h('div', { class: 'foot2' },
    h('span', { class: 'fst', title: 'Your answers each day, the last 7 days' },
      h('span', { class: 'spark', 'aria-hidden': 'true' }, w.days.map((n) => h('i', { style: `--h:${Math.max(8, Math.round((n / max) * 100))}` }))),
      h('b', {}, String(w.total)), 'answered this week'),
    w.picked !== null && h('span', { class: 'fst', title: 'How often you took the agent’s pick this week' },
      h('span', { class: 'ring', style: `--p:${w.picked}`, 'aria-hidden': 'true' }), h('b', {}, `${w.picked}%`), 'as suggested'),
    links);
}

function sideColumn(p, i) {
  return h('aside', { class: 'qside2', 'aria-label': 'Waiting decisions' }, projTile(), ...nextList(p, i), weekFoot());
}

async function viewOne(id) {
  let q;
  try {
    q = await api(`/api/questions/${id}`);
  } catch (e) {
    return h('p', { class: 'muted' }, e.message === 'not found' ? 'No such decision.' : e.message);
  }
  const links = whereFrom(q);
  if (q.status === 'open') return [h('p', { class: 'crumb' }, h('a', { href: '#/' }, '← All decisions')), oneCard(q), links];
  // Decided: one line with what he picked and whether it was carried out, never the options again
  // (they read like a third choice under the answer).
  const gone = q.status === 'withdrawn';
  return [h('p', { class: 'crumb' }, h('a', { href: '#/log' }, '← History')),
    h('article', { class: 'qcard' },
      h('div', { class: 'qtop' }, projectLink(q.project, projChip(q.project)), h('span', {}, `asked ${ago(q.created_at)}`)),
      h('h3', { class: 'qtext' }, q.question),
      h('p', { class: `decided${gone ? ' gone' : ''}` }, gone ? 'No longer needed' : `✓ Decided: ${q.answer}`,
        h('span', { class: 'muted' }, ` · ${ago(q.answered_at || q.updated_at)}`)),
      q.rule && !gone && h('p', {}, h('a', { class: 'by-rule', href: `#/learned/${q.rule.id}` }, `🤖 Answered by rule: ${q.rule.summary} →`)),
      q.answer_note && !gone && h('p', { class: 'note' }, ruleNote(q.answer_note)),
      !gone && h('p', { class: 'muted carried' }, q.applied_at ? `Carried out · the agent took it ${ago(q.applied_at)}` : 'Waiting for the agent to take it'),
      !gone && !q.applied_at && h('button', { class: 'skip', onclick: async () => {
        try { await api(`/api/questions/${q.id}/reopen`, {}); void render(); void load(); } catch (e) { showError(e); }
      } }, 'Change my answer'),
      q.draft && !gone && h('details', { class: 'qmore' }, h('summary', {}, q.draft_final ? 'The text as you left it' : 'The draft (no text approved)'),
        h('p', { class: 'qdraft-said' }, q.draft_final || q.draft)),
      q.context && h('details', { class: 'qmore' }, h('summary', {}, 'Details'), h('div', { class: 'md qcontext', html: markdown(q.context) }))),
    links];
}

// Where a decision came from: its task and the session that asked, each one tap away.
function whereFrom(q) {
  const box = h('p', { class: 'hub-links' });
  const parts = [];
  if (q.session_id) parts.push(h('a', { href: `/usage#/session/${encodeURIComponent(q.session_id)}` }, 'Session that asked →'));
  if (q.task_id) {
    const a = h('a', { href: `/tasks#/task/${q.task_id}` }, `Task #${q.task_id} →`);
    parts.push(a);
    api(`/api/tasks/${q.task_id}`).then((t) => { a.textContent = `${t.title} →`; }).catch(() => {});
  }
  parts.push(h('a', { href: `/tasks#/backlog/${encodeURIComponent(q.project)}` }, `${projectName(q.project)} tasks →`));
  box.replaceChildren(...parts);
  return box;
}

// The log loads once (about 1000 rows) and search filters it here, on every key, the way the hub's
// own search does (store.fold: lowercase, no accents; question, context, answer, note).
const fold = (t) => String(t || '').normalize('NFKD').toLowerCase().replace(/\p{M}/gu, '');
let logCache = null;
async function logRows() {
  if (logCache && Date.now() - logCache.at < 60000) return logCache.rows;
  const rows = (await api('/api/questions?status=answered,withdrawn&limit=1000')).questions;
  for (const q of rows) q._text = fold([q.question, q.context, q.answer, q.answer_note].join('\n'));
  logCache = { rows, at: Date.now() };
  return rows;
}

async function viewLog(kind, search) {
  let rows;
  try {
    rows = await logRows();
  } catch (e) {
    return h('p', { class: 'error' }, e.message);
  }
  if (kind) rows = rows.filter((q) => q.kind === kind);
  // He decided only what he answered: a card an agent withdrew shows up only when searched for (2026-11-22).
  if (!search) rows = rows.filter((q) => q.status !== 'withdrawn');
  if (search) { const needle = fold(search); rows = rows.filter((q) => q._text.includes(needle)); }
  return h('section', { class: 'group' },
    h('div', { class: 'group-head' }, h('h2', {}, search ? `Matching “${search}”` : 'What you decided'),
      h('p', {}, search ? `${rows.length} found` : 'Newest first. Agents read this before they ask again.')),
    rows.length ? h('ul', { class: 'history' }, rows.slice(0, 300).map(decision)) : h('p', { class: 'muted' }, 'Nothing here yet.'));
}

// ------------------------------------------------------------------ learned (hub/rules.py)
// What the agents learned from his answers (task 1824): the week-by-week share they answered for him,
// every rule in plain words with the answers it came from, how often it answered, an on/off switch,
// and the kinds he still answers himself.

const day = (t) => (t ? dayMonth(t) : '');
const RULE_STATUS = { proposed: 'Waiting for your yes', declined: 'You said no' };
const ruleNote = (note) => (note || '').replace(/^Pravidlo #\d+:\s*(.)/, (_, c) => `Why: ${c.toUpperCase()}`);  // the hub's note names the rule by number

async function ruleAction(path, body) {
  try { await api(path, body); void render(); } catch (e) { showError(e); }
}

// One stacked bar per week: you (blue) on top of what a rule answered for you (orange).
function weekChart(weeks) {
  const shown = weeks.slice(-12);
  const max = Math.max(1, ...shown.map((w) => w.him + w.auto));
  const pct = (w) => (w.him + w.auto ? Math.round((w.auto / (w.him + w.auto)) * 100) : 0);
  return h('figure', { class: 'wchart' },
    h('div', { class: 'wlegend' },
      h('span', {}, h('i', { class: 'sw him' }), 'You answered'),
      h('span', {}, h('i', { class: 'sw auto' }), 'A rule answered for you')),
    h('div', { class: 'wbars', role: 'img', 'aria-label': shown.map((w) => `${dayMonth(w.week)}: you ${w.him}, rules ${w.auto}`).join('; ') },
      shown.map((w) => {
        const tip = `Week of ${dayMonth(w.week)}: you ${w.him}, rules ${w.auto}${w.him + w.auto ? ` (${pct(w)}% for you)` : ''}`;
        return h('div', { class: 'wcol', title: tip, tabindex: '0', 'aria-label': tip },
          h('span', { class: 'wtop' }, String(w.him + w.auto || '')),
          h('div', { class: 'wstack', style: `height:${((w.him + w.auto) / max) * 100}%` },
            w.him > 0 && h('i', { class: 'him', style: `flex:${w.him}` }),
            w.auto > 0 && h('i', { class: 'auto', style: `flex:${w.auto}` })),
          h('span', { class: 'wlab' }, dayShort(w.week)));
      })),
    h('figcaption', {}, 'Questions per week, Monday to Sunday. Orange = answered by a rule; hover a week for the share.'));
}

function ruleSwitch(r) {
  const on = r.status === 'active';
  return h('button', { class: `switch${on ? ' on' : ''}`, role: 'switch', 'aria-checked': String(on),
    title: on ? 'On: it answers matching questions for you. Tap to turn off.' : 'Off: you get asked. Tap to turn on.',
    onclick: () => ruleAction(`/api/rules/${r.id}`, { status: on ? 'off' : 'active' }) },
  h('span', { class: 'knob' }), h('span', { class: 'slabel' }, on ? 'On' : 'Off'));
}

function ruleCard(r, focus) {
  const edit = h('div', { class: 'rule-edit', hidden: true },
    h('input', { value: r.summary, 'aria-label': 'Rule' }), h('input', { value: r.answer, 'aria-label': 'Answer it gives' }),
    h('button', { class: 'opt pick', onclick: () => {
      const [s, a] = edit.querySelectorAll('input');
      void ruleAction(`/api/rules/${r.id}`, { summary: s.value.trim(), answer: a.value.trim() });
    } }, 'Save'));
  const live = ['active', 'off'].includes(r.status);
  const used = r.answered
    ? `answered for you · last ${ago(r.last_fired_at)}${r.taken_back ? ` · ${r.taken_back} taken back` : ''}`
    : r.taken_back ? `answered · ${r.taken_back} taken back` : 'not used yet';
  const onAt = r.source === 'his-words' ? r.created_at : r.decided_at;
  const from = (r.source === 'his-words' ? 'You said it in your own words' : `Learned from these ${r.evidence_questions.length} answers of yours`)
    + (['active', 'off'].includes(r.status) && onAt ? ` · you turned it on ${day(onAt)}` : '')
    + (r.status === 'declined' && r.decided_at ? ` · you said no ${day(r.decided_at)}` : '');
  return h('article', { class: `qcard rule ${r.status}${focus ? ' focus' : ''}`, id: `rule-${r.id}` },
    h('div', { class: 'rule-head' },
      h('div', {},
        h('div', { class: 'qtop' }, r.project ? projChip(r.project) : h('span', { class: 'proj-chip' }, 'All projects'), h('span', {}, r.kind)),
        h('h3', { class: 'qtext' }, r.summary)),
      live ? ruleSwitch(r) : h('span', { class: 'wait' }, RULE_STATUS[r.status] || r.status)),
    h('p', { class: 'rule-gives' }, 'Answers: ', h('b', {}, r.answer)),
    h('div', { class: 'rule-stats' },
      h('span', { class: `big${r.answered ? '' : ' zero'}` }, String(r.answered)),
      h('span', {}, used)),
    h('div', { class: 'rule-from' }, h('p', { class: 'muted' }, from),
      h('ul', { class: 'history' }, r.evidence_questions.map((q) => h('li', { class: 'decision' },
        h('div', { class: 'q' }, h('a', { href: `#/q/${q.id}` }, q.question)),
        h('div', { class: 'ans' }, h('span', { class: 'said' }, q.answer), h('span', { class: 'when' }, day(q.answered_at))))))),
    r.uses.length > 0 && h('details', { class: 'more-info', open: !!focus }, h('summary', {}, 'What it answered for you'),
      h('ul', { class: 'history' }, r.uses.map((u) => h('li', { class: 'decision' },
        h('div', { class: 'q' }, h('a', { href: `#/q/${u.question_id}` }, u.question)),
        h('div', { class: 'ans' }, h('span', { class: `said${u.undone_at ? ' gone' : ''}` }, u.undone_at ? 'Taken back' : u.answer),
          h('span', { class: 'when' }, day(u.at)),
          !u.undone_at && h('button', { class: 'skip', onclick: () => ruleAction(`/api/rules/uses/${u.id}/undo`, {}) }, 'Take back')),
        h('div', { class: 'note' }, `Why: ${u.why}`))))),
    edit,
    h('div', { class: 'qfoot' },
      h('button', { class: 'skip', onclick: () => { edit.hidden = !edit.hidden; } }, 'Edit the wording'),
      r.status === 'proposed' && r.proposal_qid && h('a', { class: 'skip', href: `#/q/${r.proposal_qid}` }, 'Answer the proposal')));
}

// The kinds of question he still answers himself (last 30 days): where the next rule could come from.
function stillAsked(kinds) {
  const top = kinds.filter((k) => !['rule', 'test'].includes(k.kind)).slice(0, 6);
  if (!top.length) return null;
  const max = Math.max(...top.map((k) => k.answered));
  return h('section', { class: 'group still' },
    h('div', { class: 'group-head' }, h('h2', {}, 'Still asked to you'),
      h('p', {}, 'Last 30 days, by kind of question. Kinds where you mostly take the suggestion are the next rules.')),
    h('div', { class: 'kbars' }, h('div', { class: 'wlegend' },
      h('span', {}, h('i', { class: 'sw took' }), 'You took the agent’s suggestion'),
      h('span', {}, h('i', { class: 'sw him' }), 'You answered your own way')),
    h('ul', {}, top.map((k) => {
      const tip = `${k.answered} asked, you took the agent’s suggestion ${k.took_default}×`;
      return h('li', { title: tip },
        h('span', { class: 'kname' }, k.kind.replace(/-/g, ' ')),
        h('span', { class: 'kbar', 'aria-label': tip },
          h('i', { class: 'took', style: `width:${(k.took_default / max) * 100}%` }),
          h('i', { class: 'him', style: `width:${((k.answered - k.took_default) / max) * 100}%` })),
        h('span', { class: 'kn' }, String(k.answered)));
    }))));
}

// The evening review (23:00 on the home server): one line on what it checked last time and what came of it.
function sweepLine(s) {
  if (!s) return h('p', { class: 'sweep-line' }, '🌙 The nightly review runs at 23:00: it reads your answers from the last 30 days. Its first run shows here.');
  const late = Date.now() / 1000 - s.at > 36 * 3600;
  const when = date(s.at, { weekday: 'short', day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit' });
  const found = [s.repeated ? `${s.repeated} ${s.repeated === 1 ? 'kind' : 'kinds'} you answered the same way 3×` : 'nothing you answered the same way 3×',
    s.risky && `${s.risky} left to you (money, sending, people…)`, s.covered && `${s.covered} already a rule`].filter(Boolean).join(', ');
  return h('div', { class: `sweep-line${late ? ' late' : ''}` },
    h('p', {}, `${late ? '⚠️ No nightly review since' : '🌙 Nightly review'} ${when}: read ${s.answers} answers from the last ${s.days} days, found ${found}.`),
    s.proposed.length
      ? h('p', {}, `Proposed ${s.proposed.length === 1 ? 'a rule' : `${s.proposed.length} rules`} for your yes: `,
        ...s.proposed.map((p, i) => [i ? ', ' : '', h('a', { href: `#/learned/${p.id}` }, p.summary)]).flat())
      : h('p', { class: 'muted' }, 'Nothing new to propose.'));
}

// Every question a rule answered for him, newest first, each with a way to take it back.
function decidedForYou(rows) {
  return h('section', { class: 'group for-you' },
    h('div', { class: 'group-head' }, h('h2', {}, 'Decided for you'),
      h('p', {}, rows.length ? 'Newest first. Take one back and the question comes to you again (if the agent hasn’t acted on it yet).' : '')),
    rows.length ? h('ul', { class: 'history' }, rows.map((u) => h('li', { class: 'decision' },
      h('div', { class: 'q' }, h('a', { href: `#/q/${u.question_id}` }, u.question)),
      h('div', { class: 'ans' }, h('span', { class: `said${u.undone_at ? ' gone' : ''}` }, u.undone_at ? 'Taken back' : u.answer),
        h('span', { class: 'when' }, day(u.at)),
        !u.undone_at && h('button', { class: 'skip', onclick: () => ruleAction(`/api/rules/uses/${u.id}/undo`, {}) }, 'Take back')),
      h('div', { class: 'note' }, '🤖 ', h('a', { href: `#/learned/${u.rule_id}` }, u.summary), ` · Why: ${u.why}`))))
      : h('p', { class: 'muted lempty' }, 'Nothing yet: no rule has answered a question for you.'));
}

async function viewLearned(focusId) {
  let data, kinds = [];
  try {
    [data, kinds] = await Promise.all([api('/api/rules'),
      api(`/api/questions/kinds?since=${Math.floor(Date.now() / 1000) - 30 * 86400}`).then((x) => x.kinds).catch(() => [])]);
  } catch (e) {
    return h('p', { class: 'error' }, e.message);
  }
  const { rules, weeks, decided = [], last_sweep: sweep = null } = data;
  const w = weeks[weeks.length - 1] || { him: 0, auto: 0 };
  const total = weeks.reduce((n, x) => n + x.auto, 0);
  const on = rules.filter((r) => r.status === 'active').length;
  const share = w.him + w.auto ? Math.round((w.auto / (w.him + w.auto)) * 100) : 0;
  const shown = rules.filter((r) => r.status !== 'declined'), declined = rules.filter((r) => r.status === 'declined');
  const out = [
    h('section', { class: 'group' },
      h('div', { class: 'group-head' }, h('h2', {}, 'What the agents learned from you'),
        h('p', {}, 'Same answer twice → you get asked if it should be a rule. Money, sending, publishing, deleting, going live and people always come to you.')),
      sweepLine(sweep),
      h('div', { class: 'ltiles' },
        h('div', { class: 'ltile' }, h('b', {}, `${share}%`), h('span', {}, 'answered for you this week')),
        h('div', { class: 'ltile' }, h('b', {}, String(total)), h('span', {}, total === 1 ? 'question you never had to answer' : 'questions you never had to answer')),
        h('div', { class: 'ltile' }, h('b', {}, String(on)), h('span', {}, on === 1 ? 'rule on' : 'rules on'))),
      weekChart(weeks)),
    decidedForYou(decided),
    h('section', { class: 'group' },
      h('div', { class: 'group-head' }, h('h2', {}, 'Rules'), h('p', {}, shown.length ? 'Switch one off and its kind of question comes back to you.' : '')),
      shown.length ? shown.map((r) => ruleCard(r, r.id === focusId))
        : h('p', { class: 'muted' }, 'No rules yet. The first one shows up here when you answer the same kind of question the same way twice.'),
      declined.length > 0 && h('details', { class: 'more-info' }, h('summary', {}, `Rules you said no to (${declined.length})`),
        declined.map((r) => ruleCard(r, r.id === focusId)))),
    stillAsked(kinds),
  ];
  if (focusId) setTimeout(() => document.getElementById(`rule-${focusId}`)?.scrollIntoView({ block: 'start', behavior: 'smooth' }), 50);
  return out;
}

// ------------------------------------------------------------------ routing + render

function current() {
  const parts = location.hash.replace(/^#\/?/, '').split('/');
  return { view: parts[0] || 'open', arg: decodeURIComponent(parts.slice(1).join('/')) };
}

let renderSeq = 0;
let renderWasInLog = false;
async function render() {
  const { view, arg } = current();
  for (const a of $('tabs').querySelectorAll('a')) a.classList.toggle('on', a.dataset.view === ({ q: 'open', search: 'log', rules: 'learned' }[view] || view));
  $('dviews').hidden = ['open', 'q'].includes(view);  // the deck stands alone (the board); History and Learned link from its foot
  const seq = ++renderSeq;
  const inLog = ['log', 'search'].includes(view);
  if (inLog && !renderWasInLog) logCache = null;  // coming back to the log: fresh rows, then every key filters those
  renderWasInLog = inLog;
  const box = /** @type {HTMLInputElement} */ ($('search'));
  if (document.activeElement !== box) box.value = view === 'search' ? arg : '';  // a reload or Back: the box says what the list is narrowed to
  let out;
  if (view === 'q') out = await viewOne(Number(arg));
  else if (view === 'log') out = await viewLog(arg, null);
  else if (view === 'search') out = await viewLog(null, arg);
  else if (view === 'learned' || view === 'rules') out = await viewLearned(Number(arg) || null);
  else if (view === 'finished') out = viewFinished();
  else if (state.loaded) out = viewOpen();
  else return;  // the shape in the HTML stands until the cards are here
  if (seq !== renderSeq) return;  // a newer render started while this one waited on the hub
  $('view').replaceChildren(...[out].flat(2).filter(Boolean));
  focusOwn();
}

// On a computer the card's own-answer box always has the cursor (2026-11-22), so he types an answer at once;
// a number key alone in the empty box still picks that option (after a short wait, so a typed number stays). Not on a phone: it would pop the keyboard up.
const keyboard = matchMedia('(hover: hover) and (pointer: fine)');
function focusOwn() {
  if (!keyboard.matches || document.activeElement?.matches('input:not(.own input), textarea')) return;
  /** @type {HTMLElement | null} */ (document.querySelector('.deck-card .own input'))?.focus({ preventScroll: true });
}

// The deck fills the screen under the header (questions.css reads --top-h): the header's height changes with the
// window, so it is measured, not written down.
function measureTop() {
  const top = document.querySelector('header.top');
  if (top) document.documentElement.style.setProperty('--top-h', `${top.getBoundingClientRect().height}px`);
}
addEventListener('resize', measureTop);
measureTop();

// ------------------------------------------------------------------ boot

// Search as he types: the list follows each key (a short pause so a fast typist sees one repaint, not ten).
let searchT = 0;
function searchNow() {
  clearTimeout(searchT);
  const v = /** @type {HTMLInputElement} */ ($('search')).value.trim();
  const hash = v ? `#/search/${encodeURIComponent(v)}` : '#/log';
  if (location.hash === hash) return;
  const { view, arg } = current();
  if (view === 'search' || (view === 'log' && !arg)) {
    history.replaceState(null, '', hash);  // no hashchange: one history step for the whole search
    void render();
  } else location.hash = hash;
}
$('search').addEventListener('input', () => { clearTimeout(searchT); searchT = setTimeout(searchNow, 120); });
$('search').addEventListener('keydown', (e) => { if (e.key === 'Enter') searchNow(); });
document.addEventListener('keydown', (e) => {
  // His own-answer box is focused on a computer (focusOwn): while it is empty, the deck keys still work there.
  const ownEmpty = /** @type {HTMLInputElement} */ (e.target).matches('.deck-card .own input') && !/** @type {HTMLInputElement} */ (e.target).value;
  if (/** @type {HTMLInputElement} */ (e.target).matches('input, textarea') && !ownEmpty) { if (e.key === 'Escape') /** @type {HTMLInputElement} */ (e.target).blur(); return; }
  if (e.key === '/') { e.preventDefault(); if ($('dviews').hidden) location.hash = '#/log'; $('dviews').hidden = false; $('search').focus(); }
  deckKey(e, ownEmpty);
});
/** @param {KeyboardEvent} e @param {boolean} ownEmpty the cursor is in his empty answer box */
function deckKey(e, ownEmpty) {
  // The deck by keyboard: ← → move between cards, ↓ later, 1-9 picks that answer (2026-11-22: "number
  // shortcuts", to clear the deck fast). Arrows never answer; a number is as deliberate as a tap.
  if (current().view !== 'open' || !document.querySelector('.deck-card') || !$('menu').hidden) return;
  if (e.metaKey || e.ctrlKey || e.altKey) return;  // the browser's own (Alt+← is Back)
  const nav = { ArrowRight: 'next', ArrowLeft: 'prev', ArrowDown: 'later' }[e.key];
  if (nav) {
    e.preventDefault();
    if (nav !== 'later' || !e.repeat) deckAct(nav);  // a held ↓ puts off one card, not the whole deck
    return;
  }
  if (/^[1-9]$/.test(e.key)) {
    settle();  // a number pressed while the last card flies off picks on the card now shown
    const opt = /** @type {HTMLElement} */ (document.querySelectorAll('.deck-card .dopts .dopt')[Number(e.key) - 1]);
    if (!opt) return;
    // In his empty answer box a number waits a moment (2026-11-23: "if I continue typing, it counts as actual
    // answer"): the digit is typed, and only when nothing follows within NUMBER_WAIT does it pick that option.
    if (ownEmpty) { armNumber(e.target, e.key, opt); return; }
    e.preventDefault();
    if (!e.repeat) opt.click();  // a held key answers once
  }
}
const NUMBER_WAIT = 550;
let armed = null;
function disarm() {
  if (!armed) return;
  clearTimeout(armed.timer);
  armed.opt.classList.remove('arming');
  armed = null;
}
function armNumber(input, key, opt) {
  disarm();
  opt.classList.add('arming');
  armed = { opt, timer: setTimeout(() => {
    const go = input.isConnected && input.value === key;
    disarm();
    if (go) { input.value = ''; opt.click(); }
  }, NUMBER_WAIT) };
}
document.addEventListener('input', (e) => { if (armed && /** @type {HTMLInputElement} */ (e.target).matches('.deck-card .own input') && /** @type {HTMLInputElement} */ (e.target).value.length !== 1) disarm(); });
window.addEventListener('hashchange', render);
// paint the last snapshot at once, then the fresh list
const last = snap.get('decisions');
const lastEnds = snap.get('endings');
if (Array.isArray(lastEnds)) state.endings = lastEnds;
state.week = snap.get('decisions.week');
if (Array.isArray(last)) { state.open = last; state.loaded = true; state.sig = fullSig(); const n = awake().length; $('open-count').textContent = n ? String(n) : ''; void render(); }
// Fresh questions arrive on their own; not while he types an answer.
keepFresh(load, 15000, () => !/** @type {HTMLInputElement | null} */ (document.activeElement)?.value);
void load();
void loadProjectColors().then((changed) => { if (changed && current().view === 'open') void render(); });
// the log loads its own rows; one card's own page fetches its card (blank on a phone with no snapshot yet, 2026-11-23)
if (current().view !== 'open' && !(current().view === 'q' && Array.isArray(last))) void render();
