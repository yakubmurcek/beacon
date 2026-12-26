// The one-line capture of Tasks: "Call the plumber #house !1 tomorrow 14:00" becomes a title, project, priority and due.
import { pragueToday } from './shared.js';

// Full day names only: "po", "ne", "so", "sun" are everyday words in a title.
const WEEKDAYS = [['sunday', 'neděle', 'nedele', 'v neděli', 'v nedeli'], ['monday', 'mon', 'pondělí', 'pondeli'], ['tuesday', 'tue', 'úterý', 'utery'],
  ['wednesday', 'wed', 'středa', 'streda', 've středu', 've stredu'], ['thursday', 'thu', 'čtvrtek', 'ctvrtek'], ['friday', 'fri', 'pátek', 'patek'],
  ['saturday', 'sobota', 'v sobotu']];
const DAY_WORDS = { today: 0, dnes: 0, tomorrow: 1, tmrw: 1, zítra: 1, zitra: 1, 'next week': 7, 'příští týden': 7, 'pristi tyden': 7 };

/** The day itself when the calendar has it (not 31 February), else null. @param {string} iso */
function realDay(iso) {
  const at = new Date(`${iso}T12:00Z`);
  return !Number.isNaN(at.getTime()) && at.toISOString().slice(0, 10) === iso ? iso : null;
}

/** @param {string} word @returns {string | null} the ISO day a word names */
export function dayFor(word) {
  const w = word.toLowerCase();
  if (Object.hasOwn(DAY_WORDS, w)) return pragueToday(DAY_WORDS[w]);  // own words only: "constructor" is a title word
  const wd = WEEKDAYS.findIndex((names) => names.includes(w));
  if (wd >= 0) {
    const now = new Date(pragueToday() + 'T12:00Z').getUTCDay();
    return pragueToday(((wd - now + 7) % 7) || 7);
  }
  if (/^\d{4}-\d{2}-\d{2}$/.test(w)) return realDay(w);
  const m = w.match(/^(\d{1,2})\.\s?(\d{1,2})\.(\d{4})?$/);  // 24.12. or 24.12.2026
  if (!m) return null;
  const today = pragueToday();
  const iso = `${m[3] || today.slice(0, 4)}-${m[2].padStart(2, '0')}-${m[1].padStart(2, '0')}`;
  return realDay(!m[3] && iso < today ? `${Number(today.slice(0, 4)) + 1}${iso.slice(4)}` : iso);
}

/** @param {string} text @param {{ project: string }[]} projects the known ones @param {string | null} here the project the page shows
 * @returns {{ text: string, project: string | null, priority: number | null, day: string | null, time: string | null }} */
export function parseCapture(text, projects = [], here = null) {
  const [first, ...rest] = text.split('\n');
  const out = { text: '', project: null, priority: null, day: null, time: null };
  let title = ' ' + first + ' ';
  // two-word day phrases first, then single tokens
  title = title.replace(/\s(next week|příští týden|pristi tyden|v neděli|v nedeli|v sobotu|ve středu|ve stredu)(?=\s)/i, (all, w) => { out.day = dayFor(w); return ' '; });
  title = title.replace(/\s(\S+)(?=\s)/g, (all, w) => {
    let m;
    if ((m = w.match(/^#([\w.-]+)$/u)) && !out.project) {
      const known = projects.find((p) => p.project.toLowerCase() === m[1].toLowerCase());
      out.project = known ? known.project : m[1];
      return ' ';
    }
    if ((m = w.match(/^!([1-4])$/)) && !out.priority) { out.priority = Number(m[1]); return ' '; }
    if (/^([01]?\d|2[0-3]):[0-5]\d$/.test(w) && !out.time) { out.time = w.padStart(5, '0'); return ' '; }
    const d = !out.day && dayFor(w);
    if (d) { out.day = d; return ' '; }
    return all;
  });
  if (out.time && !out.day) out.day = pragueToday();  // "call at 14:00" is today, not a time lost from the title
  out.text = [title.replace(/\s+/g, ' ').trim(), ...rest].join('\n').trim();
  out.project = out.project || here || null;
  return out;
}

/** What a parsed line is due: a day, or a day and a time. @param {{ day: string | null, time: string | null }} p */
export const dueOf = (p) => (p.day ? `${p.day}${p.time ? `T${p.time}` : ''}` : null);
