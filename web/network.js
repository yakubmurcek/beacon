// Network: the Machines page's overview (#/). Every box a card on one map (its OS logo, its role in words, thin RAM and
// disk bars, a count of what is broken), the lines between them labelled with what flows (read from the workflow
// registry: hub/flows.py links), dots moving only while both ends report. Tap a card: its detail slides in on the
// right and the map moves so nothing hides under it; tap the map or Escape to close. Built once, updated in place on
// every refresh, so its motion never restarts. A phone gets the same cards in one column and a sheet from below.
import { h, s } from './shared.js';
import { LOGO } from './logos.js';
import { osOf, shortRole, span } from './machines-words.js';

const CALM = matchMedia('(prefers-reduced-motion: reduce)');
const FRESH_SEC = 120;  // a collector reports every 10 s: two minutes of silence stops the dots
const BAD_JOB = new Set(['failed', 'overdue', 'gone']);
const PANEL_W = 380, PANEL_GAP = 20;
const ICON = {
  ram: 'M6 19v-3M10 19v-3M14 19v-3M18 19v-3M8 11V9M16 11V9M12 11V9M2 15h20M2 7a2 2 0 0 1 2-2h16a2 2 0 0 1 2 2v1.1a2 2 0 0 0 0 3.837V17a2 2 0 0 1-2 2H4a2 2 0 0 1-2-2v-5.1a2 2 0 0 0 0-3.837Z',
  disk: 'M22 12H2M5.45 5.11 2 12v6a2 2 0 0 0 2 2h16a2 2 0 0 0 2-2v-6l-3.45-6.89A2 2 0 0 0 16.76 4H7.24a2 2 0 0 0-1.79 1.11zM6 16h.01M10 16h.01',
  chip: 'M6 6h12v12H6zM9 2v4M15 2v4M9 18v4M15 18v4M2 9h4M2 15h4M18 9h4M18 15h4',
  jobs: 'M8 6h13M8 12h13M8 18h13M3 6h.01M3 12h.01M3 18h.01',
  close: 'M6 6l12 12M18 6L6 18',
  check: 'M20 6 9 17l-5-5',
  chev: 'M9 18l6-6-6-6',
  dots: 'M3 12h.01M12 12h.01M21 12h.01M12 21h.01',
};

/** A stroked 24x24 icon. */
const icon = (d, size = 14, cls = '') => s('svg', { width: size, height: size, viewBox: '0 0 24 24', fill: 'none', stroke: 'currentColor',
  'stroke-width': 2, 'stroke-linecap': 'round', 'stroke-linejoin': 'round', 'aria-hidden': 'true', class: cls || null }, s('path', { d }));
/** A brand mark, filled. */
const logo = (os, size) => s('svg', { width: size, height: size, viewBox: '0 0 24 24', 'aria-hidden': 'true', class: 'net-logo' },
  s('path', { d: LOGO[os] || LOGO.ubuntu, fill: 'currentColor' }));
/** Tailscale's nine dots, the tailnet's mark. */
const tailnet = (size) => s('svg', { width: size, height: size, viewBox: '0 0 24 24', 'aria-hidden': 'true', fill: 'currentColor' },
  ...[[3, 12, 1], [12, 12, 1], [21, 12, 1], [12, 21, 1], [3, 3, .25], [12, 3, .25], [21, 3, .25], [3, 21, .25], [21, 21, .25]]
    .map(([cx, cy, o]) => s('circle', { cx, cy, r: 2.7, opacity: o })));

const pct = (used, total) => (total > 0 ? Math.round((used / total) * 100) : 0);
const ramPct = (m) => (m.stats?.mem_total ? pct(m.stats.mem_total - m.stats.mem_avail, m.stats.mem_total) : null);
/** The fullest disk, by the hub's own % (the one its alarm reads). */
const diskPct = (m) => {
  const ds = (m.stats?.disks) || [];
  return ds.length ? Math.max(...ds.map((d) => d.pct ?? pct(d.size - d.free, d.size))) : null;
};
const tone = (p) => (p >= 90 ? 'bad' : p >= 75 ? 'warn' : 'ok');
const badJobs = (m) => (m.jobs || []).filter((j) => j.own && BAD_JOB.has(j.status));
/** A box that reported nothing and runs nothing of his: a phone, a tablet, a TV. */
export const isDevice = (m) => !m.stats && !m.seen_at && !m.always_on;

