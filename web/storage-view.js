// The Storage tab on Machines: where his data lives, disk by disk (GET /api/storage, hub/storage.py). The numbers come
// from one hand-measured JSON (settings storage.file), free space read live where the hub can (`now`, `drift`); this
// file only draws them: stacked disk bars, the plan with its copy dots, how much of the iCloud pile is in the photo
// library, old backups as boxes, RAW per year, every memory card, and the Mac. Everything goes in as text; colours are chart tokens picked by class (machines.css).
import { api, emptyState, h } from './shared.js';

const COLORS = new Set(['s1', 's2', 's3', 's4', 's5', 's6', 's7', 's8', 'other', 'dim']);

/** @param {number} gb */
const size = (gb) => (gb >= 1000 ? `${(gb / 1000).toFixed(1)} TB` : `${Math.round(gb)} GB`);

/** The colour class of a kind: its chart token, or hatched free space. */
function tint(kinds, key) {
  if (key === 'free') return 'sg-free';
  const c = kinds[key]?.color;
  return COLORS.has(c) ? `sg-${c}` : 'sg-other';
}

const label = (kinds, key) => kinds[key]?.label || key;

function panel(icon, title, ...kids) {
  return h('section', { class: 'panel st-panel' }, h('div', { class: 'panel-head' }, h('h2', {}, `${icon} ${title}`)), ...kids);
}

const lead = (text) => (text ? h('p', { class: 'st-lead' }, text) : null);
const note = (text) => (text ? h('p', { class: 'st-note' }, text) : null);
const fold = (title, ...kids) => h('details', { class: 'st-fold' }, h('summary', {}, title), ...kids);

function top(m) {
  return h('section', { class: 'panel st-top' },
    h('div', { class: 'st-head' }, m.headline || 'Where your data lives'),
    lead(m.lead),
    m.stats?.length ? h('div', { class: 'st-stats' }, m.stats.map((x) =>
      h('div', { class: `st-stat tone-${x.tone || 'none'}` }, h('b', {}, x.value || ''), h('span', {}, x.label || '')))) : null,
    measured(m));
}

/** When the map was measured, and whether the disks read live since agree with it (hub/storage.py overlay). */
function measured(m) {
  const live = (m.disks || []).filter((d) => d.now).length;
  const drifted = m.drifted || 0;
  if (drifted) {
    return h('p', { class: 'st-measured st-drift' },
      `⚠️ ${drifted} ${drifted === 1 ? 'disk has' : 'disks have'} changed since this map was measured (${m.measured || '?'}): `
      + 'its free space is read live below, what fills it is out of date until it is measured again');
  }
  return h('p', { class: 'st-measured' }, `📏 Measured by hand ${m.measured || ''}`
    + (live ? `; free space on ${live} ${live === 1 ? 'disk' : 'disks'} read live and still matches` : ', not a live read'));
}

/** A disk's live line: its free space now, how far the map is off, or why it can't be read. */
function liveLine(d) {
  if (d.drift) return h('span', { class: 'st-warn' }, ` · ⚠️ ${d.drift}`);
  if (d.now) return h('span', { class: 'st-live' }, ` · 🟢 ${size(d.now.free)} free now`);
  return d.live_note ? h('span', {}, ` · ${d.live_note}`) : null;
}

function legend(kinds, used) {
  return h('div', { class: 'st-key' }, [...used].map((k) =>
    h('span', {}, h('i', { class: tint(kinds, k) }), label(kinds, k))));
}

function disks(m, kinds) {
  const list = m.disks || [];
  if (!list.length) return null;
  const max = Math.max(...list.map((d) => d.gb || 0), 1);
  const used = new Set(list.flatMap((d) => (d.parts || []).map((p) => p[0])));
  return panel('🗺️', 'Every disk, filled by what is on it',
    legend(kinds, used),
    h('div', { class: 'st-disks' }, list.map((d) => h('div', { class: 'st-disk' },
      h('div', { class: 'st-disk-name' }, h('b', {}, `${d.icon || '💽'} ${d.name || ''}`),
        h('small', {}, d.sub || '', d.warn ? h('span', { class: 'st-warn' }, ` · ⚠️ ${d.warn}`) : null, liveLine(d))),
      h('div', { class: 'st-bar', style: `width:${((d.gb || 0) / max) * 100}%` }, (d.parts || []).map(([k, gb, l]) =>
        h('div', { class: tint(kinds, k), style: `flex:${gb}`, title: `${label(kinds, k)} ${size(gb)}` },
          gb / max > 0.12 ? h('span', {}, `${l || label(kinds, k)} ${size(gb)}`) : null)))))),
    note(m.disks_note));
}

