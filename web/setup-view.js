// The Setup tab on Machines: what his setup can give each machine, what is on, and the one command that adds a part.
// Reads `setup` of GET /api/machines (hub/parts.py): the parts and their words come from his own setup repo, the state
// from the jobs each machine reports. A machine that sends no reports says so; its parts are never guessed.
import { ago, copyText, dayMonth, emptyState, h, toast } from './shared.js';
import { icon, logo } from './machines-panel.js';
import { osOf } from './machines-words.js';

/** The pictures a part can ask for by name (`icon` in the registry), 24x24 strokes. @type {Record<string, string>} */
const PICTURE = {
  key: 'M15 7a4 4 0 1 1-3.4 6.1L8 16.7V19H5.5v2.5H2v-3l7.9-7.9A4 4 0 0 1 15 7Z',
  shield: 'M12 3l7.5 2.8v5.4c0 4.6-3 8-7.5 9.8-4.5-1.8-7.5-5.2-7.5-9.8V5.8ZM9 12l2.2 2.2L15.2 10',
  lock: 'M6 11h12v9H6zM8.5 11V8a3.5 3.5 0 0 1 7 0v3M12 15v1.5',
  book: 'M5 4.5A1.5 1.5 0 0 1 6.5 3H19v15H6.5A1.5 1.5 0 0 0 5 19.5ZM5 19.5A1.5 1.5 0 0 0 6.5 21H19v-3M9 7.5h6',
  brain: 'M12 5a3 3 0 1 0-6 .1 4 4 0 0 0-2.5 5.8 4 4 0 0 0 .5 6.6A4 4 0 1 0 12 18ZM12 5a3 3 0 1 1 6 .1 4 4 0 0 1 2.5 5.8 4 4 0 0 1-.5 6.6A4 4 0 1 1 12 18Z',
  notes: 'M6 3h9l4 4v14H6zM15 3v4h4M9.5 12h6M9.5 16h4',
  search: 'M11 4a7 7 0 1 0 0 14 7 7 0 0 0 0-14ZM20.5 20.5 16 16',
  agents: 'M4 8h11v9H4zM9.5 4.5V8M7.5 12h.01M11.5 12h.01M18 11h2v9H9v-1',
  pulse: 'M3 12h4l3 7 4-14 3 7h4',
  mic: 'M12 3a3 3 0 0 0-3 3v5a3 3 0 0 0 6 0V6a3 3 0 0 0-3-3ZM5.5 11a6.5 6.5 0 0 0 13 0M12 17.5V21',
  wave: 'M4 10v4M8 7v10M12 4v16M16 8v8M20 10.5v3',
  drop: 'M12 3v11M7.5 10l4.5 4.5L16.5 10M4 16v4h16v-4',
  image: 'M4 5h16v14H4zM4 16l4.5-4.5L13 16l2.5-2.5L20 18M15.5 9h.01',
  backup: 'M5 6c0-1.7 3.1-3 7-3s7 1.3 7 3-3.1 3-7 3-7-1.3-7-3ZM5 6v12c0 1.7 3.1 3 7 3s7-1.3 7-3V6M5 12c0 1.7 3.1 3 7 3s7-1.3 7-3',
  box: 'M4 8l8-4.5L20 8v8l-8 4.5L4 16ZM4 8l8 4.5L20 8M12 12.5v8',
  folder: 'M3 6h6l2 2.5h10V19H3zM8.5 13.5l2.2 2.2 4-4',
  broom: 'M19 3l-7 8M8 10.5l5.5 4.5M8 10.5C6.5 14 5 16 3 17.5L10 21c2-1.5 3.3-3.5 3.5-6',
  grid: 'M4 4h6.5v6.5H4zM13.5 4H20v6.5h-6.5zM4 13.5h6.5V20H4zM13.5 13.5H20V20h-6.5z',
  terminal: 'M3 5h18v14H3zM7 10l3 2.5L7 15M12.5 15H17',
  sliders: 'M4 7h9M17 7h3M15 5v4M4 12h3M11 12h9M9 10v4M4 17h11M19 17h1M17 15v4',
  timer: 'M12 6a7.5 7.5 0 1 0 0 15 7.5 7.5 0 0 0 0-15ZM12 10v4M9.5 2.5h5',
  gamepad: 'M7 8h10a5 5 0 0 1 5 5c0 5-3.5 6-5.5 3h-9C5.5 19 2 18 2 13a5 5 0 0 1 5-5ZM8 11v3M6.5 12.5h3M15.5 12h.01M17.5 13.5h.01',
  sun: 'M12 8a4 4 0 1 0 0 8 4 4 0 0 0 0-8ZM12 2.5v2M12 19.5v2M2.5 12h2M19.5 12h2M5.3 5.3l1.4 1.4M17.3 17.3l1.4 1.4M18.7 5.3l-1.4 1.4M6.7 17.3l-1.4 1.4',
  browser: 'M3 5h18v14H3zM3 9.5h18M9.5 12.5l5 4M14.5 12.5l-5 4',
};
const TINTS = 5;  // the topics' colours (setup.css .t-0 to .t-4)

