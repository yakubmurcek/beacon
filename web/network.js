// Network: the Machines page's overview (#/). Every box a card on one map (its OS logo, its role in words, thin RAM and
// disk bars, a count of what is broken), the lines between them labelled with what flows (read from the workflow
// registry: hub/flows.py links), dots moving only while both ends report. Tap a card: its detail slides in on the
// right and the map moves so nothing hides under it; tap the map or Escape to close. Built once, updated in place on
// every refresh, so its motion never restarts. A phone gets the same cards in one column and a sheet from below.
import { date, h, s } from './shared.js';
import { broken, closeBtn, diskPct, diskTone, icon, logo, panelParts, ramPct, tone } from './machines-panel.js';
import { osOf, otherProblems, shortRole, span } from './machines-words.js';

const CALM = matchMedia('(prefers-reduced-motion: reduce)');
const FRESH_SEC = 120;  // a collector reports every 10 s: two minutes of silence stops the dots
const PANEL_W = 400, PANEL_GAP = 20;
const RIGHT = 1077;  // where the map's right-hand cards end; the left ones start as far from the other edge
/** Tailscale's nine dots, the tailnet's mark. */
const tailnet = (size) => s('svg', { width: size, height: size, viewBox: '0 0 24 24', 'aria-hidden': 'true', fill: 'currentColor' },
  ...[[3, 12, 1], [12, 12, 1], [21, 12, 1], [12, 21, 1], [3, 3, .25], [12, 3, .25], [21, 3, .25], [3, 21, .25], [21, 21, .25]]
    .map(([cx, cy, o]) => s('circle', { cx, cy, r: 2.7, opacity: o })));

/** A box that reported nothing and runs nothing of his: a phone, a tablet, a TV. */
export const isDevice = (m) => !m.stats && !m.seen_at && !m.always_on;

export class Network {
  /** @param {{hub: string, home: string|null, now: () => number, onSelect: (name: string|null) => void, refresh: () => Promise<void>}} ctx */
  constructor(ctx) {
    this.ctx = ctx;
    this.sel = null;
    /** @type {import('./machines-panel.js').Sub} */
    this.sub = null;  // the one thing of the machine he tapped in the panel
    this.list = [];
    this.links = [];
    this.disks = [];
    this.key = '';
    this.query = '';
    this.first = true;
    this.stage = h('div', { class: 'net-stage', onclick: (e) => { if (!e.target.closest('button, a, .net-panel')) this.select(null); } });
    this.panel = h('aside', { class: 'net-panel', hidden: true, 'aria-live': 'polite' });
    this.refreshBtn = h('button', { type: 'button', class: 'net-refresh', title: 'Ask every box again', 'aria-label': 'Ask every box again',
      onclick: () => this.refresh() }, h('span', { class: 'beat' }), h('span', { class: 'when' }, 'Ask again'));
    this.el = h('section', { class: 'net', id: 'network' },
      h('div', { class: 'net-head' },
        h('div', { class: 'net-title' }, h('h1', {}, 'Network'), h('span', {}, 'Tap a machine for details')),
        h('div', { class: 'net-legend' },
          h('span', {}, h('i', { class: 'lg-dot' }), 'Data moving'),

          h('span', {}, h('i', { class: 'lg-off' }), 'Offline'),
          this.refreshBtn)),
      this.stage);
    this.stage.append(this.panel);
    new ResizeObserver(() => this.fit()).observe(this.stage);
    document.addEventListener('keydown', (e) => { if (e.key !== 'Escape' || !this.sel) return;
      if (this.sub) this.open(null); else this.select(null);
    });
  }

  /** Ask every box again now, the button spinning until the answers are in. */
  refresh() {
    if (this.refreshBtn.classList.contains('busy')) return;
    this.refreshBtn.classList.add('busy');
    void this.ctx.refresh().finally(() => setTimeout(() => this.refreshBtn.classList.remove('busy'), 400));
  }