function dots(n) {
  return h('span', { class: `st-dots n-${Math.min(n || 0, 2)}`, title: `${n || 0} ${n === 1 ? 'copy' : 'copies'}` },
    [0, 1].map((i) => h('i', { class: i < (n || 0) ? 'on' : '' })));
}

function plan(m) {
  if (!m.plan?.length) return null;
  return panel('➡️', 'What goes where, and why',
    lead('Dots = copies after the move. Two filled means one disk can die without losing it; one red means a single copy.'),
    h('ul', { class: 'st-plan' }, m.plan.map((x) => h('li', { class: x.done ? 'done' : '' },
      h('div', { class: 'st-from' }, h('b', {}, `${x.icon || ''} ${x.name || ''}`), h('span', {}, x.now || '')),
      h('span', { class: 'st-arrow', 'aria-hidden': 'true' }, '→'),
      h('div', { class: 'st-to' }, h('b', {}, x.to || ''), dots(x.copies)),
      h('p', { class: 'st-why' }, x.why || '')))),
    m.plan_note ? fold('Why not a second copy of everything?', h('p', {}, m.plan_note)) : null);
}

function overlap(o) {
  if (!o?.rows?.length) return null;
  const max = Math.max(...o.rows.map((r) => r[1]), 1);
  return panel('📱', 'iPhone photos: how much is in the photo library already',
    lead(o.lead),
    h('div', { class: 'st-key' }, h('span', {}, h('i', { class: 'sg-name' }), 'same file name in the library'),
      h('span', {}, h('i', { class: 'sg-s1' }), 'same name and size: a real match')),
    h('div', { class: 'st-ov' }, o.rows.map(([n, total, byName, real]) => h('div', { class: 'st-ov-row' },
      h('b', {}, n),
      h('div', { class: 'st-ov-track', style: `width:${(total / max) * 100}%` },
        h('div', { class: 'sg-name', style: `width:${(byName / total) * 100}%` }),
        h('div', { class: 'sg-s1', style: `width:${(real / total) * 100}%` })),
      h('span', {}, `${total} GB: ${byName} by name, ${real} real`)))),
    o.verdict ? h('p', { class: 'st-verdict' }, `👉 ${o.verdict}`) : null,
    o.note ? fold('Why names match but sizes don’t', h('p', {}, o.note)) : null);
}

function oldBackups(b) {
  if (!b?.items?.length) return null;
  return panel('📦', `Old computer backups: ${b.items.length} left`,
    lead(b.lead),
    h('div', { class: 'st-boxes' }, b.items.map((x) => {
      const s = Math.max(120, Math.sqrt(x.gb || 0) * 11);
      return h('div', { class: 'st-box', style: `width:min(100%,${Math.round(s * 1.3)}px);min-height:${Math.round(s * 0.55)}px` },
        h('b', { class: 'st-box-gb' }, size(x.gb || 0)), h('b', {}, `${x.icon || ''} ${x.name || ''}`),
        h('small', {}, `on ${x.where || '?'} · ${x.what || ''}`));
    })));
}

function growth(g) {
  if (!g?.years?.length) return null;
  const max = Math.max(...g.years.map((y) => y[1]), 1);
  return panel('📈', 'Cosplay RAW per year',
    lead(g.lead),
    h('div', { class: 'st-years' }, g.years.map(([y, gb]) => h('div', { class: 'st-year' },
      h('span', { class: 'st-year-v' }, size(gb)),
      h('div', { class: 'st-year-bar sg-s8', style: `height:${(gb / max) * 100}%` }),
      h('span', { class: 'st-year-y' }, String(y))))),
    note(g.note));
}

