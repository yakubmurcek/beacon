// What Knowledge (knowledge.js) and its Share view (notes-only.js) draw: the lit search words, a note's markdown, icons,
// and Knowledge's five steps of a search. Nothing here fetches or remembers anything, so the Share view can use it.
import { ago, clock, dayMonth, esc, h, isoDay, pragueToday, s, styled } from './shared.js';

/** today 14:05 · yesterday 14:05 · 1 Dec(, 14:05) */
export function when(ts, withTime) {
  if (!ts) return 'no date';
  const k = isoDay(ts), time = clock(ts);
  if (k === pragueToday()) return `today ${time}`;
  if (k === pragueToday(-1)) return `yesterday ${time}`;
  return withTime ? `${dayMonth(ts)}, ${time}` : dayMonth(ts);
}

const ICONS = {
  notes: ['M7 3h8l4 4v14H7z', 'M15 3v4h4', 'M10 12h6', 'M10 16h6'],
  chat: ['M4 5h16v11H9l-5 4z', 'M8 9h8', 'M8 12h5'],
  message: ['M12 4c5 0 9 3.1 9 7s-4 7-9 7a11 11 0 0 1-3-.4L4 20l1.3-3.7C3.9 15 3 13.1 3 11c0-3.9 4-7 9-7z'],
  mail: ['M3 6h18v12H3z', 'm3 7 9 6 9-6'],
  call: ['M6 3h4l2 5-2.5 1.5a11 11 0 0 0 5 5L16 12l5 2v4a3 3 0 0 1-3 3A15 15 0 0 1 3 6a3 3 0 0 1 3-3z'],
  bot: ['M5 9h14v10H5z', 'M12 5v4', 'M9 13v2', 'M15 13v2'],
  book: ['M4 5a3 3 0 0 1 3-2h13v16H7a3 3 0 0 0-3 2z', 'M4 19V5'],
  collect: ['M12 3v11', 'm7 10 5 5 5-5', 'M4 20h16'],
  index: ['M4 6h16', 'M4 12h10', 'M4 18h7', 'm16 16 4 4', 'M19 14.5a2.5 2.5 0 1 1-5 0 2.5 2.5 0 0 1 5 0z'],
  meaning: ['M12 3v4', 'M12 17v4', 'M3 12h4', 'M17 12h4', 'm6 6 2.5 2.5', 'm15.5 15.5 2.5 2.5', 'm18 6-2.5 2.5', 'm8.5 15.5-2.5 2.5'],
  ask: ['M9 3v5', 'M15 3v5', 'M6 8h12v3a6 6 0 0 1-12 0z', 'M12 17v4'],
  answer: ['m5 12.5 4.5 4.5L19 7.5'],
  screen: ['M3 4h18v12H3z', 'M8 20h8', 'M12 16v4'],
  clock: ['M12 3a9 9 0 1 0 0 18 9 9 0 0 0 0-18z', 'M12 7v5l3 2'],
  warn: ['M12 4 2.5 20h19z', 'M12 10v4', 'M12 17v.01'],
};
/** A line icon in the current colour. @param {string} name */
export const icon = (name) => s('svg', { viewBox: '0 0 24 24', fill: 'none', stroke: 'currentColor', 'stroke-width': '1.8', 'stroke-linecap': 'round', 'stroke-linejoin': 'round', 'aria-hidden': 'true' },
  (ICONS[name] || ICONS.notes).map((d) => s('path', { d })));

const STEPS = [
  ['collect', 'Collect', 'new things, copied in'],
  ['index', 'Index', 'every word, ready to find'],
  ['meaning', 'Meaning', 'same idea, other words'],
  ['ask', 'MCP', 'for AI tools'],
  ['answer', 'Answer', 'with its source and date'],
];
/** How search works, as five stops on a line. With `live` (the overview's steps) each stop says how it is doing.
 * @param {{step: string, state: string, last: number | null}[]} [live] @param {Record<string, string>} [words] */