  /** New data: rebuild the drawing only when the set of boxes or the width class changed. */
  update(list, links, disks, query) {
    this.list = list;
    this.links = links || [];
    this.disks = disks || [];
    this.query = query || '';
    const phone = innerWidth < 760;
    const key = `${phone}|${list.map((m) => `${m.machine}:${isDevice(m)}`).join(',')}|${this.disks.map((d) => d.name).join(',')}|${this.links.length}`;
    if (key !== this.key) { this.key = key; this.build(phone); }
    const last = Math.max(0, ...list.map((m) => m.seen_at || 0));
    /** @type {HTMLElement} */ (this.refreshBtn.querySelector('.when')).textContent = last ? `Checked ${date(last, { hour: '2-digit', minute: '2-digit' })}` : 'Ask again';
    this.paint();
    if (this.sel === '#devices') this.devices();
    else if (this.sel) this.fill(list.find((m) => m.machine === this.sel), true);
  }

  // ------------------------------------------------------------ layout

  /** Where each card sits: the hub on top, the home server in the middle, computers beside it, the rest below. */
  layout(phone) {
    const { hub } = this.ctx;
    const shown = this.list.filter((m) => !isDevice(m) || m.role);
    const home = shown.find((m) => m.machine === this.ctx.home) || shown.find((m) => m.machine === hub) || shown[0];
    const top = home && home.machine !== hub ? shown.find((m) => m.machine === hub) : null;
    const rest = shown.filter((m) => m !== home && m !== top);
    const big = rest.filter((m) => (m.stats || m.always_on) && osOf(m) !== 'raspberrypi');
    const side = big.slice(0, 2);
    const low = rest.filter((m) => !side.includes(m));
    if (phone) return this.column(home, top, side, low);
    const W = 1162, CX = W / 2, BW = 232, LW = 212;
    const nodes = [];
    const midY = top ? 190 : 24;
    if (top) nodes.push({ m: top, x: CX - BW / 2, y: 24, w: BW, kind: 'top' });
    if (home) nodes.push({ m: home, x: CX - BW / 2, y: midY, w: BW, kind: 'main' });
    side.forEach((m, i) => { nodes.push({ m, x: i ? RIGHT - BW : W - RIGHT, y: midY, w: BW, kind: 'side' }); });
    const per = 5;
    const rows = Math.ceil(low.length / per);
    low.forEach((m, i) => {
      const row = Math.floor(i / per), inRow = Math.min(per, low.length - row * per), col = i % per;
      const step = Math.min(264, (W - 40) / inRow);
      nodes.push({ m, x: CX - (step * (inRow - 1)) / 2 + col * step - LW / 2, y: midY + 170 + row * 110, w: LW, kind: 'low' });
    });
    const H = (rows ? midY + 170 + (rows - 1) * 110 + 72 : midY + 72) + 4;
    const at = (name) => nodes.find((n) => n.m.machine === name);
    const main = home ? at(home.machine) : null;
    const edges = main ? this.edges(nodes, main, top ? at(top.machine) : null) : [];
    if (!main) this.trunk = null;
    const disk = this.disks[0] && main ? diskCard(this.disks[0], at(this.disks[0].live?.machine) || main) : null;
    return { W, H, nodes, edges, disk, phone: false };
  }

  /** The lines from the home server: up to the hub, out to the computers beside it, down the tailnet trunk to the rest. */
  edges(nodes, main, t) {
    const home = main.m;
    const edges = [];
    const cx = main.x + main.w / 2, cy = main.y + 36;
    if (t) {
      edges.push({ a: t.m.machine, b: home.machine, d: `M${cx} ${t.y + 72} L${cx} ${main.y}`, lx: cx + 12, ly: (t.y + 72 + main.y) / 2, anchor: 'start', dots: 2 });
    }
    for (const n of nodes.filter((x) => x.kind === 'side')) {
      const left = n.x < main.x;
      const x1 = left ? n.x + n.w : main.x + main.w, x2 = left ? main.x : n.x;
      edges.push({ a: n.m.machine, b: home.machine, d: `M${x1} ${cy} L${x2} ${cy}`, lx: (x1 + x2) / 2, ly: cy - 14, anchor: 'middle', dots: 2 });
    }
    const lows = nodes.filter((x) => x.kind === 'low');
    if (lows.length) {
      const ty = main.y + 72 + 38;
      this.trunk = { d: `M${cx} ${main.y + 72} L${cx} ${ty}`, lx: cx + 12, ly: main.y + 72 + 27 };
      for (const n of lows) {
        const nx = n.x + n.w / 2;
        edges.push({ a: n.m.machine, b: home.machine, d: `M${cx} ${main.y + 72} L${cx} ${ty} C${cx} ${ty + 34} ${nx} ${n.y - 34} ${nx} ${n.y}`, low: true, dots: 1 });
      }
    } else this.trunk = null;
    return edges;
  }