export class Network {
  /** @param {{hub: string, home: string|null, now: () => number, more: (m: any) => any[], title: (j: any) => string,
   *   onSelect: (name: string|null) => void, refresh: () => Promise<void>}} ctx */
  constructor(ctx) {
    this.ctx = ctx;
    this.sel = null;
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
        h('div', { class: 'net-title' }, h('h2', {}, 'Network'), h('span', {}, 'Tap a machine for details')),
        h('div', { class: 'net-legend' },
          h('span', {}, h('i', { class: 'lg-dot' }), 'Data moving'),
          h('span', {}, h('i', { class: 'lg-bar' }), 'RAM · disk'),
          h('span', {}, h('i', { class: 'lg-off' }), 'Offline'),
          this.refreshBtn)),
      this.stage);
    this.stage.append(this.panel);
    new ResizeObserver(() => this.fit()).observe(this.stage);
    document.addEventListener('keydown', (e) => { if (e.key === 'Escape' && this.sel) this.select(null); });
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
    this.paint();
    if (this.sel) this.fill(list.find((m) => m.machine === this.sel));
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
    const W = 1162, CX = W / 2, BW = 200, LW = 180;
    const nodes = [];
    const midY = top ? 190 : 24;
    if (top) nodes.push({ m: top, x: CX - BW / 2, y: 24, w: BW, kind: 'top' });
    if (home) nodes.push({ m: home, x: CX - BW / 2, y: midY, w: BW, kind: 'main' });
    side.forEach((m, i) => { nodes.push({ m, x: i ? 877 : 85, y: midY, w: BW, kind: 'side' }); });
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
    const bad = badJobs(m).length, count = bad || ownProblems(m);
    const os = osOf(m);
    const ram = ramPct(m), disk = diskPct(m);
    const hit = matches(m, this.query);
    b.className = `net-node k-${n.kind}${off ? ' off' : ''}${hit ? '' : ' miss'}${this.sel === m.machine ? ' on' : ''}`;
    b.setAttribute('aria-label', `${m.machine}, details`);
    const sub = off ? offWords(m, now) : shortRole(m) || osWords(m) || 'Online';
    b.replaceChildren(...[
      ...(this.sel === m.machine ? [h('span', { class: 'burst' }), h('span', { class: 'burst b2' })] : []),
      !off && count ? h('span', { class: `net-badge ${m.state === 'bad' || bad ? 'bad' : 'warn'}`, title: [bad ? `${bad} failing jobs` : null, ...(m.problems || [])].filter(Boolean).join(' · ') }, String(count)) : null,
      h('span', { class: 'net-chip' }, logo(os, 17)),
      h('span', { class: 'net-txt' },
        h('b', { translate: 'no' }, m.machine),
        h('small', { class: off && m.always_on ? 'bad-t' : '' }, sub),
        !off && (ram != null || disk != null) ? h('span', { class: 'net-bars' },
          bar('RAM', ram, ICON.ram), bar('Disk', disk, ICON.disk)) : null)].filter(Boolean));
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
    const sw = this.stage.clientWidth, sh = this.stage.clientHeight;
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

  select(name) {
    const was = this.sel;
    this.sel = name;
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
      if (!was) this.panel.scrollTop = 0;
      this.panel.classList.toggle('flip', !this.panel.classList.contains('flip'));
    }
    this.stage.classList.toggle('has-panel', !!name);
    this.paint();
    this.plane?.classList.add('glide');  // only his tap moves the map: the first fit stands still
    this.fit();
    this.ctx.onSelect(name && name !== '#devices' ? name : null);
  }

  devices() {
    const others = this.list.filter((m) => isDevice(m) && !m.role);
    this.panel.replaceChildren(closeBtn(() => this.select(null)),
      h('div', { class: 'dt-in np-head' }, h('span', { class: 'np-chip' }, tailnet(24)),
        h('div', {}, h('h3', {}, 'Other devices'), h('p', {}, 'On the tailnet, nothing of yours runs there'))),
      h('ul', { class: 'np-list dt-in', style: '--d:.08s' }, others.map((m) => h('li', {},
        h('span', { class: `np-dot ${m.online ? 'ok' : 'off'}` }), h('b', { translate: 'no' }, m.machine),
        h('small', {}, m.online ? 'online' : offWords(m, this.ctx.now()))))));
  }

  fill(m) {
    if (!m) { this.select(null); return; }
    const now = this.ctx.now();
    const off = !m.online;
    const ram = ramPct(m), disk = diskPct(m);
    const own = (m.jobs || []).filter((j) => j.own), bad = badJobs(m);
    const ts = m.tailscale;
    const net = (ts ? ts.online : !off) ? 'Online' : 'Offline';
    const k = this.panel.classList.contains('flip') ? 'a' : 'b';
    const up = m.stats?.uptime_s ? `Up ${span(m.stats.uptime_s)}` : null;
    const flows = this.links.filter((l) => l.a === m.machine || l.b === m.machine);
    this.panel.replaceChildren(h('div', { class: `dt k-${k}` },
      closeBtn(() => this.select(null)),
      h('div', { class: 'dt-in np-head', style: '--d:0s' },
        h('span', { class: 'np-chip dt-chip' }, logo(osOf(m), 26)),
        h('div', {}, h('h3', { translate: 'no' }, m.machine), h('p', {}, [shortRole(m) || m.role || '', up].filter(Boolean).join(' · '))),
        h('span', { class: `np-net ${net === 'Online' ? 'on' : 'off'}`, title: 'Tailscale' }, tailnet(13), off && !ts ? offWords(m, now) : net)),
      h('div', { class: 'np-tiles' },
        tile('RAM', ICON.chip, ram, fullWords(ram, 'in use'), '.08s'),
        tile('Disk', ICON.disk, disk, fullWords(disk, 'used'), '.14s'),
        jobsTile(own.length, bad.length, '.2s')),
      (m.problems || []).length ? h('ul', { class: 'np-problems dt-in', style: '--d:.24s' }, m.problems.map((p) => h('li', {}, p))) : null,
      failing(bad, own, this.ctx.title),
      uptime(m),
      worksWith(flows, m.machine),
      h('div', { class: 'np-sec np-extra' }, h('div', { class: 'np-cap' }, h('span', {}, 'Everything else')), ...this.ctx.more(m))));
  }

  fitSoon() { requestAnimationFrame(() => this.fit()); }
}

