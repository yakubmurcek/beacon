// Project names and initials, the same on every hub page (usage, team). Loaded before the page's script.
import { api, h } from './shared.js';

// Folder names read badly ("ai-agents-usage-dashboard"): the page shows a project's own name.
// Filters, URLs and CSV keep the folder name.
// The deployment's own names come from /config.js (settings `project_names`), loaded before this file.
const PROJECT_NAMES = (window.BEACON && window.BEACON.project_names) || {};
const ACRONYMS = new Set(['ai', 'ui', 'api', 'cli', 'ios', 'qa', 'llm', 'pdf', 'csv', 'rwby', 'cts']);
export function pname(p) {
  if (!p) return p;
  if (PROJECT_NAMES[p]) return PROJECT_NAMES[p];
  if (/^\d+$/.test(p)) return `Run ${p}`;
  if (/^(local_)?[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}$/i.test(p)) return 'No project';  // a session's id, not a name
  const run = p.match(/^task-(\d{1,6})-\d{9,}$/);  // the folder one task run worked in: the task, without the run's time stamp
  if (run) return `Task ${run[1]}`;
  const words = p.replace(/^\.+(?=.)/, '').replace(/[-_]+/g, ' ').trim().split(/\s+/).map((w) => (ACRONYMS.has(w.toLowerCase()) ? w.toUpperCase() : w));
  return words.join(' ').replace(/^./, (c) => c.toUpperCase());
}
export const initials = (p) => { const w = pname(p).replace(/[^\p{L}\p{N} ]/gu, '').split(/\s+/).filter(Boolean); return (w.length > 1 ? w[0][0] + w[1][0] : (w[0] || '?').slice(0, 2)).toUpperCase(); };

// A project is a colored badge with its initials, the same on every task and decision card (2026-11-22:
// "weddings tomorrow started" read as plain text, and "Weddings:" in front of every title took the space). The
// color comes from the name, so a project keeps it on every page and every day.
export function projectHue(p) { let x = 7; for (const c of String(p || '')) x = (x * 31 + c.codePointAt(0)) >>> 0; return x % 360; }

// A project's ONE colour, a token from tokens.css, the same on every chip, bar and dot of every page (2026-12-21: "the
// colors don't match at all. Like Clean the Snow is yellow, but it's pink"). In order: the deployment's own pick
// (settings `project_colors`, a token name like "yellow"); else the palette slot Usage draws it in (/api/meta, held by
// the top projects of the last 30 days); else a spare colour picked by its name. Pages call loadProjectColors() once;
// until it answers, the slots this browser saw last paint.
export const PALETTE = ['cyan', 'violet', 'pink', 'yellow', 'blue', 'green', 'orange', 'lime', 'teal', 'sky', 'rose'];
const SPARE = ['orange', 'teal', 'sky', 'lime', 'rose'];
const PROJECT_COLORS = window.BEACON?.project_colors || {};
const SLOTS_KEY = 'hub.palette';
/**
 * Only project name -> palette slot 1..8 passes, whether it comes from the hub or from storage.
 * @param {unknown} raw
 * @returns {Record<string, number>}
 */
const cleanSlots = (raw) => Object.fromEntries(Object.entries(raw && typeof raw === 'object' ? raw : {})
  .filter(([k, v]) => /^[\p{L}\p{N} _.-]{1,80}$/u.test(k) && Number.isInteger(v) && v >= 1 && v <= 8));
/** @type {Record<string, number>} */
let slots = {};
try { slots = cleanSlots(JSON.parse(localStorage.getItem(SLOTS_KEY) || '{}')); } catch { /* private mode: the spare colours */ }
// the palette slots' colours (tokens.css --s1..--s8), so a slot whose colour he gave another project steps aside
const SLOT_COLOR = ['', 'cyan', 'violet', 'green', 'yellow', 'pink', 'lime', 'blue', 'rose'];
const PICKED = new Set(Object.values(PROJECT_COLORS).filter((c) => PALETTE.includes(c)));
/**
 * @param {string | null | undefined} p
 * @param {Record<string, number>} [slotOf] the palette slots to use (Usage passes its own); else the ones read here
 * @param {Record<string, number>} [held] the slots the hub gave out, the same on every page
 * @returns {string} a CSS colour, e.g. `var(--yellow)`
 */
