// One backup row as both Labs and Machines draw it (hub/backups.py item()): an icon ringed in the row's tone, its name and
// what it holds, then how many places keep a copy and one icon per place (cloud or home), size and age, and why it is
// amber or red (else how we know). Everything goes in as text.
import { h } from './shared.js';

const PLACE_ICON = { cloud: '☁️', home: '🏠' };

/**
 * One folder of the Mac copy: icon, name, size and file count, and its own check against atlas (all on atlas ✓, or what
 * differs). Hidden folders come as one line that opens to each of them.
 * @typedef {{icon?: string, name?: string, size?: string, count?: string, check?: string, tone?: string,
 *   parts?: Folder[]}} Folder
 * @param {Folder} f
 */
function folderLine(f) {
  const head = [h('span', { class: 'bk-f-i' }, f.icon || '•'),
    h('span', { class: 'bk-f-name' }, f.name || ''),
    h('span', { class: 'bk-f-meta' }, [f.size, f.count].filter(Boolean).join(' · ')),
    h('span', { class: `bk-f-check tone-${f.tone || 'none'}` }, f.check || '')];
  if (!f.parts?.length) return h('li', { class: 'bk-f' }, head);
  return h('li', { class: 'bk-f' }, h('details', {}, h('summary', {}, head),
    h('ul', { class: 'bk-folders bk-parts' }, f.parts.map(folderLine))));
}

/** @param {{folders?: Folder[], apps?: Folder[], checked?: string, proof?: string}} x */
function folderProof(x) {
  if (!x.folders?.length) return null;
  return h('div', { class: 'bk-proof' },
    h('div', { class: 'bk-proof-head' }, [x.proof || 'Every folder, Mac against atlas', x.checked].filter(Boolean).join(' · ')),
    h('ul', { class: 'bk-folders' }, x.folders.map(folderLine)),
    x.apps?.length ? h('div', { class: 'bk-proof-head' }, 'Inside app data') : null,
    x.apps?.length ? h('ul', { class: 'bk-folders' }, x.apps.map(folderLine)) : null);
}

/**
 * @param {{icon?: string, title?: string, sub?: string, tone?: string, copies?: string, note?: string,
 *   places?: {label: string, kind: string}[], chips?: string[], folders?: Folder[], apps?: Folder[], checked?: string, proof?: string}} x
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
      x.note ? h('div', { class: 'bk-note' }, x.note) : null,
      folderProof(x)));
}

/** The whole list, or one red row when nothing is readable. */
export function backupList(items) {
  return h('ul', { class: 'bk-rows' }, (items || []).map(backupRow));
}