  /** A phone: one column, the home server first; a spine runs through the cards with the same moving dots. */
  column(home, top, side, low) {
    const W = Math.max(300, this.stage.clientWidth || innerWidth - 32), order = [home, top, ...side, ...low].filter(Boolean);
    const nodes = order.map((m, i) => ({ m, x: 0, y: i * 96, w: W, kind: i ? 'low' : 'main' }));
    const edges = [];
    for (let i = 1; i < nodes.length; i++) {
      const y1 = nodes[i - 1].y + 72, y2 = nodes[i].y;
      edges.push({ a: nodes[i].m.machine, b: (i === 1 ? nodes[0] : nodes[i - 1]).m.machine, link: [nodes[i].m.machine, nodes[0].m.machine],
        d: `M36 ${y1} L36 ${y2}`, lx: 52, ly: (y1 + y2) / 2, anchor: 'start', dots: 1 });
    }
    this.trunk = null;
    const disk = this.disks[0] ? { d: this.disks[0], x: 0, y: nodes.length * 96, w: W, phone: true } : null;
    return { W, H: nodes.length * 96 - 24 + (disk ? 96 : 0), nodes, edges, disk, phone: true };
  }

  /** What flows between two boxes, from the registry: its word, or null. */
  linkOf(a, b) {
    return this.links.find((l) => (l.a === a && l.b === b) || (l.a === b && l.b === a)) || null;
  }

  // ------------------------------------------------------------ drawing

  build(phone) {
    const L = this.layout(phone);
    this.L = L;
    const intro = this.first && !CALM.matches;
    this.first = false;
    const plane = h('div', { class: `net-plane${intro ? ' intro' : ''}${phone ? ' phone' : ''}`, style: `width:${L.W}px;height:${L.H}px` });
    const svg = s('svg', { width: L.W, height: L.H, viewBox: `0 0 ${L.W} ${L.H}`, class: 'net-lines', 'aria-hidden': 'true' });
    const dots = h('div', { class: 'net-dots' });
    const main = L.nodes.find((n) => n.kind === 'main');
    if (main && !phone) {
      plane.append(h('div', { class: 'net-glow', style: `left:${main.x + main.w / 2 - 150}px;top:${main.y + 36 - 90}px` }));
      if (intro) for (const d of ['.25s', '.6s']) plane.append(h('div', { class: 'net-rip', style: `left:${main.x}px;top:${main.y}px;width:${main.w}px;animation-delay:${d}` }));
    }
    if (intro) plane.append(h('div', { class: 'net-scan' }));
    this.drawEdges(L, svg, plane);
    if (L.disk) drawDisk(L.disk, svg, plane);
    plane.prepend(svg);
    plane.append(dots);
    this.dotsEl = dots;
    this.cards = new Map();
    L.nodes.forEach((n, i) => { plane.append(this.cardFor(n, i)); });
    const others = this.list.filter((m) => isDevice(m) && !m.role);
    this.moreBtn = others.length ? h('button', { type: 'button', class: 'net-more', onclick: (ev) => { ev.stopPropagation(); this.select('#devices'); } },
      tailnet(12), others.length === 1 ? '1 other device' : `${others.length} other devices`) : null;
    this.plane = plane;
    // a phone's sheet hangs off the body: a moving parent would make position: fixed relative to it
    this.stage.replaceChildren(plane, ...(this.moreBtn ? [this.moreBtn] : []), ...(phone ? [] : [this.panel]));
    if (phone) document.body.append(this.panel);
    if (intro) setTimeout(() => plane.classList.remove('intro'), 2600);
    this.fit();
  }

