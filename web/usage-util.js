// Usage page helpers: DOM and SVG building, colours, number and time formats.
import { h, num, s } from './shared.js';
import { pname, projectColor as oneColor } from './names.js';
import { state } from './usage-state.js';

export const svgText = (attrs, text) => s('text', attrs, text);

// Color follows the entity: fixed slots, never assigned by rank.
export const slotColor = (n) => (n ? `var(--s${n})` : 'var(--other)');
// a project with a slot or his own pick gets its one colour (names.js), the rest fold into Other
const PICKED = window.BEACON?.project_colors || {};
export const projectColor = (p) => (state.colors[p] || PICKED[p] ? oneColor(p, state.colors) : 'var(--other)');

// The recent top projects (from the hub) own a color in every view, so a color always
// means the same project; everything else stays gray rather than borrowing one.
// The period's busiest projects that hold no slot borrow one no project on screen uses,
// so the top of the day is never gray.
export function assignColors(d) {
  const out = { ...state.meta.palette };
  const shown = (d?.by_project || []).filter((p) => !p.name.startsWith('(')).sort((a, b) => b.active_min - a.active_min);
  const taken = new Set(shown.map((p) => out[p.name]).filter(Boolean));
  const free = [1, 2, 3, 4, 5, 6, 7, 8].filter((n) => !taken.has(n));
  for (const p of shown.slice(0, 8)) if (!out[p.name] && free.length) out[p.name] = free.shift();
  return out;
}
// A session's name: its task's title or a short model-written one (the hub sets `title`),
// else the start of its first prompt, else the project.
export function sessName(x) {
  if (x.title) return x.title;
  const q = (x.first_prompt || '').replace(/^\[(scheduled|mid-run)\] /, '').replace(/[`*_#>]/g, '').trim();
  if (!q) return pname(x.project);
  const cut = q.split(/(?<=[.!?])\s|\n/)[0];
  return cut.length > 48 ? dropLastWord(cut.slice(0, 46)) + '…' : cut;
}
// The text without its last, maybe cut-off word and the spaces before it (one word only: unchanged).
function dropLastWord(s) {
  let i = s.length;
  while (i > 0 && !/\s/.test(s[i - 1])) i--;
  return i > 0 ? s.slice(0, i).trimEnd() : s;
}
// Enter and Space both press a drawn button, as on a real one (Space alone would scroll the page).
export const onPress = (fn) => (e) => {
  if (e.key !== 'Enter' && e.key !== ' ') return;
  e.preventDefault();
  fn();
};
export const swatch = (color) => h('i', { class: 'sw', style: `background:${color}` });

export function fmtTok(n) {
  n = n || 0;
  if (n >= 1e9) return (n / 1e9).toFixed(2) + 'B';
  if (n >= 1e6) return (n / 1e6).toFixed(1) + 'M';
  if (n >= 1e3) return (n / 1e3).toFixed(1) + 'k';
  return String(n);
}
export function fmtMin(m) {
  m = Math.round(m || 0);
  if (m < 60) return m + 'm';
  return Math.floor(m / 60) + 'h ' + String(m % 60).padStart(2, '0') + 'm';
}
export const fmtDur = (sec) => (sec < 60 ? Math.round(sec) + 's' : fmtMin(sec / 60));
export function addDays(date, n) {
  const d = new Date(date + 'T12:00:00Z');
  d.setUTCDate(d.getUTCDate() + n);
  return d.toISOString().slice(0, 10);
}
export const weekday = (date) => (new Date(date + 'T12:00:00Z').getUTCDay() + 6) % 7; // Monday = 0
export const WEEKDAYS = ['Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun'];
// Touch screens tap, they don't click.
export const CLICK = matchMedia('(hover: none)').matches ? 'tap' : 'click';
export const cap = (w) => w[0].toUpperCase() + w.slice(1);
export const WEEKDAY_NAMES = ['Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday', 'Saturday', 'Sunday'];
export function niceMax(v) {
  if (v <= 0) return 1;
  const p = 10 ** Math.floor(Math.log10(v));
  // Fine steps, so a $502 day tops out at $600, not $1,000 (the half line stays round too).
  return [1, 1.2, 1.5, 2, 2.5, 3, 4, 5, 6, 8, 10].map((m) => m * p).find((x) => x >= v);
}
export const sum = (xs) => xs.reduce((a, b) => a + b, 0);
// Axis tops for minutes, in hours whose half is a whole hour too (so 0 / 12h / 24h, not 12.5h / 25h).
export const niceHours = (m) => ([1, 2, 4, 6, 8, 12, 16, 20, 24, 30, 36, 48, 60, 72, 96].find((x) => x * 60 >= m) ?? Math.ceil(m / 1440) * 24) * 60;
// Lowercase without accents, the same as the hub's search: "ucet" finds "Účet".
export const fold = (s) => (s || '').normalize('NFKD').replace(/\p{M}/gu, '').toLowerCase();
// "1 prompt", "2 prompts".
export const count = (n, word) => `${num(n)} ${word}${n === 1 ? '' : 's'}`;
export const fmtShare = (f) => (f > 0 && f < 0.005 ? '<1%' : Math.round(f * 100) + '%');

// Per-viewer UI preferences; storage can be missing or blocked.
export const prefs = {
  get(k, d) { try { return localStorage.getItem('usage.' + k) || d; } catch { return d; } },
  set(k, v) { try { localStorage.setItem('usage.' + k, v); } catch { /* ignore */ } },
};
