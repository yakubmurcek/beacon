// Demos: every website demo in one place, to pull up on the phone when he walks into a firm. A tap on a picture opens
// the site. Reads GET /api/demos (hub/demos.py), which reads each demo's own repo; nothing is kept or changed here.
import { $, ago, api, dayMonth, emptyState, h, keepFresh, num, picture, showError, snap } from './shared.js';

/** @typedef {{id: string, repo: string, name: string, trade: string, town: string, sample: boolean, opens: boolean | null,
 *   url: string, preview: string, offer: string, shown: boolean, shown_on: string, shot: string}} Demo */

/** @type {{demos: Demo[], problems: string[], at: number | null, failed: boolean} | null} */
let data = snap.get('demos');
let painted = '';
const find = h('input', { id: 'dm-q', type: 'search', placeholder: 'Firm, trade or town', 'aria-label': 'Find a demo', oninput: () => results() });
const out = h('div', { class: 'dm-results' });

/** @param {string} t */
const plain = (t) => t.normalize('NFD').replace(/\p{M}/gu, '').toLowerCase();

/** Whether the owner has seen it; a sample was made for nobody. @param {Demo} d */
function seen(d) {
  if (d.sample) return null;
  const words = d.shown ? `Shown${d.shown_on ? ` ${dayMonth(d.shown_on)}` : ''}` : 'Not shown yet';
  return h('span', { class: `dm-seen${d.shown ? ' yes' : ''}` }, words);
}

/** What he must know before he holds the phone out. @param {Demo} d */
function warning(d) {
  if (!d.url) return d.preview ? 'Not public: opens only on your network' : 'No public link yet';
  return d.opens === false ? 'The public link did not open' : '';
}

/** @param {Demo} d */
function card(d) {
  const to = d.url || d.preview, bad = warning(d);
  const face = d.shot ? picture({ src: d.shot, alt: '', loading: 'lazy' }) : null;
  const shot = h(to ? 'a' : 'div', { class: 'dm-shot', ...(to ? { href: to, target: '_blank', rel: 'noopener', 'aria-label': `Open ${d.name}` } : {}) },
    h('span', { class: 'dm-none', 'aria-hidden': 'true' }, d.name), face);
  return h('article', { class: 'dm-card' }, shot,
    h('h3', { translate: 'no' }, d.name),
    h('p', { class: 'dm-what' }, [d.trade, d.town].filter(Boolean).join(' · ')),
    seen(d), bad ? h('p', { class: 'dm-bad' }, bad) : null,
    d.offer ? h('a', { class: 'dm-offer', href: d.offer, target: '_blank', rel: 'noopener' }, 'Offer page') : null);
}

/** @param {string} title @param {Demo[]} rows */
const group = (title, rows) => (rows.length ? h('section', {}, h('h2', {}, title, h('small', {}, num(rows.length))),
  h('div', { class: 'dm-grid' }, rows.map(card))) : null);

function results() {
  const words = plain(find.value).split(/\s+/).filter(Boolean);
  const rows = (data?.demos || []).filter((d) => words.every((w) => plain(`${d.name} ${d.trade} ${d.town}`).includes(w)));
  out.replaceChildren(...[group('Made for a firm', rows.filter((d) => !d.sample)), group('Samples by trade', rows.filter((d) => d.sample)),
    rows.length ? null : emptyState('🔎', 'No demo matches that.')].filter((x) => x !== null));
}

function render() {
  if (!data) return;
  const notes = [data.failed ? `GitHub did not answer. ${data.at ? `This list is from ${ago(data.at)}.` : 'The demos show once it does.'}` : '', ...data.problems];
  const warn = notes.filter(Boolean).map((t) => h('p', { class: 'dm-warn' }, t));
  if (!data.demos.length) {
    $('view').replaceChildren(h('h1', {}, 'Demos'), ...warn,
      ...(data.failed ? [] : [emptyState('🖼️', 'No demos yet.', 'A repo with a demos.json shows its demos here.')]));
    return;
  }
  const typing = document.activeElement === find;
  $('view').replaceChildren(h('header', { class: 'dm-head' }, h('h1', {}, 'Demos'), find), ...warn, out);
  results();
  if (typing) find.focus({ preventScroll: true });
}

async function load() {
  try {
    const x = await api('/api/demos');
    showError(null);
    snap.set('demos', x);
    const sig = JSON.stringify(x);
    if (sig === painted) return;
    painted = sig;
    data = x;
    render();
  } catch (e) {
    showError(e);
  }
}

render();
keepFresh(load, 120000);
void load();