  /** Every line, its label (what flows) and the tailnet trunk. */
  drawEdges(L, svg, plane) {
    this.paths = [];
    L.edges.forEach((e, i) => {
      const p = s('path', { d: e.d, class: `net-ln${e.low ? ' low' : ''}`, pathLength: 1, style: `animation-delay:${(0.35 + i * 0.06).toFixed(2)}s`, 'data-a': e.a, 'data-b': e.b });
      svg.append(p);
      this.paths.push({ e, p, dots: [] });
      const link = e.low ? null : this.linkOf(...(e.link || [e.a, e.b]));
      if (link && e.lx != null) {
        plane.append(h('span', { class: `net-lbl ${e.anchor === 'start' ? 'start' : ''}`, title: link.workflows.slice(0, 6).join(' · '),
          style: `left:${e.lx}px;top:${e.ly}px` }, link.label));
      }
    });
    if (this.trunk) {
      svg.prepend(s('path', { d: this.trunk.d, class: 'net-ln trunk', pathLength: 1, style: 'animation-delay:.6s' }));
      plane.append(h('span', { class: 'net-lbl start', style: `left:${this.trunk.lx}px;top:${this.trunk.ly}px` }, tailnet(10), 'Tailnet'));
    }
  }

  /** A machine's card, empty: paint() fills it. */
  cardFor(n, i) {
    const b = h('button', { type: 'button', class: `net-node k-${n.kind}`, 'data-id': n.m.machine, 'aria-pressed': 'false',
      style: `left:${n.x}px;top:${n.y}px;width:${n.w}px;--dl:${(n.kind === 'main' ? 0.15 : 0.4 + i * 0.08).toFixed(2)}s`,
      onclick: (ev) => { ev.stopPropagation(); this.select(this.sel === n.m.machine ? null : n.m.machine); },
      onpointerenter: () => this.hover(n.m.machine), onpointerleave: () => this.hover(null) });
    this.cards.set(n.m.machine, { b, n });
    return b;
  }

  /** Every card's look from its box's state, every line's dots from both ends reporting. */
  paint() {
    const now = this.ctx.now();
    const fresh = (m) => !!(m?.online && m.seen_at && now - m.seen_at < FRESH_SEC);
    const by = new Map(this.list.map((m) => [m.machine, m]));
    for (const { b, n } of this.cards.values()) {
      n.m = by.get(n.m.machine) || n.m;
      this.paintCard(b, n, now);
    }
    for (const item of this.paths) moveDots(item, by, fresh, this.dotsEl);
  }

  /** One card: its state, logo, role, bars and badge. */
  paintCard(b, n, now) {
    const m = n.m;
    const off = !m.online;
    const ram = ramPct(m), disk = diskPct(m);
    const os = osOf(m);
    const hit = matches(m, this.query);
    b.className = `net-node k-${n.kind}${off ? ' off' : ''}${hit ? '' : ' miss'}${this.sel === m.machine ? ' on' : ''}`;
    b.setAttribute('aria-label', `${m.machine}, details`);
    const sub = off ? offWords(m, now) : shortRole(m) || osWords(m) || 'Online';
    b.replaceChildren(...[
      ...(this.sel === m.machine ? [h('span', { class: 'burst' }), h('span', { class: 'burst b2' })] : []),
      off ? null : badge(m, disk),
      h('span', { class: 'net-chip' }, logo(os, 17)),
      h('span', { class: 'net-txt' },
        h('b', { translate: 'no' }, m.machine),
        h('small', { class: off && m.always_on ? 'bad-t' : '' }, sub),
        !off && (ram != null || disk != null) ? h('span', { class: 'net-bars' },
          bar('RAM', ram), bar('Disk', disk, diskTone(m))) : null)].filter(Boolean));
  }