export function projectColor(p, slotOf = slots, held = slots) {
  const key = p || 'personal';
  const named = PROJECT_COLORS[key];
  if (PALETTE.includes(named)) return `var(--${named})`;
  const slot = slotOf[key];
  if (slot && !PICKED.has(SLOT_COLOR[slot])) return `var(--s${slot})`;
  // a spare colour nobody picked and no slot holds
  const used = new Set([...PICKED, ...Object.values(held).map((n) => SLOT_COLOR[n])]);
  const free = SPARE.filter((c) => !used.has(c));
  // a top project whose slot colour was picked away, and Personal, each keep a spare of their own: picked by name alone
  // the two biggest, Beacon and Personal, were the same rose side by side in every bar (2026-12-24)
  // (from `held`, the hub's own slots: Usage lends free ones for a day, which must not move anyone's colour)
  const own = ['personal', ...Object.keys(held).filter((p) => p !== 'personal' && PICKED.has(SLOT_COLOR[held[p]]) && !PALETTE.includes(PROJECT_COLORS[p]))
    .sort((a, b) => held[a] - held[b])].slice(0, free.length && Math.max(1, free.length - 1));
  if (own.includes(key)) return `var(--${free[own.indexOf(key)]})`;
  // the rest share what is left, chosen by the name so it stays put
  const left = free.slice(own.length);
  const pool = left.length ? left : PALETTE.filter((c) => !PICKED.has(c));  // never a colour he gave another project
  return `var(--${pool[projectHue(key) % pool.length]})`;
}
async function readSlots() {
  try {
    const meta = await api('/api/meta');
    const next = cleanSlots(meta?.palette);
    const changed = JSON.stringify(next) !== JSON.stringify(slots);
    slots = next;
    try { localStorage.setItem(SLOTS_KEY, JSON.stringify(slots)); } catch { /* blocked: fine for this visit */ }
    return changed;
  } catch { return false; }
}
const slotsRead = readSlots();
/** The palette slots, read once per page; true when they changed since the last visit (the page repaints). */
export const loadProjectColors = () => slotsRead;
// every page that imports this file refreshes the slots once; a page that draws chips repaints on `hub:colors`
void loadProjectColors().then((changed) => { if (changed) dispatchEvent(new Event('hub:colors')); });
export const projChip = (p, extra) => h('span', { class: 'proj-chip', style: `--pc:${projectColor(p)}`, title: pname(p) || 'Personal' },
  h('span', { class: 'proj-av', 'aria-hidden': 'true' }, p && p !== 'personal' ? initials(p) : '★'),
  h('span', { class: 'proj-name' }, (p && p !== 'personal' ? pname(p) : 'Personal') + (extra ? ` ${extra}` : '')));
// A title that starts with its project ("Weddings: the mail …", "Sleep Like CEO 1.1: try …") drops it, the
// badge says it. Returns [title, what followed the name ("1.1"), shown in the badge].
const foldName = (x) => String(x || '').toLowerCase().normalize('NFD').replace(/[^a-z0-9]/g, '');
export function dropProject(title, slug) {
  const m = String(title || '').match(/^([^:?]{2,40}):\s+(\S.*)$/s);
  if (!m || !slug || slug === 'personal') return [title, ''];
  const name = pname(slug), lead = m[1].trim(), rest = m[2].charAt(0).toUpperCase() + m[2].slice(1);
  if ([foldName(slug), foldName(name)].includes(foldName(lead))) return [rest, ''];
  if (!lead.toLowerCase().startsWith(name.toLowerCase() + ' ')) return [title, ''];
  const left = lead.slice(name.length).trim();
  return [rest, rest.includes(left) ? '' : left];
}
/** What the title said between the project and its colon stays: "Beacon notifications replace Telegram: urgent vs normal"
 * once read "Urgent vs normal". @param {{ title: string, project: string | null }} t */
export function shortTitle(t) {
  const [rest, left] = dropProject(t.title, t.project);
  const about = left.replace(/^[^\p{L}\p{N}]+|[^\p{L}\p{N}]+$/gu, '');  // "Shop (mobile): …" is about mobile
  const names = about && !/^v?[\d.]+$/i.test(about);  // a bare version ("Shop 1.1: …") says nothing of it
  return names ? `${about.charAt(0).toUpperCase()}${about.slice(1)}: ${t.title.slice(-rest.length)}` : rest;
}
