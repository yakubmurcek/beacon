// The city map on /market: a mark per firm on the city's own river, borders and roads. No map service and no script from
// elsewhere: the base is GeoJSON from the hub.
//
// Two layers keep it smooth with twenty thousand firms. The sheet holds the ground and the crowd (everyone but the firms to
// go to or look at first), is drawn once a little larger than the screen, and only slides while the map moves. The few firms
// that matter and the district names are drawn on it in every frame, always crisp.
// From afar the crowd is a glow like a city's lights; closer, once its marks have room, it comes apart into them.
//
// One finger scrolls the page and two move the map; opened to the full screen, one finger moves it. The wheel zooms with
// ctrl (a trackpad pinch), after a click into the map, or on the full screen, so the page never gets stuck on it.
import { $, h, num } from './shared.js';
import { ic, KINDS, kindOf, mark, RANK } from './market-parts.js';

const WORLD = 1000;                // the city's width in drawing units
const MAX = 60;                    // deepest zoom against the whole city
const CLOSE = 5;                   // how near the map goes to an open firm, against the whole city
const TAP = 14;                    // how far from a pin a tap still counts, px
const SAME = 3;                    // pins this close share one spot, px
const SPARE = 160;                 // how far the sheet reaches past the screen, px
const CELL = 2;                    // the glow's grain, in drawing units
const TARGETS = ['look', 'first'];  // the firms the page is about; the rest is the crowd
const CROWD = RANK.filter((k) => !TARGETS.includes(k));
const TERRACES = [110, 70, 38, 15];  // steps of light around the city, in drawing units
const NUDGES = [0, 12, 20, 28, 38, 50, 64].flatMap((d) => (d ? [90, 270, 0, 180, 45, 135, 225, 315] : [0])   // where a name may move to, px
  .map((a) => [d * 1.3 * Math.cos(a * Math.PI / 180), d * Math.sin(a * Math.PI / 180)]));

/** Three box blurs, close enough to a soft round one. @param {Float32Array<ArrayBuffer>} from */
function blur(from, w, hgt, r) {
  let a = from, b = new Float32Array(from.length);
  const pass = (lines, length, step, next) => {
    for (let l = 0; l < lines; l++) {
      let sum = 0;
      const at = l * next;
      for (let i = -r; i < length; i++) {
        if (i + r < length) sum += a[at + (i + r) * step];
        if (i - r - 1 >= 0) sum -= a[at + (i - r - 1) * step];
        if (i >= 0) b[at + i * step] = sum / (2 * r + 1);
      }
    }
    [a, b] = [b, a === from ? new Float32Array(from.length) : a];
  };
  for (let n = 0; n < 3; n++) { pass(hgt, w, 1, w); pass(w, hgt, w, 1); }
  return a;
}

/** How far the crowd has come apart into its marks: 0 = all glow, 1 = every firm on its own. The fewer there are, the
 * sooner; a crowd he filtered to is what he came for, so it always shows.
 * @param {number} k the zoom  @param {number} fitted the zoom of the whole city  @param {number} crowd how many firms  @param {boolean} targets firms to write to are on the map too */
export function crowdApart(k, fitted, crowd, targets) {
  if (!targets) return 1;
  const from = Math.max(.9, fitted * 1.4) * Math.sqrt(crowd / 18000);
  return Math.max(0, Math.min(1, Math.log2(k / Math.max(1e-6, from)) / 2.2));
}
/** The places on the screen of the firms that are on it, or up to `past` pixels off its edge.
 * @param {{ x: number, y: number }[]} firms @param {{ k: number, x: number, y: number }} view @param {{ w: number, h: number }} size @param {number} past */
export const onScreen = (firms, view, size, past) => firms.map((f) => [f.x * view.k + view.x, f.y * view.k + view.y])
  .filter(([x, y]) => x > -past && y > -past && x < size.w + past && y < size.h + past);

