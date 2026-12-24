// The deck's one card on the Decisions page (questions.js holds the deck: which card, answering, Later, swipes).
// One shape for every card (2026-12-21, his words: "the agent can put so much different stuff there … we should
// constrain it"): project, paused, age; the question; one line why it matters; the picture; the answers with the
// agent's pick marked; one "Why:" line for that pick; his own answer, Details, Later, Not needed. The rest of what the
// agent wrote waits behind Details (cardShape in qcards.js), so an old card with a long body still shows all of it.
import { ago, h, markdown, s } from './shared.js';
import { initials, pname, projectColor } from './names.js';
import { cardShape, draftBox, dropEnd, dropShown, flagButton, lastAnswer, moreButton, optionLabel, quoteCopy, seeBlock, shortLinks, slideshow, stepsBlock } from './qcards.js';

// Line icons, 24 px grid, drawn in currentColor.
const ICONS = {
  pause: '<rect x="6" y="5" width="4" height="14" rx="1"/><rect x="14" y="5" width="4" height="14" rx="1"/>',
  undo: '<path d="M9 14 4 9l5-5"/><path d="M4 9h10.5a5.5 5.5 0 0 1 0 11H11"/>',
  expand: '<path d="M15 3h6v6"/><path d="M9 21H3v-6"/><path d="m21 3-7 7"/><path d="m3 21 7-7"/>',
  hand: '<path d="M18 11V6a2 2 0 0 0-4 0v5"/><path d="M14 10V4a2 2 0 0 0-4 0v6"/><path d="M10 10.5V6a2 2 0 0 0-4 0v8"/><path d="M18 8a2 2 0 1 1 4 0v6a8 8 0 0 1-8 8h-2c-2.8 0-4.5-.86-5.99-2.34l-3.6-3.6a2 2 0 0 1 2.83-2.82L7 15"/>',
  send: '<path d="M5 12h14"/><path d="m13 6 6 6-6 6"/>',
  history: '<path d="M3 12a9 9 0 1 0 3-6.7L3 8"/><path d="M3 3v5h5"/><path d="M12 7v5l3 2"/>',
  learned: '<path d="M9 18h6"/><path d="M10 22h4"/><path d="M12 2a7 7 0 0 0-4 12.7V17h8v-2.3A7 7 0 0 0 12 2z"/>',
};
/** @param {keyof typeof ICONS} name */
export const ico = (name, cls = 'ti') => s('svg', { class: cls, viewBox: '0 0 24 24', fill: 'none', stroke: 'currentColor', 'stroke-width': '2.2',
  'stroke-linecap': 'round', 'stroke-linejoin': 'round', 'aria-hidden': 'true', html: ICONS[name] });

/** The project as the redesign draws it: its colour, its initials in a dot, its name. */
export function projPill(p, extra = '') {
  const slug = p || 'personal';
  return h('span', { class: 'ppill', style: `--pc:${projectColor(slug)}`, title: pname(slug) || 'Personal' },
    h('span', { class: 'av', 'aria-hidden': 'true' }, slug !== 'personal' ? initials(slug) : '★'),
    h('span', { class: 'pn' }, (slug !== 'personal' ? pname(slug) : 'Personal') + (extra ? ` ${extra}` : '')));
}

// A picture opens full size over the page; a tap anywhere or Esc closes it.
function lightbox(src, label) {
  const close = () => { box.remove(); removeEventListener('keydown', key, true); };
  const key = (/** @type {KeyboardEvent} */ e) => { if (e.key === 'Escape') { e.stopPropagation(); close(); } };
  const box = h('div', { class: 'lb', role: 'dialog', 'aria-label': label || 'Picture', onclick: close },
    h('span', { class: 'cap' }, `${label ? `${label} · ` : ''}click anywhere to close`), h('img', { src, alt: label || '' }));
  addEventListener('keydown', key, true);
  document.body.append(box);
}

// The answers, side by side: the agent's pick lit and marked, each with its number key. No options (a "test this"
// card): one button, since a swipe never answers. A session's own reply with no buttons gets none made up: he
// answers it in words (2026-11-23).
function answers(q, todo, onAnswer) {
  const choices = q.options.length ? q.options : q.kind === 'ending' ? [] : [{ label: lastAnswer(q) }];
  return choices.map((c, i) => {
    const mine = c.label === q.default_answer;
    return h('button', { class: `dopt${mine ? ' sug' : ''}`, style: `--i:${i}`, onclick: () => onAnswer(c.label) },
      mine && choices.length > 1 && h('span', { class: 'sugt' }, 'MY PICK'),
      h('span', { class: 'ol' }, todo && mine ? `✓ ${optionLabel(c)}` : optionLabel(c)),
      c.detail && !mine && h('span', { class: 'od' }, c.detail),
      i < 9 && h('kbd', { class: 'num', 'aria-hidden': 'true' }, String(i + 1)));
  });
}

/** What he typed on each card and the hub has not taken yet: a repaint, Details, the next card or a failed send keep it.
 * @type {Map<number, string>} */
export const typed = new Map();

// His own words: typed with an option clicked they go along as a note; alone, Enter or the arrow sends them.
function ownAnswer(id, any, onAnswer) {
  const own = h('input', { placeholder: any ? 'Or write your own answer' : 'Write your answer', 'aria-label': 'Your own answer', enterkeyhint: 'send' });
  const send = h('button', { class: 'go', 'aria-label': 'Send', title: 'Send (Enter)', disabled: true, onclick: () => own.value.trim() && onAnswer(own.value.trim()) }, ico('send'));
  own.value = typed.get(id) || '';
  send.disabled = !own.value.trim();
  own.addEventListener('input', () => { typed.set(id, own.value); send.disabled = !own.value.trim(); });
  own.addEventListener('keydown', (e) => { if (e.key === 'Enter' && !e.isComposing && own.value.trim()) { e.preventDefault(); onAnswer(own.value.trim()); } });
  return h('label', { class: 'own' }, own, send);
}

