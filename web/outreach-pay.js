// What the work pays (/outreach#pay, a tab of the job search): one role in one region, as surveyed pay (what people
// really earn) and advertised pay (what the labour office's vacancies offer). The two are different kinds of pay, so
// they never share a chart, and each has its own colour: surveyed = the accent, advertised = violet. Only the scout's
// picks carry a line in the survey's colour: the middle pay of the job their title names.
// Data: GET /api/outreach?part=pay (jobsearch/pay.py).
import { against, ALL, earnLess, linePath, steps } from './pay-math.js';
import { api, dayMonth, h, num, s, showError } from './shared.js';

/** @typedef {import('./pay-math.js').Row} Row */
/** @typedef {{ company: string, title: string, url: string, date: string, from: number, to: number, state: string, role: string, region: string }} Find */
/** @typedef {{ made: string, roles: [string, string][], regions: Record<string, [string, string]>,
 *   survey: { year: string, rows: Record<string, Record<string, Record<string, Row>>> },
 *   ads: { day: string, total: number, rows: Record<string, [string, number, number, number][]> },
 *   filed: { months: string[], last: string, kept: number, days: number, rows: Record<string, Record<string, number[]>> } }} Summary */
/** @typedef {{ summary: Summary | null, home: string, ask: Record<string, number>, finds: { rows: Find[], of: number, last: string } }} Pay */
/** @typedef {(name: string, cls?: string) => HTMLElement} Icon */

const FEW = 500;         // a survey figure that stands for fewer people than this jumps from year to year: marked
const FEW_ADS = 10;      // fewer ads than this: a count, no middle pay and no trend
const ROLE_IC = { 2512: 'laptop', 2514: 'layers', 2513: 'globe', 2511: 'shapes', 2522: 'gear', 3512: 'phone', 2413: 'chart', 2411: 'bars', 3343: 'file' };
const SURVEY_URL = 'https://www.ispv.cz', ADS_URL = 'https://data.mpsv.cz/web/data/volna-mista';
const MONTHS = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];

/** @type {Pay | null} */
let pay = null;
const SHOWN = 8;         // openings drawn before "Show more"
const st = { role: '', region: '', ask: 0, finds: SHOWN };  // ask 0 = his own ask for the role, else the middle of the scale

// ------------------------------------------------------------ numbers and words

const kc = (n) => `${num(Math.round(n / 100) * 100)} Kč`;
const short = (n) => `${Math.round(n / 1000)}k`;
const nameOf = (d, role) => (d.roles.find(([k]) => k === role) || ['', ''])[1];
const ads = (n) => (n === 1 ? '1 ad' : `${num(n)} ads`);
const middle = (list) => { const x = [...list].sort((a, b) => a - b), m = x.length >> 1; return x.length % 2 ? x[m] : (x[m - 1] + x[m]) / 2; };
const inPlace = (d, region) => (region === ALL ? 'in the whole country' : `in ${d.regions[region][0]}`);

// ------------------------------------------------------------ shared parts

/** @param {Icon} ic */
function card(ic, { kind, title, kids }) {
  const [icon, word] = kind === 'ads' ? ['megaphone', 'Advertised'] : kind === 'finds' ? ['radar', 'Your scout'] : ['user', 'Surveyed'];
  return h('section', { class: `pay-card ${kind}` },
    h('header', null, h('h2', null, title), h('span', { class: 'pay-kind' }, ic(icon), word)), kids);
}
const source = (...words) => h('p', { class: 'pay-src' }, words.flat());
const link = (url, text) => h('a', { href: url, target: '_blank', rel: 'noopener' }, text);
/** @param {Row} row */
const heads = (row) => `${num(row[0] < 100 ? row[0] : Math.round(row[0] / 10) * 10)} people`;
/** Which survey a figure is from and how many people it stands for. @param {string} years  @param {Row} row */
const survey = (years, row, where = '') => [link(SURVEY_URL, `State pay survey ${years}`), `, about ${heads(row)}${where}.`];
/** The same for one mark, on hover. @param {string} year  @param {Row} row  @param {string} where */
const cite = (year, row, where) => `State pay survey ${year}, ${where}: about ${heads(row)}, half earn over ${kc(row[3])}`;

