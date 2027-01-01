// Small flags of countries, drawn from a line each: Windows shows a flag emoji as two letters. Simplified to what reads
// at 30 px. Codes as Eurostat writes them (EL, UK). A country not listed here has no flag: flag() gives null.
import { s } from './shared.js';

const W = 30, H = 20;
const box = (x, y, w, h, fill) => s('rect', { x, y, width: w, height: h, fill: `#${fill}` });
const shape = (d, fill) => s('path', { d, fill: `#${fill}` });
const line = (d, color, width) => s('path', { d, stroke: `#${color}`, 'stroke-width': width, fill: 'none' });
const dot = (cx, cy, r, fill) => s('circle', { cx, cy, r, fill: `#${fill}` });

/** Bands side by side (`v`) or one under another (`h`), each "colour:its share". @param {'h' | 'v'} way @param {string} text */
function bands(way, text) {
  const all = text.split(' ').map((x) => x.split(':')), total = all.reduce((n, [, w]) => n + Number(w || 1), 0);
  let at = 0;
  return all.map(([color, w]) => {
    const part = Number(w || 1) / total, from = at;
    at += part;
    return way === 'v' ? box(from * W, 0, part * W + .1, H, color) : box(0, from * H, W, part * H + .1, color);
  });
}
/** A Nordic cross, with a second one inside it when there is a third colour. @param {string} ground @param {string} cross @param {string} [inner] */
const nordic = (ground, cross, inner) => [box(0, 0, W, H, ground), line('M11 0v20M0 10h30', cross, inner ? 5 : 4), ...(inner ? [line('M11 0v20M0 10h30', inner, 2.4)] : [])];
const star = (x, y, r, fill) => shape(Array.from({ length: 10 }, (_, i) => {
  const a = Math.PI * (i / 5 - .5), d = i % 2 ? r * .45 : r;
  return `${i ? 'L' : 'M'}${(x + d * Math.cos(a)).toFixed(2)} ${(y + d * Math.sin(a)).toFixed(2)}`;
}).join(''), fill);
/** The British flag: whole, or (`k` = .5) the quarter of another one. */
const union = (k) => s('g', { transform: `scale(${k})` }, box(0, 0, W, H, '012169'), line('M0 0l30 20M30 0L0 20', 'FFFFFF', 4), line('M0 0l30 20M30 0L0 20', 'C8102E', 1.6),
  line('M15 0v20M0 10h30', 'FFFFFF', 6.5), line('M15 0v20M0 10h30', 'C8102E', 4));
const shield = (x, fill) => [shape(`M${x - 3.6} 5h7.2v5.5c0 2.5-2 4-3.6 4.8-1.6-.8-3.6-2.3-3.6-4.8z`, 'FFFFFF'), shape(`M${x - 2.9} 5.7h5.8v4.8c0 2-1.6 3.2-2.9 3.9-1.3-.7-2.9-1.9-2.9-3.9z`, fill)];
const SOUTH = [[22, 4], [26, 8], [19, 9], [22.5, 15]];

