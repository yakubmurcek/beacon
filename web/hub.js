'use strict';
// The hub shell, on every page: keeps the Decisions badge current. The last count is painted
// by the inline line under the header before first paint, so it never pops in.
(function () {
  const KEY = 'hub.decisionsOpen';
  const SEEN = 'hub.decisionsSeen';  // the newest decision he has had in front of him (questions.js moves it too)
  const badge = document.getElementById('hub-decisions-badge');
  if (!badge) return;
  const onDecisions = location.pathname.startsWith('/decisions');  // that page shows its own "new" pill over the deck
  const show = (n) => { badge.textContent = n > 0 ? String(n) : ''; };
  const get = (k) => { try { return localStorage.getItem(k); } catch { return null; } };
  const put = (k, v) => { try { localStorage.setItem(k, String(v)); } catch { /* storage blocked */ } };
  let pill = null;
  function hide() { if (pill) { pill.remove(); pill = null; } }
  // A decision that came in since he last looked: a pill on top of any page, one tap opens that card (2026-11-24:
  // "when a new decision comes nothing happens on the page"). Only how many: he shares his screen, so what it asks
  // stays behind the tap.
  function alertNew(qs) {
    const top = Math.max(0, ...qs.map((q) => q.id));
    if (get(SEEN) == null) put(SEEN, top);  // the first visit: what is already open is not news
    const seen = Number(get(SEEN)) || 0;
    const fresh = qs.filter((q) => q.id > seen).sort((a, b) => b.id - a.id);
    if (onDecisions || !fresh.length) return hide();
    const text = `${fresh.length} new decision${fresh.length === 1 ? '' : 's'}`;
    const key = `${top} ${text}`;  // one answered and another come in: the same words, a different card
    if (pill && pill.dataset.key === key) return;
    hide();
    pill = document.createElement('div');
    pill.className = 'new-decision'; pill.dataset.key = key; pill.setAttribute('role', 'status');
    const a = document.createElement('a');
    a.href = `/decisions?new=${fresh[0].id}`;
    a.innerHTML = '<span class="dot" aria-hidden="true"></span>';
    a.append(Object.assign(document.createElement('span'), { className: 'txt', textContent: text }));
    a.addEventListener('click', () => put(SEEN, top));
    const x = document.createElement('button');
    x.type = 'button'; x.setAttribute('aria-label', 'Hide'); x.textContent = '×';
    x.addEventListener('click', () => { put(SEEN, top); hide(); });
    pill.append(a, x);
    document.body.append(pill);
    badge.classList.remove('hub-ping'); void badge.offsetWidth; badge.classList.add('hub-ping');
  }
  async function refresh() {
    try {
      const r = await fetch('/api/questions?status=open&limit=500&brief=1', { cache: 'no-cache' });
      if (!r.ok) return;
      const now = Date.now() / 1000;  // cards he put off with Later don't count until they come back
      const got = await r.json();
      const qs = (got.questions || []).filter((q) => !(q.later_until > now));
      const waiting = Number(got.on_him) || 0;
      show(waiting);
      put(KEY, waiting);
      alertNew(qs);
    } catch { /* hub down: keep the last count */ }
  }
  addEventListener('load', () => { void refresh(); });  // after the page's own data
  setInterval(() => { if (!document.hidden) void refresh(); }, 20000);
  document.addEventListener('visibilitychange', () => { if (!document.hidden) void refresh(); });
  window.hubRefreshBadge = () => { void refresh(); };  // pages call it after he answers
})();


