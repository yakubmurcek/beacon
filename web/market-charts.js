// The pictures of /market: the funnel, and what the
// sites are built with. Each mark carries its own words; a tap filters the page (market.js).
import { h, num } from './shared.js';
import { AI, cap, compact, ic, madeWith, outLink, STATES } from './market-parts.js';

// ------------------------------------------------------------------ the funnel

const CALM = matchMedia('(prefers-reduced-motion: reduce)');
const THIN = 3;                                     // the thinnest a step gets, % of the widest

/** How many of the step before made it to this one, in words. @returns {[string, string]} */
export function shareOf(x, before) {
  if (!before) return ['Everybody', 'the whole city'];
  const each = x.n ? before.n / x.n : 0;
  return [each ? `1 in ${num(each, each < 10 ? 1 : 0, 0)}` : 'None', `of “${before.label}”`];
}

/** The funnel: a straight bar per step, joined by what gets through. A bar's width follows the square root of its number
 * (on a straight scale the last three would be thinner than a hair). A step under the pointer, the focus or a tap tells
 * what it is and how many made it there; one the page can show has a button for it.
 * @param {any[]} steps  @param {{ shows: Record<string, { word: string, go: () => void }> }} o */
export function funnel(steps, { shows }) {
  const most = Math.max(1, ...steps.map((x) => x.n || 0)), wide = steps.map((x) => Math.max(THIN, 100 * Math.sqrt((x.n || 0) / most)));
  const say = h('div', { class: 'mk-fsay', 'aria-live': 'polite' }), rows = steps.map((x, i) => {
    const next = wide[i + 1], here = wide[i], cut = (w) => [50 - w / 2, 50 + w / 2];
    const beam = next == null ? null : h('u', { style: `clip-path:polygon(${cut(here)[0]}% 0,${cut(here)[1]}% 0,${cut(next)[1]}% 100%,${cut(next)[0]}% 100%)` });
    return h('button', { type: 'button', class: 'mk-fstep', style: `--i:${i};--at:${steps.length > 1 ? 100 * i / (steps.length - 1) : 0}%`, 'data-k': `step:${x.id}`, onpointerenter: () => pick(i), onfocus: () => pick(i), onclick: () => pick(i) },
      h('span', { class: 'mk-fpic', 'aria-hidden': 'true' }, h('i', { style: `width:${here}%` }), beam),
      h('span', { class: 'mk-fword' }, h('b', { 'data-n': x.n, 'data-pre': x.estimate ? '≈ ' : '' }, `${x.estimate ? '≈ ' : ''}${num(x.n)}`), h('span', null, x.label)));
  });
  function pick(at) {
    rows.forEach((r, i) => { r.classList.toggle('on', i === at); r.setAttribute('aria-pressed', String(i === at)); });
    const x = steps[at], before = steps[at - 1], show = shows[x.id];
    say.style.setProperty('--at', `${100 * at / Math.max(1, steps.length - 1)}%`);
    const [part, whole] = shareOf(x, before);
    say.replaceChildren(h('p', { class: 'mk-fshare' }, h('b', null, part), h('span', null, whole)),
      h('p', { class: 'mk-fnote' }, cap(x.note || x.label), x.source ? h('small', null, x.url ? outLink(x.url, 'out', x.source) : `Source: ${x.source}`) : null),
      show ? h('button', { type: 'button', class: 'primary', onclick: show.go }, show.word) : '');
  }
  pick(steps.length - 1);
  return h('figure', { class: 'mk-funnel', id: 'funnel', 'aria-label': 'From every firm to the ones to go to first' }, h('div', { class: 'mk-fsteps' }, rows), h('div', { class: 'mk-fside' }, say));
}

/** The funnel's numbers count up to what they already say. */
export function countUp(el) {
  if (CALM.matches) return;
  const list = [...el.querySelectorAll('[data-n]')], t0 = performance.now();
  const step = (now) => {
    const t = Math.min(1, Math.max(0, now - t0) / 1100), e = 1 - (1 - t) ** 4;
    for (const b of list) b.textContent = `${b.dataset.pre}${num(Math.round(Number(b.dataset.n) * e))}`;
    if (t < 1) requestAnimationFrame(step);
  };
  requestAnimationFrame(step);
}

// ------------------------------------------------------------------ what the sites are built with

/** Which tool built each site, and how many an AI built. `count(key, value)`: the firms that filter would show.
 * @param {{ builders: [string, number][], unknown: number, ai: any, st: Record<string, string>, count: (key: string, v: string) => number, onPick: (key: string, v: string) => void, whole: boolean, states: [string, number][] }} o */
export function builtBlock({ builders, unknown, ai, st, count, onPick, whole, states }) {
  const bar = (key, v, name, n, max, cls, icon) => h('button', { type: 'button', class: `mk-hbar ${cls}${st[key] === v ? ' on' : ''}`, 'aria-pressed': String(st[key] === v), 'data-k': `${key}:${v}`, onclick: () => onPick(key, st[key] === v ? '' : v) },
    h('span', null, icon, name), h('i', { 'aria-hidden': 'true' }, h('u', { style: `width:${100 * n / max}%` })), h('b', null, num(n)));
  const list = builders.slice(0, 12), top = Math.max(1, ...list.map(([, n]) => n)), sure = Object.keys(AI).map((k) => ({ k, n: count('ai', k) })), most = Math.max(1, ...sure.map((x) => x.n));
  const tools = (ai.tools || []).map((t) => ({ name: t.name, n: count('ai', `tool:${t.name}`) })).filter((t) => t.n).sort((a, b) => b.n - a.n).slice(0, 6), best = Math.max(1, ...tools.map((t) => t.n));
  const widest = Math.max(1, ...states.map(([, n]) => n));
  return h('div', { class: 'mk-ai' },
    h('section', null, h('h3', null, 'Do they have a website'), states.map(([k, n]) => bar('state', k, STATES[k], n, widest, 'state', ic('globe')))),
    h('section', null, h('h3', null, 'Built with'), list.length ? list.map(([name, n]) => bar('builder', name, name, n, top, 'made', madeWith(name))) : h('p', { class: 'mk-small' }, 'No tool recognised in this selection.'),
      unknown ? h('p', { class: 'mk-small' }, `${num(unknown)} more carry no mark we know`) : null),
    h('section', null, h('h3', null, 'Made with AI: how sure'), sure.map((x) => bar('ai', x.k, AI[x.k], x.n, most, x.k, ic('spark'))),
      whole && ai.read ? h('p', { class: 'mk-small' }, `Out of ${compact(ai.read)} sites. ${cap(ai.note || '')}`) : null,
      tools.length ? [h('h3', { class: 'mk-gap' }, 'With which AI tool'), ...tools.map((t) => bar('ai', `tool:${t.name}`, t.name, t.n, best, 'tool', ic('bot')))] : null));
}