  hover(name) {
    if (!this.plane) return;
    this.plane.classList.toggle('hovering', !!name);
    for (const { b, n } of this.cards.values()) b.classList.toggle('hot', n.m.machine === name);
    for (const { e, p } of this.paths) p.classList.toggle('hot', !!name && (e.a === name || e.b === name));
  }

  /** Scale the map to the room it has: all of it in view, beside the panel when one is open. */
  fit() {
    if (!this.L || !this.plane) return;
    const sw = this.stage.clientWidth, sh = this.stage.clientHeight - 44;  // the bottom strip is the other devices' button
    if (!sw) return;
    const { W, H } = this.L;
    if (this.L.phone) { this.plane.style.transform = ''; return; }
    const open = !!this.sel;
    const room = open && sw - PANEL_W - PANEL_GAP > 560 ? sw - PANEL_W - PANEL_GAP : sw;
    const k = Math.min(1.25, (sh - 32) / H, (room - 48) / W);
    const x = (room - W * k) / 2, y = Math.max(8, (sh - H * k) * 0.35);  // a little above the middle, as a map reads
    this.plane.style.transform = `translate(${x.toFixed(1)}px,${y.toFixed(1)}px) scale(${k.toFixed(3)})`;
  }

  // ------------------------------------------------------------ the panel

  /** @param {string | null} name @param {import('./machines-panel.js').Sub} [sub] what of it to open at once */
  select(name, sub = null) {
    const was = this.sel;
    this.sel = name;
    this.sub = sub;
    if (!name) {
      if (was && !this.panel.hidden) {
        this.panel.classList.add('out');
        clearTimeout(this.closing);
        this.closing = setTimeout(() => { this.panel.hidden = true; this.panel.classList.remove('out'); }, CALM.matches ? 0 : 380);
      }
    } else {
      clearTimeout(this.closing);
      this.panel.classList.remove('out');
      this.panel.hidden = false;
      if (name === '#devices') this.devices();
      else this.fill(this.list.find((m) => m.machine === name));
    }
    this.stage.classList.toggle('has-panel', !!name);
    this.paint();
    this.plane?.classList.add('glide');  // only his tap moves the map: the first fit stands still
    this.fit();
    this.ctx.onSelect(name && name !== '#devices' ? name : null);
  }

  devices() {
    const others = this.list.filter((m) => isDevice(m) && !m.role);
    this.panel.replaceChildren(h('div', { class: 'dt still' },
      h('div', { class: 'np-head' }, h('span', { class: 'np-chip' }, tailnet(20)),
        h('div', {}, h('h3', {}, 'Other devices'), h('p', {}, 'No jobs here')), closeBtn(() => this.select(null))),
      h('div', { class: 'mp-lines' }, others.map((m) => h('div', { class: 'mp-line' },
        h('i', { class: `mp-dot d-${m.online ? 'ok' : 'none'}` }), h('span', { translate: 'no' }, m.machine),
        h('small', {}, m.online ? 'online' : offWords(m, this.ctx.now())))))));
  }

  /** Swap the panel to one thing of the machine (a job, a purpose, its outages…), or back to the machine. */
  open(sub) {
    this.sub = sub;
    this.fill(this.list.find((m) => m.machine === this.sel));
    /** @type {HTMLElement | null} */ (this.panel.querySelector(sub ? '.np-back' : '.np-close'))?.focus({ preventScroll: true });
  }

  /** Draw the machine in the panel. A refresh (`still`) keeps the scroll and plays no entrance again. */
  fill(m, still = false) {
    if (!m) { this.select(null); return; }
    const at = still ? this.panel.scrollTop : 0;
    const held = still && this.panel.contains(document.activeElement) ? [...this.panel.querySelectorAll('button, a')].indexOf(/** @type {Element} */ (document.activeElement)) : -1;
    this.panel.setAttribute('aria-label', `${m.machine}, details`);
    this.panel.replaceChildren(h('div', { class: `dt${still ? ' still' : ''}` }, panelParts(m, this.sub, { now: this.ctx.now(), hub: this.ctx.hub, links: this.links,
      close: () => this.select(null), go: (sub) => this.open(sub), select: (name) => { if (this.cards?.has(name)) this.select(name); } })));
    this.panel.scrollTop = at;
    if (held >= 0) /** @type {HTMLElement | undefined} */ (this.panel.querySelectorAll('button, a')[held])?.focus({ preventScroll: true });
  }
}