/** @type {Record<string, () => any[]>} */
const FLAGS = {
  IE: () => bands('v', '169B62 FFFFFF FF883E'), FR: () => bands('v', '0055A4 FFFFFF EF4135'), BE: () => bands('v', '000000 FAE042 ED2939'),
  IT: () => bands('v', '009246 FFFFFF CE2B37'), RO: () => bands('v', '002B7F FCD116 CE1126'), MT: () => bands('v', 'FFFFFF CF142B'),
  DE: () => bands('h', '000000 DD0000 FFCE00'), HU: () => bands('h', 'CE2939 FFFFFF 477050'), BG: () => bands('h', 'FFFFFF 00966E D62612'),
  NL: () => bands('h', 'AE1C28 FFFFFF 21468B'), LU: () => bands('h', 'ED2939 FFFFFF 00A1DE'), AT: () => bands('h', 'ED2939 FFFFFF ED2939'),
  PL: () => bands('h', 'FFFFFF DC143C'), LT: () => bands('h', 'FDB913 006A44 C1272D'), EE: () => bands('h', '0072CE 000000 FFFFFF'),
  LV: () => bands('h', '9E3039:2 FFFFFF:1 9E3039:2'), ES: () => bands('h', 'AA151B:1 F1BF00:2 AA151B:1'),
  SE: () => nordic('006AA7', 'FECC00'), DK: () => nordic('C8102E', 'FFFFFF'), FI: () => nordic('FFFFFF', '002F6C'), NO: () => nordic('BA0C2F', 'FFFFFF', '00205B'),
  CZ: () => [...bands('h', 'FFFFFF D7141A'), shape('M0 0l15 10L0 20z', '11457E')],
  SK: () => [...bands('h', 'FFFFFF 0B4EA2 EE1C25'), ...shield(10, 'EE1C25'), line('M10 6.5v6M8.3 8.2h3.4M7.8 10h4.4', 'FFFFFF', .9)],
  SI: () => [...bands('h', 'FFFFFF 005DA4 ED1C24'), ...shield(8.5, '005DA4'), shape('M6 11.5l1.5-2 1 1.2 1-1.7 1.5 2.5c-.6 1.2-1.5 2-2.5 2.6-1-.6-1.9-1.4-2.5-2.6z', 'FFFFFF')],
  HR: () => [...bands('h', 'FF0000 FFFFFF 171796'), box(11, 5, 8, 9, 'FFFFFF'),
    ...[0, 1, 2, 3, 4].flatMap((y) => [0, 1, 2, 3].filter((x) => (x + y) % 2 === 0).map((x) => box(11 + x * 2, 5 + y * 1.8, 2, 1.8, 'FF0000')))],
  PT: () => [...bands('v', '006600:2 FF0000:3'), dot(12, 10, 4, 'FFE900'), box(10.4, 8, 3.2, 3.8, 'FF0000'), box(11.2, 8.8, 1.6, 2.2, 'FFFFFF')],
  GI: () => [...bands('h', 'FFFFFF:2 DA000C:1'), shape('M7 12V7h2v1.5h1.5V5h2v1.5H14V4h2v2.5h1.5V5h2v3.5H21V7h2v5z', 'DA000C'), line('M15 12v6', 'F8D80E', 1.4)],
  CY: () => [box(0, 0, W, H, 'FFFFFF'), shape('M8 10c2-2 5-1 7-2.5 2-1.3 4-2.5 7-3.5-2 2-3 3-3.5 5-1.5 1.5-4 3-6.5 3-2 0-3.5-.7-4-2z', 'D57800'), line('M11 14.5c2 1.5 6 1.5 8 0', '4E5B31', 1.3)],
  EL: () => [...bands('h', '0D5EAF FFFFFF 0D5EAF FFFFFF 0D5EAF FFFFFF 0D5EAF FFFFFF 0D5EAF'), box(0, 0, 11.1, 11.1, '0D5EAF'), line('M5.55 0v11.1M0 5.55h11.1', 'FFFFFF', 2.2)],
  CH: () => [box(0, 0, W, H, 'D52B1E'), line('M15 4v12M9 10h12', 'FFFFFF', 4)],
  UK: () => [union(1)],
  US: () => [...bands('h', 'B22234 FFFFFF B22234 FFFFFF B22234 FFFFFF B22234'), box(0, 0, 13, 11.4, '3C3B6E'), ...[2.2, 5.7, 9.2].flatMap((y) => [2.5, 6.5, 10.5].map((x) => dot(x, y, .8, 'FFFFFF')))],
  CA: () => [...bands('v', 'D80621:1 FFFFFF:2 D80621:1'), shape('M15 3.500l1.500 2.700 1.600-.8-.6 3.900 1.900-1.900.4 1.300 2.200-.3-1 2.200.9.700-3.700 2.700.3 1.300-3.100-.5v2.700h-.8v-2.700l-3.100.5.3-1.300-3.700-2.700.9-.7-1-2.200 2.200.3.4-1.300 1.900 1.900-.6-3.900 1.600.8z', 'D80621')],
  AU: () => [box(0, 0, W, H, '012169'), union(.5), star(7.5, 15, 2.6, 'FFFFFF'), ...SOUTH.map(([x, y]) => star(x, y, 1.9, 'FFFFFF'))],
  NZ: () => [box(0, 0, W, H, '012169'), union(.5), ...SOUTH.flatMap(([x, y]) => [star(x, y, 2.4, 'FFFFFF'), star(x, y, 1.5, 'C8102E')])],
};

/** @param {string} code @returns {any} */
export function flag(code) {
  const draw = FLAGS[code];
  return draw ? s('svg', { viewBox: `0 0 ${W} ${H}`, class: 'mk-flag', 'aria-hidden': 'true' }, draw()) : null;
}