export function flow(live, words) {
  const by = new Map((live || []).map((x) => [x.step, x]));
  const status = (key) => {
    const x = by.get(key);
    if (!x) return null;
    if (x.state === 'failed') return h('span', { class: 'flow-live bad' }, 'needs a look');
    if (x.state !== 'ok') return h('span', { class: 'flow-live' }, 'not reported');
    return h('span', { class: 'flow-live ok' }, key === 'ask' ? 'on now' : x.last ? ago(x.last) : 'on');
  };
  return h('ol', { class: 'flow', 'aria-label': 'How search works' }, STEPS.map(([key, label, sub]) =>
    h('li', { class: `flow-step flow-${key}` }, h('span', { class: 'flow-ic' }, icon(key)), h('b', {}, label), h('span', { class: 'flow-sub' }, (words && words[key]) || sub), status(key))));
}

// ------------------------------------------------------------------ the search words, lit

/** Accents and case off, one character for one, so a match's place is the same in the original text. */
export const fold = (text) => Array.from(String(text || '')).map((c) => {
  const f = c.normalize('NFD').replace(/\p{M}/gu, '').toLowerCase();
  return f.length === c.length ? f : c;
}).join('');

/** Text with every word that starts like one of `ws` marked, as nodes (never HTML): router lights routers, novak Novák.
 * @param {string | null | undefined} text @param {string[]} ws folded word starts */
export function marked(text, ws) {
  const full = String(text || '');
  if (!ws || !ws.length) return [full];
  const low = fold(full), out = [];
  let at = 0;
  for (const m of low.matchAll(/[\p{L}\p{N}]+/gu)) {
    if (!ws.some((w) => w.length > 1 && m[0].startsWith(w))) continue;
    out.push(full.slice(at, m.index), h('mark', {}, full.slice(m.index, m.index + m[0].length)));
    at = m.index + m[0].length;
  }
  out.push(full.slice(at));
  return out;
}

/** Mark the search words inside a rendered note, text nodes only. @param {HTMLElement} body @param {string[]} ws */
export function markInside(body, ws) {
  if (!ws.length) return;
  const walk = document.createTreeWalker(body, NodeFilter.SHOW_TEXT);
  const nodes = [];
  while (walk.nextNode()) nodes.push(/** @type {Text} */ (walk.currentNode));
  for (const t of nodes) { const parts = marked(t.nodeValue, ws); if (parts.length > 1) t.replaceWith(...parts); }
}

// ------------------------------------------------------------------ markdown for notes