/** Bars that stand side by side: the country's faint, this region's part solid; the one under the pointer says its words. */
function bars(list, { label, tell, first }) {
  const most = Math.max(1, ...list.map((x) => x.all)), say = h('p', { class: 'pay-say', 'aria-live': 'polite' });
  const all = list.map((x, i) => h('button', { type: 'button', class: `pay-bar${x.part ? ' part' : ''}`, 'aria-label': tell(x), onpointerenter: () => pick(i), onfocus: () => pick(i), onclick: () => pick(i) },
    h('b', null, x.all ? num(x.all) : ''),
    h('i', { style: `--h:${x.all / most}` }, h('u', { style: `height:${x.all ? 100 * x.here / x.all : 0}%` })),
    h('small', null, label(x, i))));
  function pick(at) {
    all.forEach((b, i) => { b.classList.toggle('on', i === at); });
    say.textContent = tell(list[at]);
  }
  pick(first);
  return [say, h('div', { class: 'pay-bars', style: `--n:${list.length}` }, all)];
}

// ------------------------------------------------------------ surveyed pay

/** The one role in the one region: where a pay sits among the people who do the job. A slider moves it. */
function scaleCard(ic, d, p, redraw) {
  const rows = d.survey.rows[st.role], year = d.survey.year;
  const own = rows[st.region]?.[year], region = own ? st.region : ALL, row = own || rows[ALL]?.[year];
  const role = nameOf(d, st.role);
  if (!row) return card(ic, { kind: 'survey', title: role, kids: h('p', { class: 'pay-note' }, `The ${year} survey has no figure for this job.`) });
  const mine = p.ask[st.role], at = st.ask || mine || row[3];
  const lo = Math.min(20000, row[1] * 0.8), hi = Math.max(row[5] * 1.12, (mine || 0) * 1.1);
  const x = (v) => `${Math.max(0, Math.min(100, 100 * (v - lo) / (hi - lo)))}%`;
  const word = h('p', { class: 'pay-less' }), crowd = h('div', { class: 'pay-crowd', 'aria-hidden': 'true' }), amount = h('b', null), name = h('span', null);
  const input = h('input', { type: 'range', min: Math.round(lo), max: Math.round(hi), step: 500, value: at, 'aria-label': 'Pay to compare, gross a month', 'data-k': 'pay:ask' });
  const show = () => {
    const v = Number(input.value), less = earnLess(row, v);
    amount.textContent = kc(v);
    name.textContent = mine && Math.abs(v - mine) < 500 ? 'you ask' : Math.abs(v - row[3]) < 500 ? 'the middle' : 'a month';
    word.replaceChildren(h('b', null, less.words), ' earn less');
    crowd.replaceChildren(...Array.from({ length: 10 }, (_, i) => h('span', { style: `--in:${Math.max(0, Math.min(100, less.n * 10 - i * 100))}%` }, ic('user'), ic('user', 'in'))));
    input.setAttribute('aria-valuetext', `${kc(v)}: ${less.words} earn less`);
  };
  input.addEventListener('input', () => { st.ask = Number(input.value); show(); });
  input.addEventListener('change', redraw);  // let go: the other pictures take the new line
  show();
  const marks = [[row[1], '1 in 10 below'], [row[3], 'half below'], [row[5], '9 in 10 below']];
  return card(ic, { kind: 'survey', title: `${role} ${inPlace(d, region)}`, kids: [
    own ? null : h('p', { class: 'pay-note' }, `The survey has too few people in this job ${inPlace(d, st.region)}, so this is the whole country.`),
    h('div', { class: 'pay-top' }, h('p', { class: 'pay-at' }, amount, name), crowd, word),
    h('div', { class: 'pay-scale' },
      h('div', { class: 'pay-track' }, h('i', { class: 'most', style: `left:${x(row[1])};right:calc(100% - ${x(row[5])})` }), h('i', { class: 'mid', style: `left:${x(row[2])};right:calc(100% - ${x(row[4])})` }),
        h('i', { class: 'half', style: `left:${x(row[3])}` })), input,
      h('div', { class: 'pay-marks' }, marks.map(([v, text]) => h('span', { style: `left:${x(v)}` }, h('b', null, kc(v)), h('small', null, text))))),
    source('What people in the job really earn, gross with bonuses, private sector. ', link(SURVEY_URL, `State pay survey ${year}`),
      `, stands for about ${num(Math.round(row[0] / 10) * 10)} people${row[0] < FEW ? ': few, so it jumps from year to year' : ''}. Between the marks the share is an estimate.`)] });
}