/** @param {{ onFirm: (id: string) => void, nicheName: (id: string) => string, onDistrict?: (name: string) => void }} opts */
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
  /** @type {any[]} */ let everyone = [];                  // the open card's firm shows even when the filters leave it out
  /** @type {Set<string>} */ let districts = new Set();      // the map may name some no firm is filed under
  /** @type {Map<string, any[]>} */ let byKind = new Map();
  /** @type {{ x: number, y: number, name: string, size: number, wide: number, to: number[] | null }[]} */ let labels = [];
  /** @type {Record<string, Path2D>} */ let paths = {};
  let outlined = false;
  /** @type {(lon: number, lat: number) => [number, number]} */ let project = (lon, lat) => [lon, lat];
  let world = { x0: 0, y0: 0, x1: WORLD, y1: WORLD };
  const view = { k: 1, x: 0, y: 0 };                      // screen = world * k + (x, y)
  let size = { w: 0, h: 0, dpr: 1 }, fitted = 1, frame = 0, active = false, hot = '', named = '';
  /** @type {any} */ let colors = null;
  const sprites = new Map();
  /** The ground and the crowd as last drawn, and the view they were drawn for. @type {{ k: number, x: number, y: number } | null} */ let laid = null;
  const sheet = document.createElement('canvas'), low = /** @type {CanvasRenderingContext2D} */ (sheet.getContext('2d'));
  /** @type {HTMLCanvasElement | null} */ let glow = null;
  /** @type {any} */ let settling;

  // ---------------------------------------------------------------- the base

  /** @param {any} base GeoJSON with a bbox  @param {any[]} all every firm */
  function setBase(base, all) {
    const at = all.filter((f) => f.lat && f.lon), lons = at.map((f) => f.lon).sort((a, b) => a - b), lats = at.map((f) => f.lat).sort((a, b) => a - b);
    const cut = (list, p) => list[Math.round((list.length - 1) * p)] ?? 0;
    const [w, s, e, n] = base?.bbox || [cut(lons, .01), cut(lats, .01), cut(lons, .99), cut(lats, .99)];
    const squash = Math.cos(((s + n) / 2) * Math.PI / 180), unit = WORLD / Math.max(1e-6, (e - w) * squash);
    project = (lon, lat) => [(lon - w) * squash * unit, (n - lat) * unit];
    world = { x0: 0, y0: 0, x1: WORLD, y1: Math.max(1, (n - s) * unit) };
    paths = { city: new Path2D(), district: new Path2D(), river: new Path2D(), road: new Path2D(), main: new Path2D() };
    labels = [];
    laid = glow = null;
    outlined = (base?.features || []).some((f) => f.properties.kind === 'city');
    for (const f of base?.features || []) addShape(f);
    for (const f of at) [f.x, f.y] = project(f.lon, f.lat);
    everyone = at;
    districts = new Set(at.map((f) => f.district));
    if (base?.credit) {
      credit.textContent = base.credit;
      if (base.credit_url) credit.setAttribute('href', base.credit_url);
      credit.hidden = false;
    }
    fitAll();
    settle();
  }

  function addShape({ properties: p, geometry: g }) {
    if (p.kind === 'label') {
      const [x, y] = project(g.coordinates[0], g.coordinates[1]);
      labels.push({ x, y, name: p.name, size: p.size || 0, wide: 0, to: null });
      return;
    }
    const path = paths[p.level === 'motorway' || p.level === 'trunk' ? 'main' : p.kind];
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
    return { ...own, land: at('--panel-2'), edge: at('--quiet'), light: at('--violet'), border: at('--dim'), road: at('--line-strong'), river: at('--q2'), bank: at('--q3'),
      text: at('--muted'), bg: at('--bg'), ring: at('--text'), dim: at('--dim'), quiet: at('--quiet') };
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
    const { shape, r } = kindOf(kind), radius = r * grow, half = Math.ceil(radius * (kind === 'first' ? 2.8 : 1.2) + 3);
    const c = document.createElement('canvas'), p = /** @type {CanvasRenderingContext2D} */ (c.getContext('2d'));
    c.width = c.height = 2 * half * size.dpr;
    p.scale(size.dpr, size.dpr);
    p.translate(half, half);
    p.beginPath();
    shapes[shape](p, radius);
    p.strokeStyle = colors.bg;                            // a ring of the page's colour keeps crossing pins apart
    const hollow = shape === 'ring' || shape === 'gem';
    if (hollow) { p.fillStyle = colors.bg; p.fill(); }      // nothing shines through its middle
    const rim = Math.min(2.4, radius * .8);
    p.lineWidth = hollow ? radius * .6 + rim : rim;
    if (kind === 'first') { p.shadowColor = colors.first; p.shadowBlur = radius * 1.6 * size.dpr; }   // the one mark that shines
    p.stroke();
    p.shadowBlur = 0;
    if (hollow) { p.strokeStyle = colors[kind]; p.lineWidth = Math.max(1.2, radius * .5); p.stroke(); } else { p.fillStyle = colors[kind]; p.fill(); }
    const made = { c, half };
    sprites.set(key, made);
    return made;
  }

  const zoom = () => view.k / fitted;
  /** Pins grow slowly while the city grows fast. */
  const growth = () => Math.round((Math.max(.7, Math.min(1, size.w / 900)) + Math.log2(Math.max(1, zoom())) * .22) * 10) / 10;

  // The sheet: the ground, then the crowd on it.

  function drawGround() {
    const { dpr } = size, all = (c) => c.setTransform(view.k * dpr, 0, 0, view.k * dpr, (view.x + SPARE) * dpr, (view.y + SPARE) * dpr);
    const line = (path, color, px, alpha = 1) => { low.globalAlpha = alpha; low.strokeStyle = color; low.lineWidth = px / view.k; low.stroke(path); };
    const water = (alpha) => {
      line(paths.river, colors.bank, 3.4, alpha * .8);
      low.globalAlpha = alpha;
      low.fillStyle = colors.river;
      low.fill(paths.river, 'evenodd');
      line(paths.river, colors.river, 1.8, alpha);
    };
    const roads = (alpha) => { line(paths.road, colors.road, .5 + growth() * .4, alpha * .8); line(paths.main, colors.road, 1.2 + growth() * .9, alpha); };
    all(low);
    low.lineJoin = low.lineCap = 'round';
    for (const far of TERRACES) line(paths.city, colors.light, 2 * far * view.k, .028);
    water(.5);
    roads(.5);
    low.save();
    low.globalAlpha = 1;
    low.fillStyle = colors.land;
    low.fill(paths.city);
    if (outlined) low.clip(paths.city);                 // no outline yet: an empty clip would hide the crowd
    for (const px of [26, 14, 6]) line(paths.city, colors.light, px, .05);       // light caught on the inside of the edge
    low.setLineDash([2.5 / view.k, 3.5 / view.k]);
    line(paths.district, colors.border, 1, .75);
    low.setLineDash([]);
    roads(1);
    drawGlow();
    all(low);
    water(1);
    low.restore();
    line(paths.city, colors.edge, 1.3, .9);
  }

  const crowdSize = () => CROWD.reduce((n, k) => n + (byKind.get(k)?.length || 0), 0);
  const apart = () => crowdApart(view.k, fitted, crowdSize(), TARGETS.some((k) => byKind.get(k)?.length));

  /** Where the crowd is dense, as light: once per filter, in the city's own units. */
  function makeGlow() {
    const w = Math.ceil(world.x1 / CELL), hgt = Math.ceil(world.y1 / CELL), count = new Float32Array(w * hgt), kinds = CROWD.filter((k) => byKind.get(k)?.length);
    for (const kind of kinds) for (const f of byKind.get(kind) || []) {
      const x = Math.floor(f.x / CELL), y = Math.floor(f.y / CELL);
      if (x >= 0 && y >= 0 && x < w && y < hgt) count[y * w + x] += 1;
    }
    for (let i = 0; i < count.length; i++) count[i] = Math.log1p(count[i]);         // one address with a hundred firms is not a sun
    const wide = blur(count, w, hgt, 6), fine = blur(count, w, hgt, 1), light = wide.map((v, i) => v * .6 + fine[i] * .4);
    const top = Math.max(.12, [...light].filter((v) => v > .002).sort((a, b) => a - b).at(-Math.ceil(light.length * .004)) || 0);
    const own = kinds.length === 1 && !['unknown', 'skip'].includes(kinds[0]) ? colors[kinds[0]] : '', tones = own ? [own, own, own] : [colors.dim, colors.light, colors.text];
    const c = document.createElement('canvas'), p = /** @type {CanvasRenderingContext2D} */ (c.getContext('2d'));
    c.width = 256; c.height = 1;
    const ramp = p.createLinearGradient(0, 0, 256, 0);
    tones.forEach((tone, i) => { ramp.addColorStop([0, .5, 1][i], tone); });
    p.fillStyle = ramp;
    p.fillRect(0, 0, 256, 1);
    const tone = p.getImageData(0, 0, 256, 1).data;
    c.width = w; c.height = hgt;
    const out = p.createImageData(w, hgt);
    light.forEach((v, i) => {
      const t = Math.min(1, v / top) ** .62, at = Math.round(t * 255) * 4;
      out.data.set([tone[at], tone[at + 1], tone[at + 2], t * 185], i * 4);
    });
    p.putImageData(out, 0, 0);
    return c;
  }

  function drawGlow() {
    const { dpr } = size;
    glow ||= makeGlow();
    low.setTransform(dpr, 0, 0, dpr, SPARE * dpr, SPARE * dpr);
    low.globalAlpha = 1 - apart() * .8;
    low.imageSmoothingQuality = 'high';
    low.drawImage(glow, view.x, view.y, glow.width * CELL * view.k, glow.height * CELL * view.k);
  }

  function drawCrowd() {
    const { dpr } = size, marks = apart(), grow = Math.round(growth() * (.5 + marks * .5) * 10) / 10;   // they grow out of the light
    low.setTransform(dpr, 0, 0, dpr, SPARE * dpr, SPARE * dpr);
    low.globalAlpha = Math.min(1, marks * 2);
    if (marks) for (const kind of CROWD) {                  // what matters most is drawn last, on top
      const { shape, r, rim } = kindOf(kind), at = visible(kind, SPARE);
      if (rim) drawStamps(low, at, sprite(kind, grow)); else drawDots(at, kind, r * grow, shape === 'square' || r * grow < 2);
    }
    low.globalAlpha = 1;
  }
  function drawStamps(c, at, { c: stamp, half }) {
    for (const [x, y] of at) c.drawImage(stamp, x - half, y - half, 2 * half, 2 * half);
  }
  function drawDots(at, kind, r, square) {
    low.fillStyle = colors[kind];
    low.beginPath();
    for (const [x, y] of at) {
      if (square) low.rect(x - r, y - r, 2 * r, 2 * r); else { low.moveTo(x + r, y); low.arc(x, y, r, 0, 7); }
    }
    low.fill();
  }

  /** The firms of a kind that are on the screen now (or `past` its edge), with their place on it. */
  const visible = (kind, past = 24) => onScreen(byKind.get(kind) || [], view, size, past);

  function lay() {
    clearTimeout(settling);
    const w = Math.round((size.w + 2 * SPARE) * size.dpr), hgt = Math.round((size.h + 2 * SPARE) * size.dpr);
    if (sheet.width !== w || sheet.height !== hgt) { sheet.width = w; sheet.height = hgt; }
    low.setTransform(1, 0, 0, 1, 0, 0);
    low.clearRect(0, 0, w, hgt);
    drawGround();
    drawCrowd();
    placeLabels();
    laid = { ...view };
  }

  /** Puts the sheet under the screen. While he zooms it is stretched a little and drawn anew when he stops. */
  function slide() {
    const by = laid ? view.k / laid.k : 0;
    let x = 0, y = 0;
    if (laid) { x = view.x - (laid.x + SPARE) * by; y = view.y - (laid.y + SPARE) * by; }
    const covers = x <= 0 && y <= 0 && x + (size.w + 2 * SPARE) * by >= size.w && y + (size.h + 2 * SPARE) * by >= size.h;
    if (!laid || !covers || by > 1.4 || by < .7) { lay(); x = y = -SPARE; } else if (Math.abs(by - 1) > 1e-6) {
      clearTimeout(settling);
      settling = setTimeout(() => { laid = null; draw(); }, 120);
    }
    const now = laid && laid.k === view.k ? 1 : by;
    ctx.drawImage(sheet, x, y, (size.w + 2 * SPARE) * now, (size.h + 2 * SPARE) * now);
  }

  // The names of the districts keep clear of the firms that matter and of each other; one with no room waits for a closer look.

  const LETTERS = '500 11px Inter, sans-serif';
  function placeLabels() {
    ctx.font = LETTERS;
    const grow = growth(), at = (o) => [o.x * view.k, o.y * view.k];
    const pins = TARGETS.flatMap((k) => (byKind.get(k) || []).map((f) => [...at(f), kindOf(k).r * grow + 3]));
    /** @type {number[][]} */ const taken = [];
    for (const l of [...labels].sort((a, b) => b.size - a.size)) {
      l.wide ||= ctx.measureText(l.name).width / 2;
      const [x, y] = at(l), w = l.wide + 2, others = labels.filter((o) => o !== l).map(at);
      const near = 12 + 60 * view.k, free = ([dx, dy]) => Math.hypot(dx, dy) < near && pins.every(([px, py, r]) => Math.abs(px - x - dx) > w + r || Math.abs(py - y - dy) > 6 + r)
        && taken.every(([tx, ty, tw]) => Math.abs(tx - x - dx) > w + tw + 6 || Math.abs(ty - y - dy) > 18)
        && others.every(([ox, oy]) => Math.hypot(ox - x - dx, oy - y - dy) > Math.hypot(dx, dy));   // still nearest to its own district
      l.to = (l.to ? [l.to, ...NUDGES] : NUDGES).find(free) || null;
      if (l.to) taken.push([x + l.to[0], y + l.to[1], w]);
    }
  }

  function drawLabels() {
    ctx.font = LETTERS;
    ctx.textAlign = 'center';
    ctx.textBaseline = 'middle';
    ctx.lineJoin = 'round';
    ctx.lineWidth = 4;
    ctx.strokeStyle = colors.land;
    for (const l of labels) {
      if (!l.to) continue;
      const x = l.x * view.k + view.x + l.to[0], y = l.y * view.k + view.y + l.to[1];
      if (x < -60 || y < -20 || x > size.w + 60 || y > size.h + 20) continue;
      ctx.globalAlpha = .85;
      ctx.strokeText(l.name, x, y);
      ctx.globalAlpha = 1;
      ctx.fillStyle = l.name === named ? colors.ring : colors.text;
      ctx.fillText(l.name, x, y);
    }
  }

  function paint() {
    cancelAnimationFrame(frame);
    frame = 0;
    if (!size.w || !paths.river) return;
    colors ||= palette();
    ctx.setTransform(size.dpr, 0, 0, size.dpr, 0, 0);
    ctx.clearRect(0, 0, size.w, size.h);
    slide();
    drawLabels();
    for (const kind of TARGETS) drawStamps(ctx, visible(kind), sprite(kind, growth()));
    drawHot();
  }

  /** The firm whose card is open, with its own mark: from afar its neighbours may still be a glow. */
  function drawHot() {
    const f = hot && everyone.find((x) => x.id === hot);
    if (!f) return;
    const x = f.x * view.k + view.x, y = f.y * view.k + view.y, grow = Math.max(1, growth());
    if (kindOf(f.segment).rim) drawStamps(ctx, [[x, y]], sprite(f.segment, grow));
    ctx.beginPath();
    ctx.arc(x, y, 9 + 4 * grow, 0, 7);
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
    over.lineWidth = 1.2;
    const grow = growth();
    visible('first').forEach(([x, y], i) => {
      const t = ((now / 4800 + i * .37) % 1) * 2.6;
      if (t > 1) return;
      over.globalAlpha = (1 - t) ** 2 * .6;
      over.beginPath();
      over.arc(x, y, (7 + 11 * (1 - (1 - t) ** 2)) * grow, 0, 7);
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
  function zoomBy(by, cx = size.w / 2, cy = size.h / 2) {
    const k = Math.max(fitted * .9, Math.min(fitted * MAX, view.k * by)), f = k / view.k;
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

  /** Where these firms are. The few far-off ones do not stretch the view. */
  function around(list) {
    const at = list.filter((f) => f.x != null);
    if (at.length < 2) return fitAll();
    const cut = (key, p) => at.map((f) => f[key]).sort((a, b) => a - b)[Math.round((at.length - 1) * p)];
    return fit({ x0: cut('x', .03), x1: cut('x', .97), y0: cut('y', .03), y1: cut('y', .97) }, 14);
  }
  /** Moves to a district he picked. */
  function focus(list) {
    aim = list;
    if (size.w) glide(around(list));
  }
  /** The open firm in the middle of what its panel leaves free, close enough to see its street. */
  function facing() {
    const f = hot && everyone.find((x) => x.id === hot);
    if (!f) return null;
    const k = Math.max(view.k, fitted * CLOSE), room = size.w;
    return clamp({ k, x: room / 2 - f.x * k, y: size.h / 2 - f.y * k });
  }
  /** Straight to where the map should be: it just got its size or its base. */
  function settle() {
    if (!size.w) return;
    cancelAnimationFrame(gliding);
    Object.assign(view, facing() || around(aim));
    draw();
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
    const crowd = apart() > .3;                            // a firm still in the glow can't be meant
    for (const f of firms) {
      if (!crowd && !TARGETS.includes(f.segment)) continue;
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

  /** A tap into the lights goes in, to where they are firms. */
  const inGlow = (px, py) => apart() <= .3 && firms.some((f) => Math.hypot(f.x * view.k + view.x - px, f.y * view.k + view.y - py) < TAP);

  /** The district whose name is under a point. */
  function nameAt(px, py) {
    if (!opts.onDistrict) return '';
    return labels.find((l) => l.to && districts.has(l.name) && Math.abs(l.x * view.k + view.x + l.to[0] - px) < l.wide + 6 && Math.abs(l.y * view.k + view.y + l.to[1] - py) < 12)?.name || '';
  }

  function tapAt(px, py) {
    tip.hidden = true;
    const hits = under(px, py, TAP);
    if (hits.length < 2) {
      pick.hidden = true;
      const name = nameAt(px, py);
      if (hits[0]) opts.onFirm(hits[0].id); else if (name) opts.onDistrict?.(name); else if (inGlow(px, py)) zoomBy(3, px, py);
      return;
    }
    pick.replaceChildren(h('b', null, `${num(hits.length)} firms at this spot`), h('div', null, hits.slice(0, 30).map((f) =>
      h('button', { type: 'button', onclick: () => opts.onFirm(f.id) }, mark(f.segment), h('span', null, f.name), h('small', null, opts.nicheName(f.niche))))));
    pick.hidden = false;
    pick.style.left = `${Math.max(8, Math.min(size.w - pick.offsetWidth - 8, px + 12))}px`;
    pick.style.top = `${Math.max(8, Math.min(size.h - pick.offsetHeight - 8, py + 12))}px`;
  }

  function hover(e) {
    const r = canvas.getBoundingClientRect(), f = under(e.clientX - r.left, e.clientY - r.top, 8)[0], name = f ? '' : nameAt(e.clientX - r.left, e.clientY - r.top);
    canvas.style.cursor = f || name ? 'pointer' : '';
    if (name !== named) { named = name; draw(); }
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
    const first = !size.w, whole = first || Math.abs(view.k - fitted) < fitted * .02, cx = (size.w / 2 - view.x) / view.k, cy = (size.h / 2 - view.y) / view.k;
    size = { w, h: hgt, dpr };
    canvas.width = beat.width = Math.round(w * dpr);
    canvas.height = beat.height = Math.round(hgt * dpr);
    laid = null;
    const all = fitAll();
    Object.assign(view, whole ? all : { k: view.k, x: w / 2 - cx * view.k, y: hgt / 2 - cy * view.k });
    if (first) settle();                                  // it may have been asked to go somewhere while hidden
    paint();
  }
  new ResizeObserver(measure).observe(box);

  return {
    el: box,
    /** Back from the full screen, before the page shows something else. */
    leave: () => { if (box.classList.contains('full')) setFull(false); },
    setBase,
    focus,
    /** @param {any[]} list the firms that fit the filters */
    show(list) {
      firms = list.filter((f) => f.x != null);
      laid = glow = null;
      byKind = new Map(RANK.map((k) => [k, firms.filter((f) => f.segment === k)]));
      none.hidden = firms.length > 0;
      pick.hidden = true;
      canvas.setAttribute('aria-label', `Map of ${num(firms.length)} firms. The list of firms beside it holds the same ones.`);
      draw();
    },
    /** Rings one firm, the one whose card is open, and glides to it; '' takes the ring off and stays put.
     * @param {string} id */
    ring(id) {
      hot = id;
      const to = size.w ? facing() : null;
      if (to) glide(to); else draw();
    },
  };
}
