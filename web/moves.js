// Next moves (task 1960): the one or two things a page's data says to do next, one slim row under the header.
// The hub offers them (hub/moves.py: broken jobs -> Fix it, cards waiting for days -> Re-check them…). A tap asks
// once, with room for a note; the hub files it for the task agent and the row shows that agent live (queued,
// working with its session, needs you, done) instead of the button. Nothing to do: nothing drawn.
import { h, keepFresh, snap } from './shared.js';

const ICONS = {
  bot: '<rect x="4" y="8" width="16" height="12" rx="3"/><path d="M12 4v4"/><circle cx="12" cy="3" r="1"/><path d="M9 13h.01M15 13h.01"/><path d="M9.5 17h5"/>',
  wrench: '<path d="M14.7 6.3a4 4 0 0 0-5.4 5.4L3 18l3 3 6.3-6.3a4 4 0 0 0 5.4-5.4l-2.6 2.6-2.4-.6-.6-2.4z"/>',
  bolt: '<path d="M13 2 4 14h7l-1 8 9-12h-7z"/>',
  check: '<path d="M20 6 9 17l-5-5"/>',
  coin: '<circle cx="12" cy="12" r="9"/><path d="M15 9.5a3 3 0 0 0-3-1.5c-1.7 0-3 .9-3 2s1.3 1.7 3 2 3 .9 3 2-1.3 2-3 2a3 3 0 0 1-3-1.5"/><path d="M12 6v2M12 16v2"/>',
  chart: '<path d="M4 20V4"/><path d="M4 20h16"/><path d="m7 15 4-4 3 3 5-6"/>',
  book: '<path d="M4 5a2 2 0 0 1 2-2h13v16H6a2 2 0 0 0-2 2z"/><path d="M4 19V5"/><path d="M8 7h7"/>',
  spark: '<path d="M12 3l1.8 5.2L19 10l-5.2 1.8L12 17l-1.8-5.2L5 10l5.2-1.8z"/>',
  arrow: '<path d="M5 12h14M13 6l6 6-6 6"/>',
};
const ic = (name) => h('span', { class: 'ic', 'aria-hidden': 'true',
  html: `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">${ICONS[name] || ICONS.bot}</svg>` });

const POLL = 20000;  // the agent's line keeps up while the page is open

/** @param {any} a the agent on a move */
function agentLine(a) {
  const link = `/tasks#/task/${a.task}`;
  const row = (cls, icon, word, text) => h('a', { class: `nm-agent ${cls}`, href: link }, icon,
    h('span', null, h('b', null, word), text), ic('arrow'));
  if (a.waiting) return row('wait', ic('bot'), 'Needs you', a.note.replace(/^⏳\s*(Needs you:)?\s*/, '') || a.title);
  if (a.status === 'done') return row('done', ic('check'), 'Agent done', a.note.replace(/^✅\s*/, '') || a.title);
  if (a.status === 'doing') {
    const sx = a.session;
    const doing = sx?.doing && !/^\$|^[\w-]+\(/.test(sx.doing) ? sx.doing : a.title;
    return row('live', h('i', { class: 'pulse' }), 'Agent working', doing + (sx?.machine ? ` · on ${sx.machine}` : ''));
  }
  if (a.handed) return row('queued', ic('bot'), 'Queued', 'the agent starts within a minute');
  return row('wait', ic('bot'), 'Back with you', a.note || a.title);
}

/** Draw the page's next moves at the top of its main column and keep them live.
 * @param {string} page one of tasks, decisions, machines, ai, knowledge, labs */
export function mountMoves(page) {
  const main = document.querySelector('main');
  if (!main) return;
  const box = h('section', { class: 'next-moves', 'aria-label': 'Next moves', hidden: true });
  main.prepend(box);
  const KEPT = `moves.${page}`;
  /** @type {{ moves: any[] }} */
  let data = snap.get(KEPT) || { moves: [] };
  /** @type {{ id: string, note: string } | null} */
  let asking = null;
  let busy = false;

  async function load() {
    if (busy || asking || document.hidden) return;
    try {
      const r = await fetch(`/api/moves?page=${encodeURIComponent(page)}`, { cache: 'no-cache' });
      if (r.status === 401) { snap.forget(); data = { moves: [] }; draw(); }
      if (!r.ok) return;  // not his login, or an older hub: the page simply has no row
      const got = await r.json();
      const first = !snap.get(KEPT);
      snap.set(KEPT, got);
      if (JSON.stringify(got) === JSON.stringify(data)) return;
      data = got;
      if (!first) draw();  // his first visit ever: the row waits for the next one, now it would push the page down
    } catch { /* offline: keep the last row */ }
  }

  function ask(m) {
    const note = h('textarea', { class: 'nm-note', rows: '2', placeholder: 'Anything the agent should know? (optional)',
      oninput: (e) => { if (asking) asking.note = e.target.value; } });
    note.value = asking ? asking.note : '';
    const go = h('button', { type: 'button', class: 'nm-btn go' }, ic('bot'), h('span', null, 'Hand to the agent'));
    const err = h('span', { class: 'nm-err', hidden: true });
    go.onclick = async () => {
      go.disabled = true; busy = true; go.lastChild.textContent = 'Handing over…';
      try {
        const r = await fetch('/api/moves', { method: 'POST', headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ page, move: m.id, note: note.value }) });
        const out = await r.json().catch(() => ({}));
        if (!r.ok) throw new Error(out.error || `The hub answered ${r.status}`);
        asking = null; busy = false; draw(); await load();
      } catch (e) {
        busy = false; go.disabled = false; go.lastChild.textContent = 'Try again';
        err.textContent = e.message; err.hidden = false;
      }
    };
    setTimeout(() => note.focus(), 0);
    return h('div', { class: 'nm-ask' },
      h('div', { class: 'nm-q' }, ic(m.icon), h('b', null, m.label), h('span', null, 'An agent does it now and shows here.')),
      note, h('div', { class: 'nm-row' }, go,
        h('button', { type: 'button', class: 'nm-btn ghost', onclick: () => { asking = null; draw(); } }, 'Cancel'), err));
  }

  function draw() {
    const moves = data.moves || [];
    box.hidden = !moves.length;
    const open = asking && moves.find((m) => m.id === asking.id);
    if (asking && !open) asking = null;
    box.replaceChildren(
      h('span', { class: 'nm-head' }, ic('spark'), 'Next'),
      open ? ask(open) : h('div', { class: 'nm-list' }, moves.map((m) => m.agent
        ? agentLine(m.agent)
        : h('button', { type: 'button', class: 'nm-btn', title: m.why || '',
          onclick: () => { asking = { id: m.id, note: '' }; draw(); } },
        ic(m.icon), h('span', { class: 'nm-l' }, m.label), m.why ? h('span', { class: 'nm-why' }, m.why) : null))));
  }

  try { draw(); } catch { data = { moves: [] }; }
  keepFresh(load, POLL);
  void load();
}