/** Every region on one scale; a tap moves the page to it. */
function regionsCard(ic, d, p, pick) {
  const year = d.survey.year, rows = d.survey.rows[st.role];
  const list = Object.keys(d.regions).filter((k) => rows[k]?.[year]).map((k) => ({ k, row: rows[k][year] }))
    .sort((a, b) => Number(b.k === ALL) - Number(a.k === ALL) || b.row[3] - a.row[3]);
  if (!list.length) return null;
  const none = Object.keys(d.regions).filter((k) => k !== ALL && !rows[k]?.[year]).map((k) => d.regions[k][0]);
  const hi = Math.max(...list.map((x) => x.row[5])), x = (v) => `${100 * v / hi}%`, line = st.ask || p.ask[st.role];
  return card(ic, { kind: 'survey', title: 'By region', kids: [
    h('p', { class: 'pay-note' }, 'The dot is the middle pay, the bar holds 8 of 10 people.', line ? [' The line is ', h('b', null, kc(line)), '.'] : null),
    h('div', { class: 'pay-rows', role: 'group', 'aria-label': 'Pick a region' }, list.map(({ k, row }) => h('button', { type: 'button', class: `pay-row${k === st.region ? ' on' : ''}`, 'aria-pressed': String(k === st.region), title: cite(year, row, d.regions[k][0]), 'data-k': `pay:region:${k}`, onclick: () => pick(k) },
      h('span', { class: 'pay-name' }, h('b', null, d.regions[k][0]), h('small', null, `${row[0] < FEW ? 'only ' : k === ALL || d.regions[k][0] === d.regions[k][1] ? '' : `${d.regions[k][1]}, `}${heads(row)}`)),
      h('span', { class: 'pay-range' }, h('i', { style: `left:${x(row[1])};right:calc(100% - ${x(row[5])})` }), line && line <= hi ? h('em', { style: `left:${x(line)}` }) : null,
        h('u', { class: row[0] < FEW ? 'few' : '', style: `left:${x(row[3])}` })),
      h('strong', null, kc(row[3]))))),
    source(survey(year, list[0].row, ` ${inPlace(d, list[0].k)}`), none.length ? ` Too few people surveyed: ${none.join(', ')}.` : '')] });
}

/** The middle pay year by year, this region against the whole country. */
function yearsCard(ic, d) {
  const rows = d.survey.rows[st.role], here = st.region !== ALL && rows[st.region] ? rows[st.region] : null, all = rows[ALL] || {};
  const known = [...Object.keys(all), ...Object.keys(here || {})].map(Number), main = here || all;
  const years = known.length ? Array.from({ length: Math.max(...known) - Math.min(...known) + 1 }, (_, i) => String(Math.min(...known) + i)) : [];
  const got = years.filter((y) => main[y]);
  if (got.length < 2) return null;
  const hi = Math.max(...years.flatMap((y) => [all[y]?.[3] || 0, here?.[y]?.[3] || 0])) * 1.12;
  const x = (i) => 100 * (i + 0.5) / years.length, y = (v) => 100 - 100 * v / hi;
  const path = (from) => linePath(years.map((k, i) => (from[k] ? [x(i), y(from[k][3])] : null)));
  const say = h('p', { class: 'pay-say', 'aria-live': 'polite' });
  const cols = years.map((k, i) => h('button', { type: 'button', 'aria-label': tell(k), title: main[k] ? cite(k, main[k], here ? d.regions[st.region][0] : 'whole country') : null, onpointerenter: () => pick(i), onfocus: () => pick(i), onclick: () => pick(i) }, h('small', null, `’${k.slice(2)}`),
    h('span', null, all[k] && here ? h('u', { class: 'all', style: `top:${y(all[k][3])}%` }) : null, main[k] ? h('u', { style: `top:${y(main[k][3])}%` }) : null)));
  function tell(k) {
    const said = (row, where) => (row ? `${kc(row[3])}${where} (${heads(row)})` : `no figure${where}`);
    return `${k}: ${here ? `${said(here[k], ' here')}, ${said(all[k], ' in the whole country')}` : said(all[k], '')}`;
  }
  function pick(at) { cols.forEach((c, i) => { c.classList.toggle('on', i === at); }); say.textContent = tell(years[at]); }
  pick(years.length - 1);
  const first = main[got[0]][3], last = main[got[got.length - 1]][3];
  return card(ic, { kind: 'survey', title: 'Over the years', kids: [
    h('p', { class: 'pay-big' }, h('b', null, `${short(first)} → ${short(last)}`), ` middle pay, ${got[0]} to ${got[got.length - 1]}`), say,
    h('div', { class: 'pay-line' }, s('svg', { viewBox: '0 0 100 100', preserveAspectRatio: 'none', 'aria-hidden': 'true' },
      here ? s('path', { class: 'all', d: path(all) }) : null, s('path', { d: path(main) })), cols),
    h('p', { class: 'pay-key' }, h('span', null, h('i'), here ? d.regions[st.region][0] : 'Whole country'), here ? h('span', { class: 'all' }, h('i'), 'Whole country') : null),
    source(survey(`${got[0]} to ${got[got.length - 1]}`, main[got[got.length - 1]], ` in ${got[got.length - 1]}`), ' Not adjusted for inflation. A missing year means too few people were surveyed.')] });
}