/** @typedef {{id: string, title: string, group: string, icon: string, gives: string, state: string, why: string | null,
 *   used_at: number | null, add: string | null, after: string | null, undo: string | null}} Part */
/** @typedef {{machine: string, label: string, role: string | null, os: string | null, reports: boolean, seen_at: number | null, parts: Part[]}} Box */

const picture = (p, size) => icon(PICTURE[p.icon] || PICTURE.box, size);
/** @param {Box} b @param {string} st */
const having = (b, st) => b.parts.filter((p) => p.state === st).length;

async function copy(text, what) {
  toast((await copyText(text)) ? what : 'Copy did not work here: select the command by hand');
}

/** What a machine's tile says under its name. @param {Box} b */
function boxWords(b) {
  const on = having(b, 'on'), bad = having(b, 'failing');
  if (!b.reports && !on) return 'Nothing known';
  return bad ? `${on} on, ${bad} failing` : `${on} on`;
}

/** One machine: its logo, how its parts are doing as a bar, and a word. @param {Box} b @param {boolean} open */
function boxTile(b, open) {
  const mix = ['on', 'failing', 'off', 'unknown'].map((st) => /** @type {[string, number]} */ ([st, having(b, st)])).filter(([, n]) => n);
  return h('a', { class: `su-box${open ? ' on' : ''}`, href: `#/setup/${encodeURIComponent(b.machine)}`, 'aria-current': open ? 'true' : null },
    h('span', { class: 'su-logo' }, logo(osOf({ role: b.role, tailscale: { os: b.os } }), 18)),
    h('b', { translate: 'no' }, b.label), h('small', {}, boxWords(b)),
    h('span', { class: 'su-mix', 'aria-hidden': 'true' }, mix.map(([st, n]) => h('i', { class: `is-${st}`, style: `flex-grow:${n}` }))));
}

/** A part he can add now: what he gets, the one command, and his steps in pictures. @param {Part} p @param {Box} b */
function addCard(p, b) {
  const steps = [['copy', 'Copy'], [PICTURE.terminal, `Paste in Terminal on the ${b.label}`], [PICTURE.lock, 'Your password, GitHub sign-in'],
    p.after ? ['check', p.after] : null].filter((x) => x !== null);
  return h('section', { class: 'panel su-add' },
    h('span', { class: 'su-big' }, picture(p, 34)),
    h('div', { class: 'su-what' }, h('h2', {}, p.title), h('p', {}, p.gives)),
    h('div', { class: 'su-cmd' }, h('code', { translate: 'no', tabindex: 0, 'aria-label': `The command that adds ${p.title}` }, p.add),
      h('button', { type: 'button', class: 'su-copy', onclick: () => copy(p.add, `Copied: paste it in Terminal on the ${b.label}`) }, icon('copy', 16), 'Copy')),
    h('ol', { class: 'su-steps' }, steps.map(([ic, words]) => h('li', {}, icon(ic, 16), words))));
}