/** What is broken, in words on a card's corner: its failing jobs, else what else needs a look. */
function badge(m, disk) {
  const bad = broken(m).length, others = otherProblems(m).length, full = disk != null && disk >= 90;
  if (!bad && !others && !full) return null;
  const words = bad ? `${bad} failing` : others ? `${others} to check` : 'Disk full';
  return h('span', { class: `net-badge ${m.state === 'bad' || bad ? 'bad' : 'warn'}`, title: [bad ? `${bad} failing jobs` : null, ...(m.problems || [])].filter(Boolean).join(' · ') }, words);
}

/** The unplugged backup disk's card, top right, and its dashed line from the box it belongs to. */
function diskCard(d, owner) {
  const disk = { d, x: RIGHT - 232, y: 24, w: 232 };
  const sx = owner.x + owner.w * 0.8, sy = owner.y;
  const cx = disk.x + disk.w / 2;
  disk.edge = `M${sx} ${sy} C${sx} ${sy - 52} ${cx} ${disk.y + 124} ${cx} ${disk.y + 72}`;
  return disk;
}

function drawDisk(disk, svg, plane) {
  const { d, x, y, w } = disk;
  if (disk.edge) svg.append(s('path', { d: disk.edge, class: 'net-ln gone' }));
  plane.append(h('a', { class: 'net-disk', href: '#/storage', style: `left:${x}px;top:${y}px;width:${w}px;--dl:.7s` },
    h('span', { class: 'net-disk-ic' }, icon('disk', 18)),
    h('span', { class: 'net-txt' }, h('b', {}, d.name || 'Backup disk'), h('small', {}, d.live_note ? 'Not plugged in' : 'Unplugged'))));
}

/** Dots move along a line only while both ends report. */
function moveDots(item, by, fresh, host) {
  const { e, p } = item;
  const a = by.get(e.a), z = by.get(e.b);
  const live = !!(a?.online && z?.online);
  p.classList.toggle('down', !live);
  const moving = live && fresh(a) && !CALM.matches;
  if (moving && !item.dots.length) {
    for (let k = 0; k < e.dots; k++) {
      const back = k % 2 && !e.low ? ';animation-direction:reverse' : '';
      const dot = h('span', { class: 'mv', style: `offset-path:path('${e.d}');animation-duration:${(1.8 + (e.d.length % 7) * 0.12).toFixed(2)}s;animation-delay:${(k * 1.1).toFixed(2)}s${back}` });
      item.dots.push(dot);
      host.append(dot);
    }
  } else if (!moving && item.dots.length) {
    for (const d of item.dots) d.remove();
    item.dots = [];
  }
}

/** The search box: a box matches by its name, role, problems or job names. */
const matches = (m, q) => !q || [m.machine, m.role, ...(m.problems || []), ...(m.jobs || []).map((j) => j.name)].some((x) => String(x || '').toLowerCase().includes(q));
/** "macOS 26.1", "Ubuntu 24.04": what a box with no role runs, in two words. @param {any} m */
const osWords = (m) => String((m.versions?.os) || (m.tailscale?.os) || '').split(/\s+/).slice(0, 2).join(' ');

/** "off · 16 d" for a box that is not reporting. */
function offWords(m, now) {
  const seen = (m.tailscale && m.tailscale.last_seen > 0 && m.tailscale.last_seen) || m.seen_at;
  return (m.state === 'asleep' ? 'asleep' : 'off') + (seen ? ` · ${span(now - seen)}` : '');
}

/** A thin bar on a card under its name and number, so a red one says how full it is without a tap. */
function bar(label, p, state) {
  if (p == null) return h('span', { class: 'nb none' });
  return h('span', { class: `nb t-${state || tone(p)}` }, h('span', { class: 'nb-w' }, `${label} ${p}%`),
    h('span', { class: 'nb-track' }, h('i', { style: `width:${p}%` })));
}