function cards(c) {
  if (!c?.items?.length) return null;
  return panel('🎞️', 'Every memory card checked: nothing lives only on a card',
    lead(c.lead),
    h('div', { class: 'st-cards' }, c.items.map((x) => h('div', { class: 'st-card' },
      h('b', {}, `💳 ${x.name || ''}`), h('span', { class: 'st-card-held' }, x.held || ''),
      h('span', { class: 'st-card-job' }, x.job || ''),
      h('span', { class: `st-chip ${x.ok ? 'ok' : ''}` }, x.state || '')))),
    note(c.note));
}

function mac(mc, kinds) {
  if (!mc) return null;
  const rows = mc.rows || [];
  const max = Math.max(...rows.map((r) => r[1]), 1);
  return panel('💻', 'Your Mac: what fills it, and what a reset brings back',
    lead(mc.lead),
    h('div', { class: 'st-mac' }, rows.map(([n, gb, k]) => h('div', { class: 'st-mac-row' },
      h('span', {}, n), h('div', { class: tint(kinds, k), style: `width:${(gb / max) * 100}%` }), h('b', {}, `${gb} GB`)))),
    mc.verdict ? h('p', { class: 'st-verdict' }, `🔁 ${mc.verdict}`) : null,
    mc.groups?.length ? h('div', { class: 'st-cols' }, mc.groups.map((g) => h('div', { class: `st-col tone-${g.tone || 'none'}` },
      h('h3', {}, g.title || ''),
      h('ul', {}, (g.items || []).map(([a, b]) => h('li', {}, h('b', {}, a), h('span', {}, b))))))) : null,
    mc.moves?.length ? fold('Biggest piles you could move instead of wiping', h('ul', { class: 'st-moves' }, mc.moves.map((x) => h('li', {}, x)))) : null,
    note(mc.note));
}

/** A step that waits on a decision card shows the card's state, read live. */
function nextStep(x) {
  const state = h('span', { class: 'st-q' });
  if (x.question) {
    const link = h('a', { href: `/decisions#/q/${x.question}` }, 'Open the card →');
    state.append(link);
    api(`/api/questions/${x.question}`).then((q) => {
      if (q?.status && q.status !== 'open') {
        state.replaceChildren(h('span', { class: 'st-chip ok' }, `✅ answered${q.answer ? `: ${q.answer}` : ''}`), ' ', link);
      } else state.prepend(h('span', { class: 'st-chip wait' }, '⏳ waiting on you'), ' ');
    }).catch(() => {});
  }
  return h('li', {}, h('b', {}, `${x.who || ''}: `), x.text || '', x.question ? [' ', state] : null);
}

function next(m) {
  if (!m.next?.length) return null;
  return h('section', { class: 'panel st-next' }, h('div', { class: 'panel-head' }, h('h2', {}, '👉 Do this now')),
    h('ol', {}, m.next.map(nextStep)));
}

function table(t) {
  if (!t?.rows?.length) return null;
  return h('section', { class: 'panel st-panel' }, fold('📋 Full measured table',
    h('div', { class: 'st-scroll' }, h('table', { class: 'st-table' },
      h('thead', {}, h('tr', {}, (t.head || []).map((c) => h('th', {}, c)))),
      h('tbody', {}, t.rows.map((r) => h('tr', {}, r.map((c, i) => h('td', { 'data-l': t.head?.[i] || '' }, c)))))))));
}

let drawn = { from: null, nodes: [] };  // the 30 s refresh redraws the page: the same map keeps its nodes (open folds stay)

/** The whole tab from GET /api/storage ({map} or {map: null, error}). */
export function storageView(storage) {
  if (!storage) return emptyState('💾', 'Reading the storage map…');
  if (drawn.from !== storage) drawn = { from: storage, nodes: build(storage) };
  return drawn.nodes;
}

function build(storage) {
  const m = storage.map;
  if (!m) return emptyState('💾', storage.error || 'No storage map yet.', 'Measure the disks, then set settings storage.file.');
  const kinds = m.kinds || {};
  return [top(m), next(m), disks(m, kinds), plan(m), overlap(m.overlap), oldBackups(m.old_backups), growth(m.growth),
    cards(m.cards), mac(m.mac, kinds), table(m.table), m.sources ? h('p', { class: 'st-note st-src' }, `Source: ${m.sources}`) : null];
}
