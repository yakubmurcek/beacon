// How every page of the hub loads, in one place (docs/reference.md "Loading"):
//   1. Its script stands in the head with blocking="render": the browser keeps the last page on the screen until this one
//      has drawn what it knew last time (snap, shared.js) or, on a first visit, the grey shape in its HTML (.sk, app.css).
//   2. The switch between the two pages is one short cross-fade (hub.css, @view-transition): the only entry animation.
//      What a page draws without his hand, on load or with fresh data, stands still at once (below).
//   3. keepFresh() asks again while the page is open, and right after an answer the hub said was old.

const HAND_MS = 1500;  // what is drawn this soon after a tap or a key is his doing: it may move
const FADE_MS = 160;

let hand = -HAND_MS;
for (const type of ['pointerdown', 'keydown']) addEventListener(type, () => { hand = performance.now(); }, { capture: true, passive: true });

let seen = false;  // the page has been on the screen
requestAnimationFrame(() => requestAnimationFrame(() => { seen = true; }));

/** @param {MutationRecord[]} records */
function settle(records) {
  if (performance.now() - hand < HAND_MS) return;
  const added = records.flatMap((r) => [...r.addedNodes]).filter((n) => n instanceof Element);
  if (!added.length) return;
  for (const a of document.getAnimations()) {
    const el = a instanceof CSSAnimation && a.effect instanceof KeyframeEffect ? a.effect.target : null;
    if (el && Number.isFinite(Number(a.effect?.getComputedTiming().endTime)) && added.some((n) => n.contains(el))) a.finish();
  }
  // a first visit: the content takes the grey shape's place in one short fade
  const shape = seen && records.some((r) => [...r.removedNodes].some((n) => n instanceof Element && n.classList.contains('sk')));
  if (shape && !matchMedia('(prefers-reduced-motion: reduce)').matches) {
    main?.animate([{ opacity: 0.3 }, { opacity: 1 }], { duration: FADE_MS, easing: 'ease-out' });
  }
}

const main = document.querySelector('main');
if (main) new MutationObserver(settle).observe(main, { childList: true, subtree: true });

/**
 * The grey shape for a view opened inside a page before its data is here (a page's own first shape stands in its HTML).
 * @param {'tiles' | 'rows' | 'split' | 'full'} kind
 * @param {number} n
 */
export function shape(kind, n) {
  const el = Object.assign(document.createElement('div'), { className: `sk sk-${kind}`, ariaHidden: 'true' });
  for (let i = 0; i < n; i++) el.append(document.createElement('i'));
  return el;
}

/** The grey shape goes: for a page that fills its boxes in place, and when there is an error to read instead. */
export function shapeOff() {
  for (const el of document.querySelectorAll('main .sk')) el.remove();
}
const error = document.getElementById('error');
if (error) new MutationObserver(() => { if (!error.hidden) shapeOff(); }).observe(error, { attributeFilter: ['hidden'] });

let watched = false;
/** True once this page asks again by itself: only then may api() take an old answer first. */
export const watching = () => watched;

const SOON = [1200, 2500, 5000, 10000];  // after an old answer the hub is building a new one: ask again, less and less often
/**
 * Call it before the page's first load. Asks again every `every` ms while the page is in front, when he comes back to it, and soon after an old answer.
 * @param {() => unknown} load
 * @param {number} every
 * @param {() => boolean} [may] false while a redraw would take something from under his hands
 */
export function keepFresh(load, every, may = () => true) {
  const go = () => { if (!document.hidden && may()) void load(); };
  watched = true;
  let timer = 0, tries = 0;
  setInterval(() => { tries = 0; go(); }, every);
  document.addEventListener('visibilitychange', go);
  addEventListener('hub:stale', () => {
    if (timer || tries >= SOON.length) return;
    timer = window.setTimeout(() => { timer = 0; go(); }, SOON[tries++]);
  });
}