// ------------------------------------------------------------ advertised pay

/** The vacancies open at the labour office: what they offer at least. */
function adsCard(ic, d) {
  const rows = d.ads.rows[st.role], mine = st.region === ALL ? rows : rows.filter((x) => x[0] === st.region);
  const paid = rows.filter((x) => x[2]), permit = rows.filter((x) => x[3]).length;
  const people = rows.reduce((n, x) => n + x[1], 0), local = mine.filter((x) => x[2]).map((x) => x[2]);
  const where = st.region === ALL ? '' : ` ${!mine.length ? 'None' : num(mine.length)} ${inPlace(d, st.region)}${local.length >= FEW_ADS ? `, half from ${kc(middle(local))} up` : mine.length ? ', too few to compare' : ''}.`;
  const list = steps(rows, st.region), most = Math.max(...list.map((x) => x.all)), top = list.findIndex((x) => x.all === most);
  const tell = (x) => `${x.words}: ${ads(x.all)}${st.region === ALL ? '' : `, ${num(x.here)} here`}`;
  return card(ic, { kind: 'ads', title: 'Open now', kids: [
    h('p', { class: 'pay-big' }, h('b', null, ads(rows.length)), ` for ${num(people)} people.${where}${paid.length >= FEW_ADS ? ` Of the ${num(paid.length)} that state a full-time monthly pay, half offer ${kc(middle(paid.map((x) => x[2])))} or more.` : ''}`),
    ...(paid.length ? bars(list, { label: (x, i) => (i % 2 ? '' : x.tick), tell, first: top }) : [h('p', { class: 'pay-note' }, 'No ad states a monthly pay.')]),
    source('The lowest pay each ad offers. ', permit ? `${num(permit)} of ${num(rows.length)} also take workers from outside the EU, often filed for a work permit: read the pay as a floor, not as an offer. ` : '',
      link(ADS_URL, 'Labour office'), `, ${dayMonth(d.ads.day)}. Most firms advertise elsewhere.`)] });
}

/** How many vacancies were filed each month. */
function filedCard(ic, d) {
  const f = d.filed, all = f.rows[st.role]?.[ALL];
  if (!all || f.months.length < 2) return null;
  const here = st.region === ALL ? all : f.rows[st.role][st.region] || all.map(() => 0);
  const last = f.months.length - 1, whole = new Date(Date.UTC(Number(f.last.slice(0, 4)), Number(f.last.slice(5, 7)), 0)).getUTCDate() === Number(f.last.slice(8));
  const list = f.months.map((m, i) => ({ month: MONTHS[Number(m.slice(5)) - 1], year: m.slice(0, 4), all: all[i], here: here[i], part: i === last && !whole }));
  const full = list.filter((x) => !x.part), total = all.reduce((n, x) => n + x, 0), mean = (xs) => Math.round(xs.reduce((n, x) => n + x.all, 0) / xs.length);
  const span = (xs) => { const a = xs[0], b = xs[xs.length - 1]; return `${a.month}${a.year === b.year ? '' : ` ${a.year}`} to ${b.month} ${b.year}`; };
  const tell = (x) => `${x.month} ${x.year}${x.part ? `, to ${dayMonth(f.last)}` : ''}: ${ads(x.all)}${st.region === ALL ? '' : `, ${num(x.here)} here`}`;
  return card(ic, { kind: 'ads', title: 'New ads a month', kids: [
    full.length >= 6 && mean(full.slice(0, 3)) >= FEW_ADS ? h('p', { class: 'pay-big' }, h('b', null, `${mean(full.slice(0, 3))} → ${mean(full.slice(-3))}`), ` a month, ${span(full.slice(0, 3))} against ${span(full.slice(-3))}`)
      : h('p', { class: 'pay-big' }, h('b', null, ads(total)), ` since ${list[0].month} ${list[0].year}${total < FEW_ADS * list.length ? ', too few for a trend' : ''}`),
    ...bars(list, { label: (x) => x.month, tell, first: last }),
    source('Ads filed at the ', link(ADS_URL, 'Labour office'), `, to ${dayMonth(f.last)}. ${num(f.kept)} of ${num(f.days)} daily files were published, so a few ads are missing.`)] });
}