/** The unplugged backup disk's card, top right, and its dashed line from the box it belongs to. */
function diskCard(d, owner) {
  const disk = { d, x: 877, y: 24, w: 200 };
  const sx = owner.x + owner.w * 0.8, sy = owner.y;
  disk.edge = { d: `M${sx} ${sy} C${sx} ${sy - 52} ${disk.x + 100} ${disk.y + 124} ${disk.x + 100} ${disk.y + 72}`, lx: (sx + disk.x + 100) / 2, ly: (sy + disk.y + 72) / 2 - 6 };
  return disk;
}

function drawDisk(disk, svg, plane) {
  const { d, x, y, w } = disk;
  if (disk.edge) {
    svg.append(s('path', { d: disk.edge.d, class: 'net-ln gone' }));
    plane.append(h('span', { class: 'net-lbl bad', style: `left:${disk.edge.lx}px;top:${disk.edge.ly}px` }, 'Unplugged'));
  }
  plane.append(h('a', { class: 'net-disk', href: '#/storage', style: `left:${x}px;top:${y}px;width:${w}px;--dl:.7s` },
    h('span', { class: 'net-disk-ic' }, icon(ICON.disk, 18)),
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

/** Problems of a box beyond its being off (that one shows as the dashed card). */
const ownProblems = (m) => (m.problems || []).filter((p) => !/offline|not reporting|stopped reporting/i.test(p)).length;
/** The search box: a box matches by its name, role, problems or job names. */
const matches = (m, q) => !q || [m.machine, m.role, ...(m.problems || []), ...(m.jobs || []).map((j) => j.name)].some((x) => String(x || '').toLowerCase().includes(q));
const fullWords = (p, fine) => {
  if (p == null) return 'not measured';
  if (p >= 90) return 'almost full';
  return p >= 75 ? 'getting full' : fine;
};

/** The failing jobs of a box, or a check that all run. */
function failing(bad, own, title) {
  return h('div', { class: 'np-sec' },
    h('div', { class: 'np-cap' }, h('span', {}, 'Failing jobs'), h('b', { class: bad.length ? 'bad-t' : '' }, bad.length ? `${bad.length} of ${own.length}` : 'none')),
    bad.length ? h('div', { class: 'np-rows' }, bad.slice(0, 6).map((j, i) => h('a', { class: 'np-row dt-row', href: '#/jobs', style: `--d:${(0.3 + i * 0.07).toFixed(2)}s`, title: j.why || '' },
      h('i', { class: 'np-dot bad' }), h('span', {}, title(j)), icon(ICON.chev, 14, 'np-go'))),
    bad.length > 6 ? h('a', { class: 'np-more', href: '#/jobs' }, `See ${bad.length - 6} more failing jobs`) : null)
      : h('div', { class: 'np-ok' }, icon(ICON.check, 16), own.length ? `All ${own.length} jobs running fine` : 'No jobs of yours run here'));
}

/** The boxes this one exchanges work with, and the word for what flows. */
function worksWith(flows, name) {
  return flows.length ? h('div', { class: 'np-sec' }, h('div', { class: 'np-cap' }, h('span', {}, 'Works with')),
    h('div', { class: 'np-flows' }, flows.map((l) => h('span', { title: l.workflows.join(' · ') },
      h('b', {}, l.label), h('small', { translate: 'no' }, l.a === name ? l.b : l.a))))) : null;
}

/** "macOS 26.1", "Ubuntu 24.04": what a box with no role runs, in two words. @param {any} m */
const osWords = (m) => String((m.versions?.os) || (m.tailscale?.os) || '').split(/\s+/).slice(0, 2).join(' ');

/** "off · 16 d" for a box that is not reporting. */
function offWords(m, now) {
  const seen = (m.tailscale && m.tailscale.last_seen > 0 && m.tailscale.last_seen) || m.seen_at;
  return (m.state === 'asleep' ? 'asleep' : 'off') + (seen ? ` · ${span(now - seen)}` : '');
}

/** A thin bar on a card, no number: its length and colour say it (the number is in the detail). */
function bar(label, p, d) {
  if (p == null) return h('span', { class: 'nb none' });
  return h('span', { class: `nb t-${tone(p)}`, title: `${label} ${p}%` }, icon(d, 11),
    h('span', { class: 'nb-track' }, h('i', { style: `width:${p}%` })));
}

function closeBtn(fn) {
  return h('button', { type: 'button', class: 'np-close', onclick: (e) => { e.stopPropagation(); fn(); } }, icon(ICON.close, 15), 'Close');
}

/** A detail tile: the number, twelve segments, a word. */
function tile(label, d, p, sub, delay) {
  const lit = p == null ? 0 : Math.round((p / 100) * 12);
  const t = p == null ? 'none' : tone(p);
  return h('div', { class: `np-tile dt-in t-${t}`, style: `--d:${delay}` },
    h('div', { class: 'np-th' }, icon(d, 13), label),
    h('div', { class: 'np-tv' }, h('span', { class: 'dt-num' }, p == null ? '—' : String(p)), p == null ? null : h('small', {}, '%')),
    h('div', { class: 'np-seg' }, Array.from({ length: 12 }, (_, i) => h('i', { class: i < lit ? 'on' : '', style: `animation-delay:${(0.35 + i * 0.025).toFixed(3)}s` }))),
    h('div', { class: 'np-ts' }, sub));
}

function jobsTile(n, bad, delay) {
  const red = n ? Math.max(bad ? 1 : 0, Math.round((12 * bad) / n)) : 0;
  return h('div', { class: `np-tile dt-in t-jobs${n ? '' : ' t-none'}`, style: `--d:${delay}` },
    h('div', { class: 'np-th' }, icon(ICON.jobs, 13), 'Jobs'),
    h('div', { class: 'np-tv' }, h('span', { class: 'dt-num' }, n ? String(n) : '—')),
    h('div', { class: 'np-seg' }, Array.from({ length: 12 }, (_, i) => h('i', { class: !n ? '' : i >= 12 - red ? 'on bad' : 'on good', style: `animation-delay:${(0.35 + i * 0.025).toFixed(3)}s` }))),
    h('div', { class: `np-ts ${bad ? 'bad-t' : n ? 'good-t' : ''}` }, !n ? 'none tracked' : bad ? `${bad} failing` : 'all fine'));
}

/** Uptime over 30 days from the box that probes it (hub/uptime.py): a block a day. */
function uptime(m) {
  const u = m.uptime && !m.uptime.error && (m.uptime.days || []).length ? m.uptime : null;
  const low = u && Number(u.uptime['30d']) < 90;
  return h('div', { class: 'np-sec' },
    h('div', { class: 'np-cap' }, h('span', {}, 'Uptime · 30 days'), u ? h('b', { class: `np-big ${low ? 'bad-t' : ''}` }, `${u.uptime['30d']}%`) : null),
    u ? [h('div', { class: 'np-days' }, u.days.map((d, i) => h('i', { class: `dt-bar st-${dayState(d)}`, style: `--i:${i}`, title: d.day || '' }))),
      h('div', { class: 'np-key' }, [['good', 'Up'], ['warn', 'Down < 1 h'], ['bad', 'Down 1 h+'], ['planned', 'Planned'], ['none', 'No data']].map(([c, w]) => h('span', {}, h('i', { class: `st-${c}` }), w)))]
      : h('div', { class: 'np-empty' }, 'No uptime probe on this machine yet'));
}

/** One day's block: green = up all day, yellow = down under an hour, red = longer, grey = only planned or not watched. */
export function dayState(d) {
  if (!d.known) return 'none';
  if (d.down >= 60) return 'bad';
  if (d.down > 0) return 'warn';
  return d.planned > 0 ? 'planned' : 'good';
}
