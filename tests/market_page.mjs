// A page of a few lines for tests/test_market_js.py: just enough of a browser for the scripts of /market.
class Node {}
class El extends Node {
  constructor(tag) { super(); Object.assign(this, { tag, kids: [], attrs: {}, on: {}, dataset: {}, hidden: false, inert: false, scrollTop: 0,
    offsetTop: 0, offsetHeight: 40, clientHeight: 400, scrollHeight: 400, isConnected: true }); this.style = { setProperty() {} };
    const names = () => new Set((this.attrs.class || '').split(' ').filter(Boolean)), keep = (n) => { this.attrs.class = [...n].join(' '); };
    this.classList = { contains: (c) => names().has(c), add: (c) => keep(names().add(c)), remove: (c) => { const n = names(); n.delete(c); keep(n); },
      toggle: (c, yes) => (yes ? this.classList.add(c) : this.classList.remove(c)) }; }
  setAttribute(k, v) { this.attrs[k] = String(v); if (k.startsWith('data-')) this.dataset[k.slice(5)] = String(v); if (k === 'hidden') this.hidden = true; }
  getAttribute(k) { return this.attrs[k] ?? null; }
  removeAttribute(k) { delete this.attrs[k]; }
  addEventListener(k, f) { this.on[k] = f; }
  append(...k) { this.kids.push(...k); }
  replaceChildren(...k) { this.kids = k; }
  get all() { return this.kids.flatMap((k) => (k instanceof El ? [k, ...k.all] : [])); }
  get text() { return this.kids.map((k) => (k instanceof El ? k.text : String(k))).join(' '); }
  querySelectorAll(q) { return this.all.filter((e) => e.classList.contains(q.replace('.', ''))); }
  querySelector(q) { return this.querySelectorAll(q)[0] || null; }
  contains(e) { return e === this || this.all.includes(e); }
  focus() {} }
global.Node = Node;
global.document = { createElement: (t) => new El(t), createElementNS: (_n, t) => new El(t), documentElement: new El('html'), activeElement: null,
  querySelector: () => null, getElementById: () => null, addEventListener() {} };
global.window = { BEACON: { timezone: 'UTC' } };
global.localStorage = { getItem: () => null, setItem() {}, removeItem() {} };
global.location = { origin: 'http://hub', pathname: '/market', search: '' };
global.addEventListener = () => {}; global.requestAnimationFrame = () => 0;
global.matchMedia = () => ({ matches: false, addEventListener() {} });
global.MutationObserver = global.IntersectionObserver = class { observe() {} };
const calls = [];
global.fetch = (url) => new Promise((ok) => calls.push({ url: String(url), say: (status, data) => ok(new Response(JSON.stringify(data), { status })) }));
const web = (name) => import('file://' + process.argv[1] + '/' + name);
const later = () => new Promise((ok) => setTimeout(ok, 5));
const say = (x) => { console.log(JSON.stringify(x)); process.exit(0); };