// ------------------------------------------------------------ the scout's own picks

/** The surveyed middle pay to hold an opening against: its job in its region, else in the whole country; null when its
 * title names no one job. @param {Summary} d  @param {Find} r */
function market(d, r) {
  const rows = d.survey.rows[r.role], own = rows?.[r.region]?.[d.survey.year], far = own && own[0] >= FEW ? r.region : ALL;
  const row = rows?.[far]?.[d.survey.year];
  return row ? { half: row[3], words: `${against(r.from, r.to, row[3])} of ${kc(row[3])}`, job: `${nameOf(d, r.role)}, ${d.regions[far][0]}, ${heads(row)}`, cite: `${nameOf(d, r.role)}: ${cite(d.survey.year, row, d.regions[far][0])}` } : null;
}

/** The openings the nightly scout picked that say what they pay, each against the surveyed middle of its job. */
function findsCard(ic, d, p, redraw) {
  const { rows, of, last } = p.finds;
  if (!of) return null;
  const list = rows.map((r) => ({ ...r, mid: market(d, r) })), any = list.some((r) => r.mid);
  const hi = Math.max(1, ...list.flatMap((r) => [r.to, r.mid?.half || 0])) * 1.1, x = (v) => `${100 * v / hi}%`;
  return card(ic, { kind: 'finds', title: 'Picks that say their pay', kids: [
    h('p', { class: 'pay-big' }, h('b', null, `${num(rows.length)} of ${num(of)}`), ' openings picked for you state a monthly pay'),
    h('div', { class: 'pay-rows' }, list.slice(0, st.finds).map((r) => h(r.url ? 'a' : 'div', { class: `pay-row${r.state === 'closed' ? ' gone' : ''}`, title: r.mid?.cite, ...(r.url ? { href: r.url, target: '_blank', rel: 'noopener' } : {}) },
      h('span', { class: 'pay-name' }, h('b', null, r.title), h('small', null, [r.company, r.state === 'closed' ? 'ad closed' : `found ${dayMonth(r.date)}`].join(' · ')),
        ...(r.mid ? [h('small', { class: 'pay-vs' }, r.mid.words), h('small', null, r.mid.job)] : [])),
      h('span', { class: 'pay-range' }, r.mid ? h('em', { class: 'half', style: `left:${x(r.mid.half)}` }) : null, h('i', { style: `left:${x(r.from)};right:calc(100% - ${x(r.to)})` }), h('u', { style: `left:${x(r.from)}` }), r.to > r.from ? h('u', { style: `left:${x(r.to)}` }) : null),
      h('strong', null, r.to > r.from ? `${short(r.from)} to ${short(r.to)}` : kc(r.from))))),
    list.length > st.finds ? h('button', { type: 'button', class: 'lmore', 'data-k': 'pay:more', onclick: () => { st.finds += SHOWN * 2; redraw(); } }, `Show more (${list.length - st.finds} left)`) : null,
    source(`Your scout's list, newest pick ${dayMonth(last)}.`, any ? [' The line is the middle of what people in that job earn, ', link(SURVEY_URL, `State pay survey ${d.survey.year}`), ', bonuses included; an opening without it names no single job.'] : '')] });
}

// ------------------------------------------------------------ the way in, a tile on the leads' overview

/** The middle pay of the first role at home, year by year; a tap opens the tab. It fills itself once the numbers are in.
 * @param {{ ic: Icon, go: () => void }} o */
