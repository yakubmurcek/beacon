// The city map on /market: a pin per firm on the city's own river, borders and roads, drawn on a canvas so nine thousand
// pins pan and zoom smoothly. No map service and no script from elsewhere: the base is GeoJSON from the hub.
//
// One finger scrolls the page and two move the map; opened to the full screen, one finger moves it. The wheel zooms with
// ctrl (a trackpad pinch), after a click into the map, or on the full screen, so the page never gets stuck on it.
import { $, h, num } from './shared.js';
import { ic, KINDS, kindOf, mark, RANK } from './market-parts.js';

const WORLD = 1000;                // the city's width in drawing units
const MAX = 60;                    // deepest zoom against the whole city
const TAP = 14;                    // how far from a pin a tap still counts, px
const SAME = 3;                    // pins this close share one spot, px

/** @param {{ onFirm: (id: string) => void, nicheName: (id: string) => string }} opts */
export function cityMap(opts) {
  const canvas = /** @type {HTMLCanvasElement} */ (h('canvas', { class: 'mk-canvas', role: 'img', tabindex: 0, 'aria-label': 'Map of the firms' }));
  const tip = h('div', { class: 'tooltip mk-tip', hidden: true });
  const pick = h('div', { class: 'mk-pick', hidden: true });
  const none = h('p', { class: 'mk-map-none', hidden: true }, 'No firm fits these filters.');
  const credit = h('a', { class: 'mk-credit', target: '_blank', rel: 'noopener noreferrer', hidden: true });
  const tool = (icon, label, onclick) => h('button', { type: 'button', 'aria-label': label, title: label, onclick }, ic(icon));
  const full = tool('expand', 'Full screen map', () => setFull(!box.classList.contains('full')));
  const beat = /** @type {HTMLCanvasElement} */ (h('canvas', { class: 'mk-beat', 'aria-hidden': 'true' }));
  const box = h('div', { class: 'mk-map' }, canvas, beat, none, pick, tip, credit, h('div', { class: 'mk-map-tools' },
    tool('plus', 'Zoom in', () => zoomBy(1.8)), tool('minus', 'Zoom out', () => zoomBy(1 / 1.8)), tool('fit', 'Whole city', () => glide(fitAll())), full));
  const ctx = /** @type {CanvasRenderingContext2D} */ (canvas.getContext('2d')), over = /** @type {CanvasRenderingContext2D} */ (beat.getContext('2d'));

  /** @type {any[]} */ let firms = [];
  /** @type {Map<string, any[]>} */ let byKind = new Map();
  /** @type {{ x: number, y: number, name: string, size: number }[]} */ let labels = [];
  /** @type {Record<string, Path2D>} */ let paths = {};
  /** @type {(lon: number, lat: number) => [number, number]} */ let project = (lon, lat) => [lon, lat];
  let world = { x0: 0, y0: 0, x1: WORLD, y1: WORLD };
  const view = { k: 1, x: 0, y: 0 };                      // screen = world * k + (x, y)
  let size = { w: 0, h: 0, dpr: 1 }, fitted = 1, frame = 0, active = false, hot = '';
  /** @type {any} */ let colors = null;
  const sprites = new Map();

  // ---------------------------------------------------------------- the base

  /** @param {any} base GeoJSON with a bbox  @param {any[]} all every firm */
  function setBase(base, all) {
    const at = all.filter((f) => f.lat && f.lon), lons = at.map((f) => f.lon).sort((a, b) => a - b), lats = at.map((f) => f.lat).sort((a, b) => a - b);
    const cut = (list, p) => list[Math.round((list.length - 1) * p)] ?? 0;
    const [w, s, e, n] = base?.bbox || [cut(lons, .01), cut(lats, .01), cut(lons, .99), cut(lats, .99)];
    const squash = Math.cos(((s + n) / 2) * Math.PI / 180), unit = WORLD / Math.max(1e-6, (e - w) * squash);
    project = (lon, lat) => [(lon - w) * squash * unit, (n - lat) * unit];
    world = { x0: 0, y0: 0, x1: WORLD, y1: Math.max(1, (n - s) * unit) };
    paths = { city: new Path2D(), district: new Path2D(), river: new Path2D(), road: new Path2D(), motorway: new Path2D() };
    labels = [];
    for (const f of base?.features || []) addShape(f);
    for (const f of at) [f.x, f.y] = project(f.lon, f.lat);
    if (base?.credit) {
      credit.textContent = base.credit;
      if (base.credit_url) credit.setAttribute('href', base.credit_url);
      credit.hidden = false;
    }
    Object.assign(view, fitAll());
    draw();
  }

  function addShape({ properties: p, geometry: g }) {
    if (p.kind === 'label') {
      const [x, y] = project(g.coordinates[0], g.coordinates[1]);
      labels.push({ x, y, name: p.name, size: p.size || 0 });
      return;
    }
    const path = paths[p.level === 'motorway' ? 'motorway' : p.kind];
    if (!path) return;
    for (const line of g.type === 'Polygon' ? g.coordinates : [g.coordinates]) {
      line.forEach(([lon, lat], i) => { path[i ? 'lineTo' : 'moveTo'](...project(lon, lat)); });
      if (g.type === 'Polygon') path.closePath();
    }
  }

  // ---------------------------------------------------------------- drawing

  function palette() {
    const css = getComputedStyle(document.documentElement), at = (name) => css.getPropertyValue(name).trim();
    const own = Object.fromEntries(RANK.map((k) => [k, at(KINDS[k].color)]));
    return { ...own, line: at('--line-strong'), edge: at('--dim'), road: at('--line'), river: at('--q2'), land: at('--panel'), text: at('--muted'), bg: at('--bg'), ring: at('--text') };
  }

  const shapes = {
    ring: (c, r) => c.arc(0, 0, r * .85, 0, 7),
    triangle: (c, r) => { c.moveTo(0, -r * 1.1); c.lineTo(r * 1.1, r * .8); c.lineTo(-r * 1.1, r * .8); c.closePath(); },
    gem: (c, r) => { c.moveTo(0, -r); c.lineTo(r, 0); c.lineTo(0, r); c.lineTo(-r, 0); c.closePath(); },
    diamond: (c, r) => { c.moveTo(0, -r); c.lineTo(r, 0); c.lineTo(0, r); c.lineTo(-r, 0); c.closePath(); },
  };

  /** One pin drawn once per kind and size; the map then only stamps it. */
  function sprite(kind, grow) {
    const key = `${kind}:${grow}:${size.dpr}`;
    if (sprites.has(key)) return sprites.get(key);
    const { shape, r } = kindOf(kind), radius = r * grow, half = Math.ceil(radius * 1.2 + 3);
    const c = document.createElement('canvas'), p = /** @type {CanvasRenderingContext2D} */ (c.getContext('2d'));
    c.width = c.height = 2 * half * size.dpr;
    p.scale(size.dpr, size.dpr);
    p.translate(half, half);
    p.beginPath();
    shapes[shape](p, radius);
    p.strokeStyle = colors.bg;                            // a ring of the page's colour keeps crossing pins apart
    const hollow = shape === 'ring' || shape === 'gem';
    p.lineWidth = hollow ? radius * .6 + 2.4 : 2.4;
    p.stroke();
    if (hollow) { p.strokeStyle = colors[kind]; p.lineWidth = Math.max(1.6, radius * .5); p.stroke(); } else { p.fillStyle = colors[kind]; p.fill(); }
    const made = { c, half };
    sprites.set(key, made);
    return made;
  }

  const zoom = () => view.k / fitted;
  /** Pins grow slowly while the city grows fast. */
  const growth = () => Math.round((Math.max(.7, Math.min(1, size.w / 900)) + Math.log2(Math.max(1, zoom())) * .22) * 10) / 10;

  function drawBase() {
    const { dpr } = size;
    ctx.setTransform(view.k * dpr, 0, 0, view.k * dpr, view.x * dpr, view.y * dpr);
    const line = (path, color, px) => { ctx.strokeStyle = color; ctx.lineWidth = px / view.k; ctx.stroke(path); };
    ctx.lineJoin = 'round';
    ctx.fillStyle = colors.land;
    ctx.fill(paths.city);
    ctx.fillStyle = colors.river;
    ctx.fill(paths.river, 'evenodd');
    line(paths.river, colors.river, 1.2);
    line(paths.road, colors.road, 1 + growth() * .4);
    line(paths.motorway, colors.road, 1.6 + growth() * .8);
    line(paths.district, colors.line, 1);
    line(paths.city, colors.edge, 1.6);
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
  }

  function drawLabels() {
    ctx.font = '600 11px Inter, sans-serif';
    ctx.textAlign = 'center';
    ctx.lineWidth = 3;
    ctx.strokeStyle = colors.bg;
    ctx.fillStyle = colors.text;
    const taken = [];
    for (const l of [...labels].sort((a, b) => b.size - a.size)) {
      const x = l.x * view.k + view.x, y = l.y * view.k + view.y;
      if (x < 0 || y < 0 || x > size.w || y > size.h) continue;
      if (taken.some((t) => Math.abs(t.x - x) < 58 && Math.abs(t.y - y) < 18)) continue;
      taken.push({ x, y });
      ctx.strokeText(l.name, x, y);
      ctx.fillText(l.name, x, y);
    }
  }

  /** The firms of a kind that are on the screen now, with their place on it. */
  function visible(kind) {
    return (byKind.get(kind) || []).map((f) => [f.x * view.k + view.x, f.y * view.k + view.y])
      .filter(([x, y]) => x > -20 && y > -20 && x < size.w + 20 && y < size.h + 20);
  }

  /** The thousands of small marks go down as one shape per kind, the few hundred that matter as stamps with their own rim. */
  function drawPins() {
    const grow = growth(), crowd = Math.min(1, .5 + Math.log2(Math.max(1, zoom())) * .2);   // from afar the crowd is a haze
    const some = (byKind.get('first')?.length || 0) + (byKind.get('look')?.length || 0) > 0;
    for (const kind of RANK) {                            // what matters most is drawn last, on top
      ctx.globalAlpha = some && kind !== 'first' && kind !== 'look' ? crowd : 1;
      const { shape, r, rim } = kindOf(kind);
      if (rim) drawStamps(visible(kind), sprite(kind, grow)); else drawDots(visible(kind), kind, r * grow, shape === 'square' || r * grow < 2);
    }
    ctx.globalAlpha = 1;
  }
  function drawStamps(at, { c, half }) {
    for (const [x, y] of at) ctx.drawImage(c, x - half, y - half, 2 * half, 2 * half);
  }
  function drawDots(at, kind, r, square) {
    ctx.fillStyle = colors[kind];
    ctx.beginPath();
    for (const [x, y] of at) {
      if (square) ctx.rect(x - r, y - r, 2 * r, 2 * r); else { ctx.moveTo(x + r, y); ctx.arc(x, y, r, 0, 7); }
    }
    ctx.fill();
  }

  function paint() {
    frame = 0;
    if (!size.w || !paths.river) return;
    colors ||= palette();
    ctx.setTransform(1, 0, 0, 1, 0, 0);
    ctx.clearRect(0, 0, canvas.width, canvas.height);
    drawBase();
    drawPins();
    drawLabels();
    drawHot();
  }

  function drawHot() {
    const f = hot && firms.find((x) => x.id === hot);
    if (!f) return;
    ctx.beginPath();
    ctx.arc(f.x * view.k + view.x, f.y * view.k + view.y, 12, 0, 7);
    ctx.strokeStyle = colors.ring;
    ctx.lineWidth = 2;
    ctx.stroke();
  }

  /** A ring runs out of every firm to go to first, each in its own time. Drawn on its own sheet, so the pins stay still. */
  let beating = 0, shown = false;
  function pulse(now) {
    beating = shown && !document.hidden ? requestAnimationFrame(pulse) : 0;
    if (!size.w || !colors) return;
    over.setTransform(size.dpr, 0, 0, size.dpr, 0, 0);
    over.clearRect(0, 0, size.w, size.h);
    over.strokeStyle = colors.first;
    over.lineWidth = 1.5;
    const grow = growth();
    visible('first').forEach(([x, y], i) => {
      const t = ((now / 2600 + i * .37) % 1) * 1.6;
      if (t > 1) return;
      over.globalAlpha = (1 - t) * .8;
      over.beginPath();
      over.arc(x, y, (6 + 14 * t) * grow, 0, 7);
      over.stroke();
    });
  }
  const wake = () => { if (shown && !beating && !matchMedia('(prefers-reduced-motion: reduce)').matches) beating = requestAnimationFrame(pulse); };
  new IntersectionObserver((all) => { shown = all[all.length - 1].isIntersecting; wake(); }).observe(box);
  document.addEventListener('visibilitychange', wake);
  const draw = () => { if (!frame) frame = requestAnimationFrame(paint); };

  // ---------------------------------------------------------------- moving around

  /** The view that shows this part of the world, with a little air around it. */
  function fit(b, most = MAX) {
    const pad = Math.min(24, size.w * .04), k = Math.min((size.w - 2 * pad) / Math.max(1, b.x1 - b.x0), (size.h - 2 * pad) / Math.max(1, b.y1 - b.y0), most * fitted);
    return { k, x: size.w / 2 - k * (b.x0 + b.x1) / 2, y: size.h / 2 - k * (b.y0 + b.y1) / 2 };
  }
  function fitAll() {
    if (!size.w) return { ...view };
    fitted = 1e9;
    const all = fit(world);
    fitted = all.k;
    return all;
  }

  function clamp(v) {
    v.k = Math.max(fitted * .9, Math.min(fitted * MAX, v.k));
    const keep = 80, inside = (at, span, room) => Math.min(room - keep, Math.max(keep - span, at));
    v.x = inside(v.x, world.x1 * v.k, size.w);
    v.y = inside(v.y, world.y1 * v.k, size.h);
    return v;
  }

  function zoomAt(by, cx, cy) {
    const k = Math.max(fitted * .9, Math.min(fitted * MAX, view.k * by)), f = k / view.k;
    Object.assign(view, clamp({ k, x: cx - (cx - view.x) * f, y: cy - (cy - view.y) * f }));
    pick.hidden = true;
    draw();
  }
  function zoomBy(by) {
    const cx = size.w / 2, cy = size.h / 2, k = Math.max(fitted * .9, Math.min(fitted * MAX, view.k * by)), f = k / view.k;
    glide(clamp({ k, x: cx - (cx - view.x) * f, y: cy - (cy - view.y) * f }));
  }

  let gliding = 0;
  /** @type {any[]} */ let aim = [];                     // the firms the view was last sent to; none = the whole city
  function glide(to) {
    const from = { ...view }, t0 = performance.now(), ms = matchMedia('(prefers-reduced-motion: reduce)').matches ? 1 : 320;
    cancelAnimationFrame(gliding);
    pick.hidden = true;
    const step = (now) => {
      const t = Math.min(1, Math.max(0, now - t0) / ms), e = 1 - (1 - t) ** 3;
      for (const key of ['k', 'x', 'y']) view[key] = from[key] + (to[key] - from[key]) * e;
      paint();
      if (t < 1) gliding = requestAnimationFrame(step);
    };
    gliding = requestAnimationFrame(step);
  }

  /** Moves to where these firms are: a district he picked. The few far-off ones do not stretch the view. */
  function focus(list) {
    const at = list.filter((f) => f.x != null);
    aim = list;
    if (at.length < 2) return glide(fitAll());
    const cut = (key, p) => at.map((f) => f[key]).sort((a, b) => a - b)[Math.round((at.length - 1) * p)];
    return glide(fit({ x0: cut('x', .03), x1: cut('x', .97), y0: cut('y', .03), y1: cut('y', .97) }, 14));
  }

  function setFull(on) {
    box.classList.toggle('full', on);
    document.documentElement.classList.toggle('mk-locked', on);
    full.setAttribute('aria-label', on ? 'Close the full screen map' : 'Full screen map');
    full.replaceChildren(ic(on ? 'cross' : 'expand'));
    measure();
    fitAll();
    focus(aim);
  }

  // ---------------------------------------------------------------- what is under a finger

  /** The firms under a point: the most important kind there, nearest first. */
  function under(px, py, reach) {
    let best = -1, hits = [];
    for (const f of firms) {
      const d = Math.hypot(f.x * view.k + view.x - px, f.y * view.k + view.y - py);
      if (d > reach) continue;
      const rank = RANK.indexOf(f.segment);
      if (rank > best) { best = rank; hits = []; }
      if (rank === best) hits.push({ f, d });
    }
    hits.sort((a, b) => a.d - b.d);
    const top = hits[0]?.f;
    return top ? hits.map((x) => x.f).filter((f) => Math.hypot(f.x - top.x, f.y - top.y) * view.k <= SAME) : [];
  }

  function tapAt(px, py) {
    tip.hidden = true;
    const hits = under(px, py, TAP);
    if (hits.length < 2) {
      pick.hidden = true;
      if (hits[0]) opts.onFirm(hits[0].id);
      return;
    }
    pick.replaceChildren(h('b', null, `${num(hits.length)} firms at this spot`), h('div', null, hits.slice(0, 30).map((f) =>
      h('button', { type: 'button', onclick: () => opts.onFirm(f.id) }, mark(f.segment), h('span', null, f.name), h('small', null, opts.nicheName(f.niche))))));
    pick.hidden = false;
    pick.style.left = `${Math.max(8, Math.min(size.w - pick.offsetWidth - 8, px + 12))}px`;
    pick.style.top = `${Math.max(8, Math.min(size.h - pick.offsetHeight - 8, py + 12))}px`;
  }

  function hover(e) {
    const r = canvas.getBoundingClientRect(), f = under(e.clientX - r.left, e.clientY - r.top, 8)[0];
    canvas.style.cursor = f ? 'pointer' : '';
    tip.hidden = !f;
    if (!f) return;
    tip.replaceChildren(h('b', null, f.name), h('div', { class: 'row' }, mark(f.segment), h('span', null, kindOf(f.segment).label)),
      h('div', { class: 'row' }, h('span', null, opts.nicheName(f.niche))));
    tip.style.left = `${Math.min(innerWidth - tip.offsetWidth - 8, e.clientX + 14)}px`;
    tip.style.top = `${Math.min(innerHeight - tip.offsetHeight - 8, e.clientY + 14)}px`;
  }

  // ---------------------------------------------------------------- fingers, mouse, wheel, keys

  const down = new Map();          // pointer id -> its place
  let moved = 0;
  const local = (e) => { const r = canvas.getBoundingClientRect(); return { x: e.clientX - r.left, y: e.clientY - r.top }; };
  const middle = () => {
    const [a, b] = [...down.values()];
    return b ? { x: (a.x + b.x) / 2, y: (a.y + b.y) / 2, d: Math.hypot(a.x - b.x, a.y - b.y) } : { ...a, d: 0 };
  };

  canvas.addEventListener('pointerdown', (e) => {
    if (!down.size) moved = 0;
    down.set(e.pointerId, local(e));
    canvas.setPointerCapture(e.pointerId);
    cancelAnimationFrame(gliding);
    active = true;
  });
  canvas.addEventListener('pointermove', (e) => {
    if (!down.has(e.pointerId)) { if (e.pointerType === 'mouse') hover(e); return; }
    const before = middle();
    down.set(e.pointerId, local(e));
    const now = middle();
    moved += Math.abs(now.x - before.x) + Math.abs(now.y - before.y) + Math.abs(now.d - before.d);
    if (e.pointerType === 'touch' && down.size < 2 && !box.classList.contains('full')) return;  // one finger scrolls the page
    if (moved < 4) return;
    tip.hidden = true;
    Object.assign(view, clamp({ k: view.k, x: view.x + now.x - before.x, y: view.y + now.y - before.y }));
    if (before.d && now.d) zoomAt(now.d / before.d, now.x, now.y); else { pick.hidden = true; draw(); }
  });
  const up = (e) => {
    const at = down.get(e.pointerId);
    down.delete(e.pointerId);
    if (e.type === 'pointerup' && at && !down.size && moved < 8) tapAt(at.x, at.y);
  };
  canvas.addEventListener('pointerup', up);
  canvas.addEventListener('pointercancel', up);
  canvas.addEventListener('pointerleave', (e) => { tip.hidden = true; if (e.pointerType === 'mouse' && !down.size) active = false; });
  canvas.addEventListener('touchstart', (e) => { if (e.touches.length > 1) e.preventDefault(); }, { passive: false });
  canvas.addEventListener('wheel', (e) => {
    if (!e.ctrlKey && !active && !box.classList.contains('full')) return;
    e.preventDefault();
    const at = local(e);
    zoomAt(Math.exp(-Math.max(-60, Math.min(60, e.deltaY)) * (e.ctrlKey ? .012 : .004)), at.x, at.y);
  }, { passive: false });
  canvas.addEventListener('dblclick', (e) => { const at = local(e); zoomAt(1.8, at.x, at.y); });
  canvas.addEventListener('keydown', (e) => {
    const step = { ArrowLeft: [60, 0], ArrowRight: [-60, 0], ArrowUp: [0, 60], ArrowDown: [0, -60] }[e.key];
    if (step) { e.preventDefault(); Object.assign(view, clamp({ k: view.k, x: view.x + step[0], y: view.y + step[1] })); draw(); }
    if (e.key === '+' || e.key === '=') zoomBy(1.6);
    if (e.key === '-') zoomBy(1 / 1.6);
  });
  document.addEventListener('keydown', (e) => {
    if (e.key === 'Escape' && box.classList.contains('full') && $('mk-drawer')?.hidden !== false) setFull(false);
  });

  // ---------------------------------------------------------------- its place on the page

  function measure() {
    const w = box.clientWidth, hgt = box.clientHeight, dpr = Math.min(3, devicePixelRatio || 1);
    if (!w || (w === size.w && hgt === size.h && dpr === size.dpr)) return;
    const whole = !size.w || Math.abs(view.k - fitted) < fitted * .02, cx = (size.w / 2 - view.x) / view.k, cy = (size.h / 2 - view.y) / view.k;
    size = { w, h: hgt, dpr };
    canvas.width = beat.width = Math.round(w * dpr);
    canvas.height = beat.height = Math.round(hgt * dpr);
    const all = fitAll();
    Object.assign(view, whole ? all : { k: view.k, x: w / 2 - cx * view.k, y: hgt / 2 - cy * view.k });
    paint();
  }
  new ResizeObserver(measure).observe(box);

  return {
    el: box,
    setBase,
    focus,
    /** @param {any[]} list the firms that fit the filters */
    show(list) {
      firms = list.filter((f) => f.x != null);
      byKind = new Map(RANK.map((k) => [k, firms.filter((f) => f.segment === k)]));
      none.hidden = firms.length > 0;
      pick.hidden = true;
      canvas.setAttribute('aria-label', `Map of ${num(firms.length)} firms. The list below holds the same firms.`);
      draw();
    },
    /** Rings one firm: the one whose card is open. @param {string} id */
    ring(id) { hot = id; draw(); },
  };
}
