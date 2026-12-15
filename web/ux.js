// How he uses Beacon (task 2496, docs/design/2026-12-usage-sensing.md): what he opens, what is on his screen,
// what he taps, and where he struggles, named after the parts in /ux-map.json, sent in batches to /api/ux
// (hub/ux.py), which keeps them only from his own login. Loaded by hub.js on every hub page, after first paint.
// Nothing here changes the page. A browser driven by a program (an agent's screenshot) sends nothing; an agent
// driving his own Chrome is told apart on the hub by the tab id every event carries (hub/ux.py, agent_tabs).
(() => {
  if (window.hubUx || navigator.webdriver) return;
  const SEND_EVERY = 15000, CHUNK = 150, KEEP = 600;  // a chunk stays under keepalive's 64 KB
  const SEEN_MIN = 500, HOVER_MIN = 600, DEAD_AFTER = 1000, RAGE_TAPS = 3, RAGE_PX = 30, ORPHAN_MS = 120000;
  // desktop: a page counts as in front of him only while its window has focus and he moved, typed or scrolled in the
  // last IDLE_MS (a tab left open on a second screen once counted 27 minutes); GA4 counts engagement the same way
  const IDLE_MS = 60000;
  const BUILD = 'ux-2';  // which collector a cached page runs; raise it when the events change
  const CONTROL = 'a,button,[role="button"],[role="tab"],input,select,textarea,label,summary';
  const phone = matchMedia('(pointer: coarse)').matches && Math.min(screen.width, screen.height) < 820;
  const device = phone ? 'phone' : 'desktop';
  const fine = matchMedia('(hover: hover) and (pointer: fine)').matches;
  const store = (s) => ({
    get: (k) => { try { return s.getItem(k); } catch { return null; } },
    put: (k, v) => { try { s.setItem(k, v); } catch { /* storage blocked or full */ } },
  });
  const local = store(localStorage), tab = store(sessionStorage);
  // every event's own id: a batch sent as the page closes may be sent again by the next page; the hub keeps one
  const uid = () => Date.now().toString(36) + Math.random().toString(36).slice(2, 10);
  const words = (s, max) => (s || '').replace(/\s+/g, ' ').trim().slice(0, max);

  // ------------------------------------------------------------ the queue: one per tab, kept until the hub has it
  // Each tab keeps its own copy (sessionStorage names it, so the next page in the same tab picks it up); a copy
  // left by a tab that closed offline is taken over by the next page that loads.
  const TAB = tab.get('hub.ux.tab') || uid();
  tab.put('hub.ux.tab', TAB);
  const KEY = `hub.ux.q.${TAB}`;
  /** This tab's queue, plus any a closed tab left behind. @returns {any[]} */
  function adopt() {
    let q = [];
    try {
      const keys = Array.from({ length: localStorage.length }, (_, i) => localStorage.key(i) || '').filter((k) => k.startsWith('hub.ux.q.'));
      for (const k of keys) {
        const got = JSON.parse(local.get(k) || '{}');
        if (k !== KEY && Date.now() - (got.at || 0) <= ORPHAN_MS) continue;  // another tab that is still open
        q = q.concat(Array.isArray(got.q) ? got.q : []);
        if (k !== KEY) localStorage.removeItem(k);
      }
    } catch { return []; }
    return q;
  }
  let queue = adopt();
  const keep = () => local.put(KEY, JSON.stringify({ at: Date.now(), q: queue }));

  /** @type {{id: string, page: string, selector: string}[]} */
  let parts = [];

  // ------------------------------------------------------------ which page, which part
  // The page's own path: the bare host serves Tasks at "/", which its header marks as the current tab.
  function base() {
    const p = location.pathname.replace(/\/+$/, '');
    return p || document.querySelector('.apps a[aria-current="page"]')?.getAttribute('href') || '/';
  }
  // a hash view is its own page (/machines#/jobs); only its first word counts, so ids and searches never split it
  function pageKey() {
    const h = (location.hash.split('?')[0].match(/^#\/?[\w-]*/) || [''])[0];
    return base() + (h.replace(/^#\/?/, '') ? h : '');
  }
  const pageId = () => base().replace(/^\/+/, '').split('/')[0] || 'team';
  // a nav page that is a hash view of another (Research = /outreach#research, scripts/nav.py) owns its parts there
  const hashId = () => location.hash.replace(/^#\/?/, '').split(/[?/]/)[0];
  const mine = () => parts.filter((p) => p.page === 'shell' || p.page === pageId() || (!!hashId() && p.page === hashId()));
  /** The innermost named part an element sits in, or null. */
  function partOf(el) {
    const own = mine();
    for (let n = el instanceof Element ? el : null; n && n !== document.body; n = n.parentElement) {
      for (const p of own) { try { if (n.matches(p.selector)) return p.id; } catch { /* a bad selector: the drift check names it */ } }
    }
    return null;
  }
  // What he tapped, in words: a control's own label; anything else only its kind of element, never the text in it
  // (a tap on a mail or a note would otherwise keep a sentence of it).
  function what(el) {
    const hit = el.closest(CONTROL);
    if (!hit) return /^(HTML|BODY|MAIN)$/.test(el.tagName) || el.id === 'view' ? 'empty space' : el.tagName.toLowerCase();
    const typed = /^(INPUT|TEXTAREA|SELECT)$/.test(hit.tagName);
    const said = hit.getAttribute('aria-label') || hit.getAttribute('title') || (typed ? hit.getAttribute('placeholder') : hit.textContent);
    const text = words(said, 50);
    return hit.tagName.toLowerCase() + (text ? ` “${text}”` : '');
  }

  function log(k, fields) {
    queue.push({ t: Date.now(), i: uid(), k, page: view.page, tab: TAB, ...fields });
    if (queue.length > KEEP) queue = queue.slice(-KEEP);
  }

  // ------------------------------------------------------------ a view and its stretches in front of him
  // A view is one page (or hash view) opened; it may be hidden and shown again (another app, another tab). Each
  // stretch ends in a `leave` with its own time and the view's total; parts report their time per stretch, and
  // `again` on every stretch after the first, so the hub counts a part once per view.
  const view = { page: '', shown: 0, total: 0, since: 0, depth: 0, closed: false };
  /** @type {Map<string, {ms: number, share: number, top: number}>} parts seen in this stretch */
  let seen = new Map();
  /** @type {Set<string>} parts already reported in this view */
  let told = new Set();
  /** @type {Map<string, Set<Element>>} each part's elements now on screen */
  const showing = new Map();
  /** @type {Map<string, number>} since when each part has been on his screen (0: page hidden) */
  const timers = new Map();
  /** @type {Map<string, {n: number, ms: number}>} */
  let hovers = new Map();
  const hover = { over: /** @type {string | null} */ (null), since: 0 };

  const visible = () => document.visibilityState === 'visible';
  let input = Date.now();  // his last move, key, scroll or tap (desktop idle)
  /** In front of him: shown, and on a desktop also focused and not idle. */
  const present = () => visible() && (phone || (document.hasFocus() && Date.now() - input < IDLE_MS));
  function sight(id, r) {  // first sight in this stretch: how much of the screen the part takes and how far down it sits
    if (!seen.has(id)) seen.set(id, { ms: 0, share: Math.round(Math.min(1, r.height / innerHeight) * 100) / 100, top: Math.round(r.top + scrollY) });
  }
  function startAll() {
    for (const [id, els] of showing) {
      const first = els.values().next().value;
      if (first) sight(id, first.getBoundingClientRect());
      timers.set(id, Date.now());
    }
  }
  function stopAll(now = Date.now()) {
    for (const [id, at] of timers) { if (at) { const s = seen.get(id); if (s) s.ms += Math.max(0, now - at); } timers.set(id, 0); }
  }
  function begin() {
    const from = tab.get('hub.ux.last');
    view.page = pageKey(); view.shown = 0; view.total = 0; view.depth = 0; view.closed = false;
    view.since = present() ? Date.now() : 0;
    seen = new Map(); told = new Set(); hovers = new Map();
    log('view', { from: from && from !== view.page ? from : null, theme: document.documentElement.dataset.theme || 'paper' });
    tab.put('hub.ux.last', view.page);
    if (view.since) startAll();  // parts still on screen after a hash switch are seen in the new view too
  }
  function resume() {  // a stretch starts: shown again, back in focus, or he moved after a while idle
    if (view.since || !present()) return;
    view.closed = false; view.since = Date.now(); hover.since = view.since;  // a rest starts again with the stretch
    startAll();
  }
  function restHere(now = Date.now()) {  // the pointer's rest on a part so far, before he moves on or the stretch ends
    if (!view.since) { hover.since = now; return; }  // between stretches (blurred, idle, hidden) no rest counts
    if (hover.over && now - hover.since >= HOVER_MIN) {
      const h = hovers.get(hover.over) || { n: 0, ms: 0 };
      h.n += 1; h.ms += now - hover.since; hovers.set(hover.over, h);
    }
    hover.since = now;
  }
  function end(gone, at = Date.now()) {
    if (view.closed) {  // hidden first, then gone (a navigation fires both): say the view ended, with its total
      if (gone) log('gone', { total: view.total });
      return;
    }
    view.closed = true;
    if (fine) restHere(at);  // before the stretch closes; an idle cut ends the rest at his last input + IDLE_MS
    if (view.since) { view.shown += Math.max(0, at - view.since); view.since = 0; }
    view.total += view.shown;
    stopAll(at);
    for (const [part, s] of seen) {
      if (s.ms < SEEN_MIN) continue;
      log('seen', { part, ms: s.ms, share: s.share, top: s.top, again: told.has(part) || undefined });
      told.add(part);
    }
    for (const [part, h] of hovers) log('hover', { part, ms: h.ms, n: h.n });
    log('leave', { ms: view.shown, total: view.total, depth: view.depth, gone });
    seen = new Map(); hovers = new Map(); view.shown = 0;
  }

  // ------------------------------------------------------------ what is on his screen
  // A part counts as on screen when half of it shows, or, for a part taller than the screen, when it fills half
  // the screen; a list's rows are one part, timed once while any row shows.
  function entry(e) {
    const el = e.target, id = /** @type {HTMLElement} */ (el).dataset.uxPart || '';
    const r = e.boundingClientRect, on = e.isIntersecting && e.intersectionRect.height >= Math.min(r.height, innerHeight) * 0.5;
    const els = showing.get(id) || new Set();
    if (on === els.has(el)) return;
    if (on) {
      els.add(el); showing.set(id, els);
      if (els.size === 1 && !view.closed && view.since) { sight(id, r); timers.set(id, Date.now()); }
      return;
    }
    els.delete(el);
    if (els.size) return;
    showing.delete(id);
    const at = timers.get(id), s = seen.get(id);
    if (at && s) s.ms += Date.now() - at;
    timers.delete(id);
  }
  const io = new IntersectionObserver((entries) => { for (const e of entries) entry(e); },
    { threshold: [0, 0.05, 0.1, 0.2, 0.3, 0.4, 0.5, 0.6, 0.75, 1] });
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
  try {
    new PerformanceObserver((list) => {  // the page asked the hub for something (our own posts don't count)
      if (list.getEntries().some((x) => !x.name.includes('/api/ux'))) changed = Date.now();
    }).observe({ type: 'resource', buffered: false });
  } catch { /* old browser */ }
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
    if (el.closest(CONTROL) || getComputedStyle(el).cursor === 'pointer') {
      const at = location.href;
      window.setTimeout(() => { if (changed < now && location.href === at && visible()) log('dead', { part, what: said }); }, DEAD_AFTER);
    }
  }, true);

  // ------------------------------------------------------------ desktop: where the pointer rests
  if (fine) {
    let tick = 0;
    document.addEventListener('pointermove', (e) => {
      if (tick > e.timeStamp - 200) return;
      tick = e.timeStamp;
      const p = partOf(/** @type {Element} */ (e.target));
      if (p === hover.over) return;
      restHere();
      hover.over = p;
    }, { passive: true });
  }

  // ------------------------------------------------------------ depth and the view's life
  addEventListener('scroll', () => {
    const h = document.documentElement.scrollHeight;
    view.depth = Math.max(view.depth, Math.round(Math.min(1, (scrollY + innerHeight) / Math.max(h, 1)) * 100));
  }, { passive: true });
  document.addEventListener('visibilitychange', () => {
    if (document.hidden) { end(false); send(true); } else { input = Date.now(); resume(); }
  });
  if (!phone) {
    // another window in front, or no input for IDLE_MS: the stretch ends (at his last input + IDLE_MS when idle)
    const stir = () => { input = Date.now(); resume(); };
    addEventListener('blur', () => { if (view.since && !document.hidden) end(false); });
    addEventListener('focus', stir);
    for (const ev of ['pointermove', 'pointerdown', 'keydown', 'wheel', 'scroll', 'touchstart']) {
      addEventListener(ev, stir, { passive: true, capture: true });
    }
    setInterval(() => { if (view.since && Date.now() - input >= IDLE_MS) end(false, input + IDLE_MS); }, 5000);
  }
  addEventListener('pagehide', () => { end(true); send(true); });
  addEventListener('pageshow', (e) => { if (e.persisted) { begin(); scan(); } });  // back from the browser's page cache: a new view
  addEventListener('hashchange', () => {
    if (pageKey() === view.page) return;
    end(true); begin(); later();
  });

  // ------------------------------------------------------------ sending
  let sending = false;
  function send(leaving) {
    keep();
    if (!queue.length || (sending && !leaving)) return;
    const batch = queue.slice(0, CHUNK), ids = new Set(batch.map((x) => x.i));
    const body = JSON.stringify({ v: 1, device, build: BUILD, vw: innerWidth, vh: innerHeight, events: batch });
    sending = true;
    fetch('/api/ux', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body, keepalive: true })
      .then((r) => {
        if (r.ok || r.status === 204 || r.status === 400) {  // stored, not his, or a batch the hub will never take
          queue = queue.filter((x) => !ids.has(x.i)); keep();  // by id: another send may have taken some meanwhile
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