export function payTile({ ic, go }) {
  const tile = h('section', { class: 'tile pay-tile', hidden: true });
  const fill = () => {
    const d = pay?.summary;
    if (!pay || !d) return;
    const [role, name] = d.roles[0], rows = d.survey.rows[role], home = rows[pay.home] ? pay.home : ALL;
    const years = Object.entries(rows[home] || {}).sort(([a], [b]) => a.localeCompare(b));
    if (years.length < 2) return;
    const last = years[years.length - 1], most = Math.max(...years.map(([, x]) => x[3])), from = Number(years[0][0]), span = Number(last[0]) - from;
    const row = (i) => rows[home][String(from + i)];
    const path = linePath(Array.from({ length: span + 1 }, (_, i) => (row(i) ? [100 * i / span, 96 - 90 * row(i)[3] / most] : null)));
    tile.hidden = false;
    const line = survey(`${years[0][0]} to ${last[0]}`, last[1], ` in ${last[0]}`);
    tile.replaceChildren(h('div', { class: 'thead' }, h('span', { class: 'lab' }, ic('chart'), 'What the work pays'), h('button', { type: 'button', class: 'btn sm', 'data-k': 'pay:open', onclick: go }, 'Open', ic('arrow'))),
      h('p', { class: 'pay-big' }, h('b', null, kc(last[1][3])), ` middle pay, ${name.toLowerCase()} ${inPlace(d, home)}, ${last[0]}`),
      h('div', { class: 'pay-line', 'aria-hidden': 'true' }, s('svg', { viewBox: '0 0 100 100', preserveAspectRatio: 'none' }, s('path', { d: path }))), source(line));
  };
  fill();
  if (!pay) loadPay().then(fill, () => null);  // a tile: the list stands without it
  return tile;
}

// ------------------------------------------------------------ the page

/** What the address says: #pay?r=<role>&k=<region>. @param {URLSearchParams} q */
export function readPay(q) { st.role = q.get('r') || ''; st.region = q.get('k') || ''; }
/** @param {URLSearchParams} q */
export function writePay(q) {
  if (st.role) q.set('r', st.role);
  if (st.region) q.set('k', st.region);
}

/** Loads the numbers once; `again` asks anew. @returns {Promise<Pay | null>} */
export async function loadPay(again = false) {
  if (!pay || again) pay = await api('/api/outreach?part=pay');
  return pay;
}

/** Draws the tab. `changed`: a role or region was picked (the address follows).
 * @param {HTMLElement} v  @param {{ ic: Icon, tabs: HTMLElement, changed: () => void }} o */
export function renderPay(v, { ic, tabs, changed }) {
  const box = h('div', { class: 'pay-page' });
  const head = (...kids) => h('div', { class: 'pay-head' }, h('h1', null, 'What the work pays'), tabs, kids);
  const redraw = () => {
    const k = document.activeElement?.closest('[data-k]')?.getAttribute('data-k');
    draw();
    if (k) /** @type {HTMLElement | null} */ (box.querySelector(`[data-k="${CSS.escape(k)}"]`))?.focus({ preventScroll: true });
  };
  const pick = (patch) => { Object.assign(st, patch); changed(); redraw(); };
  function draw() {
    const d = pay?.summary;
    if (!pay || !d) {
      box.replaceChildren(head(), h('p', { class: 'none' }, pay ? 'No pay data yet. The nightly market job writes it.' : 'Loading…'));
      return;
    }
    if (!nameOf(d, st.role)) st.role = d.roles[0][0];
    if (!d.regions[st.region]) st.region = d.regions[pay.home] ? pay.home : ALL;
    box.replaceChildren(head(),
      h('div', { class: 'pay-roles', role: 'group', 'aria-label': 'Pick a job' }, d.roles.map(([k, name]) => h('button', { type: 'button', class: k === st.role ? 'on' : '', 'aria-pressed': String(k === st.role), 'data-k': `pay:role:${k}`,
        onclick: () => pick({ role: k, ask: 0 }) }, ic(ROLE_IC[k] || 'briefcase'), name))),
      scaleCard(ic, d, pay, redraw),
      h('div', { class: 'pay-grid' }, h('div', null, regionsCard(ic, d, pay, (k) => pick({ region: k })), filedCard(ic, d)), h('div', null, yearsCard(ic, d), adsCard(ic, d))),
      findsCard(ic, d, pay, redraw) || '');
  }
  draw();
  v.append(box);
  loadPay(true).then(redraw, showError);
}