/** The one word a part's line ends with. Off and not known are said once, by the heading over them. @param {Part} p */
function stateWord(p) {
  if (p.state === 'failing') return h('a', { class: 'su-st', href: '#/jobs', title: p.why || null }, 'Failing');
  if (p.state === 'on') return h('span', { class: 'su-st' }, p.used_at ? `Used ${ago(p.used_at)}` : 'On');
  return p.used_at ? h('span', { class: 'su-st' }, `Last used ${dayMonth(p.used_at)}`) : null;
}

/** One part as a line: its picture, its name, what it gives, its state. @param {Part} p */
function partRow(p) {
  return h('li', { class: `su-part is-${p.state}` },
    h('span', { class: 'su-ic' }, picture(p, 18)),
    h('span', { class: 'su-txt' }, h('b', {}, p.title), h('small', {}, p.gives)),
    stateWord(p),
    p.undo && p.state === 'on' ? h('button', { type: 'button', class: 'su-undo', onclick: () => copy(p.undo, `Copied: it takes ${p.title} off again`) }, 'Copy undo') : null);
}

/** A machine that sends nothing: said once, instead of a guess on every part. @param {Box} b */
function silent(b) {
  const some = having(b, 'on') > 0;
  return h('p', { class: 'su-silent' }, icon('info', 18),
    h('span', {}, h('b', {}, some ? `Little is known about ${b.label}.` : `Nothing is known about ${b.label}.`),
      ` No reports${b.seen_at ? ` since ${dayMonth(b.seen_at)}` : ''}, so any ${some ? 'other part' : 'part below'} may be on or not.`));
}

/** The parts that can't be added alone, by what is known of them: [heading, parts]. @param {Box} b @param {Part[]} rest
 * @returns {[string, Part[]][]} */
function sections(b, rest) {
  const of = (/** @type {string[]} */ ...st) => rest.filter((p) => st.includes(p.state));
  const adds = b.parts.some((p) => p.add);
  /** @type {[string, Part[]][]} */
  const all = [['Active', of('failing', 'on')], ["Not on it, can't be added alone yet", of('off')],
    [!b.reports && adds ? "Can't be added alone yet" : 'Not known', of('unknown')]];
  return all.filter(([, ps]) => ps.length);
}

/** @param {Box[]} boxes @param {string | undefined} name @param {string} query */
export function setupView(boxes, name, query) {
  const b = boxes.find((x) => x.machine === name) || boxes[0];
  if (!b) return emptyState('🧩', 'No setup parts yet.', 'They come from the parts list in your setup repo.');
  const parts = b.parts.filter((p) => !query || `${p.title} ${p.gives} ${p.group}`.toLowerCase().includes(query));
  const ready = parts.filter((p) => p.add && !['on', 'failing'].includes(p.state));
  const rest = parts.filter((p) => !ready.includes(p));
  const all = [...new Set(boxes.flatMap((x) => x.parts.map((p) => p.group)))].sort((a, z) => a.localeCompare(z));  // a topic keeps its colour on every machine
  /** @param {Part[]} ps */
  const board = (ps) => h('div', { class: 'su-board' }, [...new Set(ps.map((p) => p.group))].map((g) =>
    h('section', { class: `panel su-group t-${all.indexOf(g) % TINTS}` }, h('h3', {}, g), h('ul', {}, ps.filter((p) => p.group === g).map(partRow)))));
  return [
    h('nav', { class: 'su-boxes', 'aria-label': 'Machine' }, boxes.map((x) => boxTile(x, x === b))),
    b.reports ? null : silent(b),
    ready.length ? h('h2', { class: 'su-h' }, 'Can be added now') : null, ready.map((p) => addCard(p, b)),
    sections(b, rest).flatMap(([title, ps]) => [h('h2', { class: 'su-h' }, title), board(ps)]),
    parts.length ? null : emptyState('🔎', 'No part matches.'),
  ].flat().filter(Boolean);
}
