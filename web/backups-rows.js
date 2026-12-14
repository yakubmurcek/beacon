// One backup row as both Labs and Machines draw it (hub/backups.py item()): an icon ringed in the row's tone, its name and
// what it holds, then how many places keep a copy and one icon per place (cloud or home), size and age, and why it is
// amber or red (else how we know). Everything goes in as text.
import { h } from './shared.js';

const PLACE_ICON = { cloud: '☁️', home: '🏠' };

/**
 * @param {{icon?: string, title?: string, sub?: string, tone?: string, copies?: string, note?: string,
 *   places?: {label: string, kind: string}[], chips?: string[]}} x
 */
export function backupRow(x) {
  const places = (x.places || []).map((p) => h('span', { class: `bk-place kind-${p.kind}` },
    h('span', { class: 'bk-place-i' }, PLACE_ICON[p.kind] || '•'), h('span', {}, p.label)));
  return h('li', { class: `bk-row tone-${x.tone || 'none'}` },
    h('span', { class: 'bk-icon' }, x.icon || '•'),
    h('div', { class: 'bk-body' },
      h('div', { class: 'bk-title' }, x.title || ''),
      x.sub ? h('div', { class: 'bk-sub' }, x.sub) : null,
      h('div', { class: 'bk-places' }, x.copies ? h('span', { class: 'bk-copies' }, x.copies) : null, places),
      x.chips?.length ? h('div', { class: 'bk-chips' }, x.chips.map((c) => h('span', { class: 'bk-chip' }, c))) : null,
      x.note ? h('div', { class: 'bk-note' }, x.note) : null));
}

/** The whole list, or one red row when nothing is readable. */
export function backupList(items) {
  return h('ul', { class: 'bk-rows' }, (items || []).map(backupRow));
}