const RICH = /\[\[([^[\]|]+)(?:\|([^[\]]+))?\]\]|\[([^[\]\n]+)\]\(([^)\s]+)\)|(https?:\/\/[.,;:!?]*[^\s<>"'().,;:!?]+(?:[.,;:!?]+[^\s<>"'().,;:!?]+)*)|`([^`]+)`|\*\*([^*]+)\*\*/g;

function richInline(raw, link) {
  let out = '', last = 0, m;
  const re = new RegExp(RICH.source, 'g');  // its own cursor: bold text recurses into this function
  while ((m = re.exec(raw))) {
    out += styled(esc(raw.slice(last, m.index)));
    last = re.lastIndex;
    if (m[1]) {
      const href = link(m[1]), label = esc(m[2] || m[1].split('/').pop().replace(/-/g, ' '));
      out += href ? `<a class="wl" href="${esc(href)}">${label}</a>` : `<span class="wl dead">${label}</span>`;
    } else if (m[3]) {
      const url = m[4];
      if (/^https?:\/\//.test(url)) out += `<a href="${esc(url)}" target="_blank" rel="noopener">${styled(esc(m[3]))}</a>`;
      else { const href = link(url); out += href ? `<a class="wl" href="${esc(href)}">${styled(esc(m[3]))}</a>` : styled(esc(m[3])); }
    } else if (m[5]) out += `<a href="${esc(m[5])}" target="_blank" rel="noopener">${esc(m[5])}</a>`;
    else if (m[6]) out += `<code>${esc(m[6])}</code>`;
    else if (m[7]) out += `<strong>${richInline(m[7], link)}</strong>`;
  }
  return out + styled(esc(raw.slice(last)));
}

/** A note's markdown as HTML (every piece escaped first). `link` turns a note's own link into an address here, or null.
 * @param {string} src @param {(target: string) => string | null} link */
export function noteHtml(src, link) {
  const lines = String(src || '').split('\n');
  const out = [];
  let para = [], list = null, code = false, table = null, quote = [];
  const flushPara = () => { if (para.length) { out.push(`<p>${richInline(para.join(' '), link)}</p>`); para = []; } };
  const flushList = () => { if (list) { out.push(`</${list}>`); list = null; } };
  const flushQuote = () => { if (quote.length) { out.push(`<blockquote>${richInline(quote.join(' '), link)}</blockquote>`); quote = []; } };
  // a | inside `code` is a character, not the edge of a cell
  const cells = (l) => l.trim().replace(/^\||\|$/g, '').replace(/`[^`]*`/g, (c) => c.replaceAll('|', '\u0001')).split('|').map((c) => c.trim().replaceAll('\u0001', '|'));
  const flushTable = () => {
    if (!table) return;
    const [head, ...rows] = table.filter((r) => !r.every((c) => /^:?-{2,}:?$/.test(c)));
    out.push('<div class="tbl"><table><thead><tr>' + head.map((c) => `<th>${richInline(c, link)}</th>`).join('') + '</tr></thead><tbody>' +
      rows.map((r) => `<tr>${r.map((c) => `<td>${richInline(c, link)}</td>`).join('')}</tr>`).join('') + '</tbody></table></div>');
    table = null;
  };
  const flush = () => { flushPara(); flushList(); flushQuote(); flushTable(); };
  for (const line of lines) {
    if (line.trim().startsWith('```')) { flush(); out.push(code ? '</code></pre>' : '<pre><code>'); code = !code; continue; }
    if (code) { out.push(`${esc(line)}\n`); continue; }
    let m;
    if (/^\s*\|.*\|\s*$/.test(line)) { flushPara(); flushList(); flushQuote(); (table = table || []).push(cells(line)); continue; }
    if (table) flushTable();
    if ((m = line.match(/^(#{1,6})\s+(.*)/))) { flush(); const lv = Math.min(4, m[1].length + 1); out.push(`<h${lv}>${richInline(m[2], link)}</h${lv}>`); continue; }
    if (/^\s*(---|\*\*\*)\s*$/.test(line)) { flush(); out.push('<hr>'); continue; }
    if ((m = line.match(/^\s*>\s?(.*)/))) { flushPara(); flushList(); quote.push(m[1]); continue; }
    if ((m = line.match(/^(\s*)[-*+]\s+(.*)/)) || (m = line.match(/^(\s*)\d+[.)]\s+(.*)/))) {
      flushPara(); flushQuote();
      const kind = /^\s*\d/.test(line) ? 'ol' : 'ul';
      if (list !== kind) { flushList(); out.push(`<${kind}>`); list = kind; }
      const box = m[2].match(/^\[( |x)\]\s+(.*)/i);
      out.push(`<li${m[1].length >= 2 ? ' class="sub"' : ''}>${box ? (box[1].trim() ? '☑ ' : '☐ ') + richInline(box[2], link) : richInline(m[2], link)}</li>`);
      continue;
    }
    if (!line.trim()) { flush(); continue; }
    if (list && /^\s{2,}\S/.test(line)) {  // a list item's next line; sliced, never .replace(): $` in a note would expand
      const last = out[out.length - 1];
      out[out.length - 1] = `${last.slice(0, -5)} ${richInline(line.trim(), link)}</li>`;
      continue;
    }
    flushList(); flushQuote();
    para.push(line.trim());
  }
  flush();
  if (code) out.push('</code></pre>');
  return out.join('');
}