// What the agent wrote beyond the why line: the task, the rest of the context, its own notes folded.
function detailsBox(q, shape) {
  const ctx = shape.details && dropShown(shortLinks(h('div', { class: 'md qcontext', html: markdown(shape.details) })), q);
  if (ctx) quoteCopy(ctx);
  return h('div', { class: 'dmore' }, ...[
    shape.task && h('p', { class: 'qtask' }, `📋 ${shape.task}`),
    ctx,
    shape.forAgent && h('details', { class: 'more-info' }, h('summary', {}, 'For the agent'),
      shortLinks(h('div', { class: 'md qcontext', html: markdown(shape.forAgent) }))),
  ].filter(Boolean));
}

// What he looks at: Details when open, the picture, the steps he does by hand, links and sounds.
function mediaBlock(q, more) {
  const pics = (q.see || []).filter((x) => x.picture);
  const shot = pics.length > 0 && h('div', { class: 'shot' }, slideshow(pics), h('span', { class: 'zoom', 'aria-hidden': 'true' }, ico('expand')));
  const parts = [more, shot, stepsBlock(q), seeBlock(q)].filter(Boolean);
  return parts.length ? h('div', { class: `media${shot && !more ? ' pic' : ''}` }, ...parts) : null;
}

// The top line: project, Paused, Undoable, By hand, age; 👎 and ⋯ quiet at the end.
function topLine(q, shape, todo, o) {
  return h('div', { class: 'dtop' },
    projPill(q.project, shape.sub),
    q.blocking && h('span', { class: 'blk', title: 'The agent paused this work until you answer' }, ico('pause'), 'Paused'),
    shape.undoable && h('span', { class: 'dtag', title: 'One step takes it back' }, ico('undo'), 'Undoable'),
    todo && h('span', { class: 'dtag', title: 'Something you do by hand' }, ico('hand'), 'By hand'),
    h('div', { class: 'dend' }, h('span', { class: 'dage' }, ago(q.created_at)),
      flagButton(q, o.onGone),
      q.task_id && q.status === 'open' && moreButton({ onDismiss: o.onDismiss, onDropTask: o.onDropTask })));
}

/**
 * @param {any} q an open question
 * @param {{ onAnswer: (text: string) => void, onGone: () => void, onDismiss: () => void, onDropTask: () => void,
 *   onLater: () => void, open: boolean, onDetails: (open: boolean) => void }} o
 */
export function deckCard(q, o) {
  const shape = cardShape(q);
  const todo = q.steps?.length > 0;
  const el = h('article', { class: `dcard deck-card${todo ? ' todo' : ''}${o.open ? ' more' : ''}`, id: `q${q.id}`, style: `--pc:${projectColor(q.project)}` });
  const opts = answers(q, todo, o.onAnswer);
  const hasMore = !!(shape.details || shape.task || shape.forAgent);
  const why = shape.why && h('div', { class: 'why', title: shape.why.length > 120 ? shape.why : null },
    h('i', { 'aria-hidden': 'true' }), h('span', { class: 'wt', html: markdown(shape.why) }));
  const title = todo ? dropEnd(shape.title, '?') : shape.title;
  el.append(...[
    h('div', { class: 'stamp', 'aria-hidden': 'true' }),
    topLine(q, shape, todo, o),
    q.flagged_at && q.flag && h('p', { class: 'qflag-said' }, `👎 ${q.flag}`),
    h('h2', { class: `dq${shape.long ? ' long' : ''}`, title }, h('a', { href: `#/q/${q.id}` }, title)),
    why,
    mediaBlock(q, o.open && hasMore && detailsBox(q, shape)),
    draftBox(q),
    opts.length > 0 && h('div', { class: 'dopts', style: `--n:${opts.length > 3 ? 2 : opts.length}` }, opts),
    shape.pickWhy && h('p', { class: 'bc' }, h('b', {}, 'Why: '), shape.pickWhy),
    q.gate_blocking && !q.blocking && h('p', { class: 'gate-note', title: `Approval gate, not on yet: ${q.blocking_reason}` }, '🛡️ Once the approval gate is on, the agent waits for this one'),
    h('div', { class: 'dfoot' },
      ownAnswer(q.id, opts.length > 0, o.onAnswer),
      h('div', { class: 'dbtns' },
        hasMore && h('button', { class: 'hb', 'aria-expanded': String(!!o.open), onclick: () => o.onDetails(!o.open) }, o.open ? 'Hide details' : 'Details'),
        h('button', { class: 'hb', title: 'Later: back in 5 hours (↓)', onclick: o.onLater }, 'Later'),
        h('button', { class: 'hb', title: 'Not needed: the card goes', onclick: o.onDismiss }, 'Not needed'))),
  ].filter(Boolean));
  el.addEventListener('click', (e) => {
    const a = /** @type {HTMLAnchorElement | null} */ (/** @type {Element} */ (e.target).closest('.see-pic'));
    if (!a || e.metaKey || e.ctrlKey) return;
    e.preventDefault();
    lightbox(a.href, a.querySelector('.see-cap')?.textContent || '');
  });
  return el;
}
