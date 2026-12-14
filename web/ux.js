// How he uses Beacon (task 2496, docs/design/2026-12-usage-sensing.md): what he opens, what is on his screen,
// what he taps, and where he struggles, named after the parts in /ux-map.json, sent in batches to /api/ux
// (hub/ux.py), which keeps them only from his own login. Loaded by hub.js on every hub page, after first paint.
// Nothing here changes the page. A browser driven by a program (an agent's screenshot) sends nothing.
(() => {
  if (window.hubUx || navigator.webdriver) return;
  const QUEUE = 'hub.ux.queue', LAST = 'hub.ux.last';
  const SEND_EVERY = 15000, CHUNK = 150, KEEP = 600;  // a chunk stays under keepalive's 64 KB
  const SEEN_MIN = 500, HOVER_MIN = 600, DEAD_AFTER = 1000, RAGE_TAPS = 3, RAGE_PX = 30;
  const phone = matchMedia('(pointer: coarse)').matches && Math.min(screen.width, screen.height) < 820;
  const device = phone ? 'phone' : 'desktop';
  const fine = matchMedia('(hover: hover) and (pointer: fine)').matches;
  const build = (document.querySelector('script[src*="ux.js"]')?.getAttribute('src')?.match(/[?&]v=([\w.-]+)/) || [])[1] || '';
  const get = (k) => { try { return localStorage.getItem(k); } catch { return null; } };
  const put = (k, v) => { try { localStorage.setItem(k, v); } catch { /* storage blocked or full */ } };
  // every event's own id: a batch sent as the page closes may also be sent again by the next page; the hub keeps one
  const uid = () => Date.now().toString(36) + Math.random().toString(36).slice(2, 10);
  const words = (s, max) => (s || '').replace(/\s+/g, ' ').trim().slice(0, max);

  /** @type {{id: string, page: string, selector: string}[]} */
  let parts = [];
  /** @type {object[]} */
  let queue = [];
  try { queue = JSON.parse(get(QUEUE) || '[]'); } catch { queue = []; }

  // ------------------------------------------------------------ which page, which part
  // a hash view is its own page (/machines#/jobs), with ids and queries cut so the views add up
  function pageKey() {
    const h = location.hash.split('?')[0].replace(/\/\d+(?=\/|$)/g, '/:id');
    return location.pathname.replace(/\/+$/, '') + (h.length > 1 ? h : '') || '/';
  }
  const pageId = () => location.pathname.replace(/^\/+/, '').split('/')[0] || 'team';
  const mine = () => parts.filter((p) => p.page === 'shell' || p.page === pageId());
  /** The innermost named part an element sits in, or null. */
  function partOf(el) {
    const own = mine();
    for (let n = el instanceof Element ? el : null; n && n !== document.body; n = n.parentElement) {
      for (const p of own) { try { if (n.matches(p.selector)) return p.id; } catch { /* a bad selector: the drift check names it */ } }
    }
    return null;
  }
  function what(el) {
    const hit = el.closest('a,button,[role="button"],[role="tab"],input,select,textarea,label,summary') || el;
    if (/^(HTML|BODY|MAIN)$/.test(hit.tagName) || hit.id === 'view') return 'empty space';  // not every word on the page
    const said = hit.getAttribute('aria-label') || hit.getAttribute('title') || (hit.tagName === 'INPUT' ? hit.getAttribute('placeholder') : hit.innerText);
    const text = words(said, 50);
    return hit.tagName.toLowerCase() + (text ? ` “${text}”` : '');
  }

  function log(k, fields) {
    queue.push({ t: Date.now(), i: uid(), k, page: view.page, ...fields });
    if (queue.length > KEEP) queue = queue.slice(-KEEP);
  }

  // ------------------------------------------------------------ a view: time in front of him, depth, parts seen
  const view = { page: '', start: 0, shown: 0, since: 0, depth: 0, closed: false };
  /** @type {Map<string, {ms: number, share: number | null, top: number}>} */
  let seen = new Map();
  /** @type {Map<Element, number>} when each part's element came half into view */
  const onScreen = new Map();
  /** @type {Map<string, {n: number, ms: number}>} */
  let hovers = new Map();

  function begin() {
    const from = get(LAST);
    view.page = pageKey(); view.start = Date.now(); view.shown = 0; view.depth = 0; view.closed = false;
    view.since = document.visibilityState === 'visible' ? Date.now() : 0;
    seen = new Map(); hovers = new Map();
    log('view', { hash: location.hash.slice(0, 60), from: from && from !== view.page ? from : null, theme: document.documentElement.dataset.theme || 'paper' });
    put(LAST, view.page);
    for (const el of onScreen.keys()) {  // parts still on screen after a hash switch are seen in the new view too
      sight(/** @type {HTMLElement} */ (el).dataset.uxPart || '', el.getBoundingClientRect());
      onScreen.set(el, view.since ? Date.now() : 0);
    }
  }
  function pause() {
    if (view.since) { view.shown += Date.now() - view.since; view.since = 0; }
    for (const [el, at] of onScreen) { if (at) { add(el, Date.now() - at); onScreen.set(el, 0); } }
  }
  function resume() {
    view.closed = false;
    if (!view.since) view.since = Date.now();
    for (const el of onScreen.keys()) onScreen.set(el, Date.now());
  }
  function markGone() {
    const last = /** @type {any} */ (queue.findLast((e) => /** @type {any} */ (e).k === 'leave'));
    if (last) last.gone = true;
  }
  function end(gone) {
    if (view.closed) {  // hidden first, then gone (a navigation fires both): the view's one leave says it was left
      if (gone) markGone();
      return;
    }
    view.closed = true;
    pause();
    for (const [part, s] of seen) if (s.ms >= SEEN_MIN) log('seen', { part, ms: s.ms, share: s.share, top: s.top });
    for (const [part, h] of hovers) log('hover', { part, ms: h.ms, n: h.n });
    log('leave', { ms: view.shown, depth: view.depth, gone });
    seen = new Map(); hovers = new Map(); view.shown = 0;
  }
  function add(el, ms) {
    const id = /** @type {HTMLElement} */ (el).dataset.uxPart;
    const s = id && seen.get(id);
    if (s) s.ms += ms;
  }

  // ------------------------------------------------------------ what is on his screen
  // first sight in this view: how much of the screen the part takes and how far down it sits
  function sight(id, r) {
    if (!seen.has(id)) seen.set(id, { ms: 0, share: Math.round(Math.min(1, r.height / innerHeight) * 100) / 100, top: Math.round(r.top + scrollY) });
  }
  function entry(e) {
    const el = /** @type {HTMLElement} */ (e.target);
    if (e.isIntersecting && e.intersectionRatio >= 0.5) {
      sight(el.dataset.uxPart || '', e.boundingClientRect);
      onScreen.set(el, document.visibilityState === 'visible' ? Date.now() : 0);
      return;
    }
    const at = onScreen.get(el);
    if (at) add(el, Date.now() - at);
    onScreen.delete(el);
  }
  const io = new IntersectionObserver((entries) => { for (const e of entries) entry(e); }, { threshold: [0, 0.5] });
  const watched = new WeakSet();
  function scan() {
    for (const p of mine()) {
      let els = [];
      try { els = [...document.querySelectorAll(p.selector)]; } catch { continue; }
      for (const el of els) {
        if (watched.has(el)) continue;
        watched.add(el); /** @type {HTMLElement} */ (el).dataset.uxPart = p.id; io.observe(el);
      }
    }
  }
  let scanQueued = 0;
  const later = () => { if (!scanQueued) scanQueued = window.setTimeout(() => { scanQueued = 0; scan(); }, 800); };

  // ------------------------------------------------------------ taps, angry taps, taps that did nothing
  let changed = 0;  // the last time the page changed, navigated or asked the hub for something
  new MutationObserver((recs) => {
    if (recs.every((r) => r.attributeName === 'data-ux-part')) return;  // our own naming of parts is no change
    changed = Date.now(); later();
  }).observe(document.body, { childList: true, subtree: true, attributes: true, characterData: true });
  try { new PerformanceObserver(() => { changed = Date.now(); }).observe({ type: 'resource', buffered: false }); } catch { /* old browser */ }
  /** @type {{t: number, x: number, y: number}[]} */
  let recent = [];
  let raged = 0;
  document.addEventListener('click', (e) => {
    const el = /** @type {Element} */ (e.target);
    if (!(el instanceof Element)) return;
    const part = partOf(el), said = what(el), now = Date.now();
    log('tap', { part, what: said });
    recent = recent.filter((r) => now - r.t < 1000 && Math.hypot(r.x - e.clientX, r.y - e.clientY) < RAGE_PX).concat({ t: now, x: e.clientX, y: e.clientY });
    if (recent.length >= RAGE_TAPS && now - raged > 1000) { raged = now; log('rage', { part, what: said }); }
    // a dead tap: it looks tappable (a link, a button, a pointer cursor) and nothing happened within a second
    const tappable = el.closest('a,button,[role="button"],[role="tab"],summary,label') || getComputedStyle(el).cursor === 'pointer';
    if (tappable) {
      const at = location.href;
      window.setTimeout(() => { if (changed < now && location.href === at && !document.hidden) log('dead', { part, what: said }); }, DEAD_AFTER);
    }
  }, true);

  // ------------------------------------------------------------ desktop: where the pointer rests
  if (fine) {
    let over = /** @type {string | null} */ (null), since = 0, tick = 0;
    document.addEventListener('pointermove', (e) => {
      if (tick > e.timeStamp - 200) return;
      tick = e.timeStamp;
      const p = partOf(/** @type {Element} */ (e.target)), now = Date.now();
      if (p === over) return;
      if (over && now - since >= HOVER_MIN) {
        const h = hovers.get(over) || { n: 0, ms: 0 };
        h.n += 1; h.ms += now - since; hovers.set(over, h);
      }
      over = p; since = now;
    }, { passive: true });
  }

  // ------------------------------------------------------------ depth and the view's life
  addEventListener('scroll', () => {
    const h = document.documentElement.scrollHeight;
    view.depth = Math.max(view.depth, Math.round(Math.min(1, (scrollY + innerHeight) / Math.max(h, 1)) * 100));
  }, { passive: true });
  document.addEventListener('visibilitychange', () => {
    if (document.hidden) { end(false); send(true); } else resume();
  });
  addEventListener('pagehide', () => { end(true); send(true); });
  addEventListener('pageshow', (e) => { if (e.persisted) { begin(); scan(); } });  // back from the browser's page cache: a new view
  addEventListener('hashchange', () => {
    if (pageKey() === view.page) return;
    end(true); begin(); later();
  });

  // ------------------------------------------------------------ sending
  let sending = false;
  function send(leaving) {
    put(QUEUE, JSON.stringify(queue));
    if (!queue.length || (sending && !leaving)) return;
    const batch = queue.slice(0, CHUNK);
    const body = JSON.stringify({ v: 1, device, build, vw: innerWidth, vh: innerHeight, events: batch });
    sending = true;
    fetch('/api/ux', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body, keepalive: true })
      .then((r) => {
        if (r.ok || r.status === 204 || r.status === 400) {  // stored, not his, or a batch the hub will never take
          queue = queue.slice(batch.length); put(QUEUE, JSON.stringify(queue));
        }
      })
      .catch(() => { /* offline: kept for the next try */ })
      .finally(() => { sending = false; });
  }
  setInterval(() => { if (!document.hidden) send(false); }, SEND_EVERY);

  window.hubUx = { log: (k, fields) => log(k, fields || {}), page: pageKey };
  begin();
  fetch('/ux-map.json', { cache: 'no-cache' }).then((r) => r.json()).then((m) => {
    parts = Array.isArray(m.parts) ? m.parts : [];
    scan();
  }).catch(() => { /* no map: pages and taps are still counted, parts are not */ });
})();
