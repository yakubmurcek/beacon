// The leads as a board (docs/reference.md "Outreach"): one column per status, left to right as a lead moves on,
// the closed ones (rejected, dropped) folded into one strip at the end. Read only: a lead's status comes from its
// files and mail, so a card moves by its move buttons (an agent), never by a drag.
import { h } from './shared.js';

export const PIPE = ['not contacted', 'drafted', 'sent', 'replied', 'meeting', 'client'];
export const CLOSED = ['rejected', 'dropped'];
export const BOARD_STEP = 15;  // cards a column shows before "Show more"

/** The column a status goes in: a pipeline stage, 'closed', or a status a list's reader came up with (its own column).
 * @param {string} status */
export const colOf = (status) => (CLOSED.includes(status) ? 'closed' : status);

/**
 * @typedef {{ key: string, word: string, color: string, rows: any[] }} Col
 * @param {any[]} rows the leads, filtered and in the order each column shows them
 * @param {{ word: (k: string) => string, color: (k: string) => string, card: (r: any, mixed: boolean) => HTMLElement,
 *   shown: Record<string, number>, closedOpen: boolean, focus: string,
 *   onMore: (k: string) => void, onClosed: (open: boolean) => void }} o
 */
export function board(rows, o) {
  const extra = [...new Set(rows.map((r) => r.status))].filter((k) => k && !PIPE.includes(k) && !CLOSED.includes(k)).sort((a, b) => a.localeCompare(b));
  /** @type {Col[]} */
  const cols = [...PIPE, ...extra, 'closed'].map((key) => ({
    key, word: key === 'closed' ? 'Closed' : o.word(key), color: key === 'closed' ? 'var(--bad)' : o.color(key),
    rows: rows.filter((r) => colOf(r.status) === key) }));
  return h('div', { class: 'board', 'data-total': String(rows.length) }, cols.map((c) => column(c, o)));
}

/** @param {Col} c  @param {Parameters<typeof board>[1]} o */
function column(c, o) {
  const focus = o.focus === c.key ? ' focus' : '';
  if (c.key === 'closed' && !o.closedOpen) {  // folded: a thin strip with the count, a tap opens it
    return h('button', { type: 'button', class: `bcol bcol-shut${focus}`, 'data-col': c.key, style: `--sc:${c.color}`,
      'aria-label': `Show the ${c.rows.length} closed leads`, onclick: () => o.onClosed(true) },
    h('i'), h('span', null, 'Closed'), h('b', null, String(c.rows.length)));
  }
  const n = o.shown[c.key] || BOARD_STEP;
  const mixed = c.key === 'closed';  // rejected and dropped share a column: the band tells them apart
  return h('section', { class: `bcol${c.rows.length ? '' : ' bare'}${focus}`, 'data-col': c.key, style: `--sc:${c.color}`, 'aria-label': `${c.word}: ${c.rows.length}` },
    h('header', { class: 'bcol-h' }, h('i'), h('span', null, c.word), h('b', null, String(c.rows.length)),
      c.key === 'closed' ? h('button', { type: 'button', class: 'bcol-fold', 'aria-label': 'Fold the closed leads', onclick: () => o.onClosed(false) }, '×') : null),
    c.rows.length ? c.rows.slice(0, n).map((r) => o.card(r, mixed)) : h('p', { class: 'bcol-empty' }, 'None'),
    c.rows.length > n ? h('button', { type: 'button', class: 'more', onclick: () => o.onMore(c.key) }, `Show ${c.rows.length - n} more`) : null);
}