// The tab icon is the Beacon tower: its windows glow. Browsers show only a still
// frame of an animated SVG icon, so the frames are built from favicon.svg once and cycled.
(function () {
  const link = /** @type {HTMLLinkElement | null} */ (document.querySelector('link[rel="icon"]'));
  if (!link || matchMedia('(prefers-reduced-motion: reduce)').matches) return;
  const FRAMES = 24, STEP = 100;  // one 2.4 s loop
  fetch(link.href).then((r) => (r.ok ? r.text() : null)).then((svg) => {
    if (!svg || !svg.includes('id="win"')) return;
    const still = svg.replace(/<animate\b[^>]*>/g, '');  // favicon.svg's <animate/> tags are all self-closing
    const frames = [];
    for (let i = 0; i < FRAMES; i++) {
      const t = i / FRAMES;
      const glow = (0.35 + 0.65 * (0.5 - 0.5 * Math.cos(2 * Math.PI * t))).toFixed(2);
      const frame = still.replace(/(id="win"[^>]*opacity=")[^"]*/, `$1${glow}`);
      frames.push('data:image/svg+xml,' + encodeURIComponent(frame));
    }
    let i = 0;
    setInterval(() => { link.href = frames[i = (i + 1) % FRAMES]; }, STEP);
  }).catch(() => { /* keep the still icon */ });
})();

// The feedback pen (feedback.js) and how he uses Beacon (ux.js, task 2496: it only watches, never changes the page): both
// wait until the page has its own data, so they take nothing from the first paint.
addEventListener('load', () => {
  for (const src of ['/feedback.js', '/ux.js']) document.head.append(Object.assign(document.createElement('script'), { src }));
});

// ⌘K search (cmdk.js): a search button in the header, and ⌘K / Ctrl+K from anywhere. "/" opens it too, except on a
// page with its own search box (Tasks, Machines, Knowledge), where "/" stays that box's. The box itself loads on the
// first use, and in the background once the page is idle, so it opens at once without slowing any page down.
(() => {
  const row = document.querySelector('.top .top-row');
  if (!row) return;
  const mac = /Mac|iPhone|iPad/.test(navigator.platform || navigator.userAgent);
  let mod = null;
  const load = () => {
    if (!mod) {
      mod = import('./cmdk.js');
      mod.catch(() => { mod = null; });  // offline: the next try loads it again
    }
    return mod;
  };
  const open = () => { void load().then((m) => m.toggle()); };
  const btn = document.createElement('button');
  btn.type = 'button'; btn.className = 'cmdk-btn';
  btn.setAttribute('aria-label', 'Search');
  btn.setAttribute('aria-keyshortcuts', mac ? 'Meta+K' : 'Control+K');
  btn.title = `Search (${mac ? '⌘' : 'Ctrl+'}K)`;
  btn.innerHTML = '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><circle cx="11" cy="11" r="7"/><path d="m20 20-3.5-3.5"/></svg>'
    + `<span class="cmdk-label">Search or ask</span><kbd>${mac ? '⌘K' : 'Ctrl K'}</kbd>`;
  btn.addEventListener('click', open);
  row.insertBefore(btn, row.querySelector('.row-break'));  // last on the first row, also above page tabs and tools
  const typing = (el) => el instanceof HTMLElement && (el.isContentEditable || /^(INPUT|TEXTAREA|SELECT)$/.test(el.tagName));
  document.addEventListener('keydown', (e) => {
    if (e.isComposing || e.altKey) return;
    if ((mac ? e.metaKey : e.ctrlKey) && !e.shiftKey && e.key.toLowerCase() === 'k') { e.preventDefault(); open(); return; }  // Ctrl+K on a Mac deletes to the line's end
    if (e.key === '/' && !e.metaKey && !e.ctrlKey && !typing(e.target) && !document.querySelector('input[type="search"]:not(.cmdk-input)')) {
      e.preventDefault(); open();
    }
  });
  // a page that shows "Search  /" in its box but has no "/" of its own (Tasks): the hub focuses that box
  window.addEventListener('keydown', (e) => {
    const box = /** @type {HTMLInputElement | null} */ (document.querySelector('.top input[type="search"]'));
    if (e.key === '/' && !e.defaultPrevented && !e.metaKey && !e.ctrlKey && !typing(e.target) && box) { e.preventDefault(); box.focus(); }
  });
  const idle = window.requestIdleCallback || ((f) => setTimeout(f, 1500));
  idle(() => { void load().catch(() => { /* offline: it loads on the first ⌘K */ }); });
})();
