"""A page's own script (web/<page>.js) in node, on a small stand-in for the browser: enough elements, attributes and
taps to see what a page draws from one answer of the hub. Not for looks: scripts/layout_check.py draws in Chrome."""
import json
import subprocess
from pathlib import Path

WEB = Path(__file__).resolve().parent.parent / 'web'
BROWSER = r"""
const [web, page, given] = process.argv.slice(1), answers = JSON.parse(given), sent = [];
global.Node = class {};
class El extends Node {
  constructor(tag) { super(); Object.assign(this, { tag, kids: [], attrs: {}, on: {}, dataset: {}, style: {}, value: '',
    hidden: false, clientWidth: 1000, offsetHeight: 40 }); }
  append(...k) { this.kids.push(...k.flat()); } prepend(...k) { this.kids.unshift(...k); }
  replaceChildren(...k) { this.kids = k; } remove() {}
  setAttribute(k, v) { this.attrs[k] = String(v); } getAttribute(k) { return this.attrs[k] ?? null; }
  addEventListener(k, f) { this.on[k] = f; } focus() { document.activeElement = this; }
  scrollIntoView() { sent.push(this.attrs.class || this.attrs.id); }
  getBoundingClientRect() { return new DOMRect(0, 0, 0, 0); }
  get textContent() { return this.text; } set textContent(t) { this.kids = [t]; }
  get text() { return this.kids.map((k) => (k instanceof El ? k.text : k)).join('').trim(); }
  get classList() { const all = (this.attrs.class || '').split(' ');
    return { contains: (c) => all.includes(c), add() {}, remove() {}, toggle() {} }; }
  is(sel) { const name = sel.slice(1);
    return sel[0] === '.' ? this.classList.contains(name) : sel[0] === '#' ? this.attrs.id === name : this.tag === sel; }
  all(sel) { return this.kids.filter((k) => k instanceof El).flatMap((k) => [
    ...(sel.split(',').some((x) => k.is(x)) ? [k] : []), ...k.all(sel)]); }
  querySelectorAll(sel) { return this.all(sel); } querySelector(sel) { return this.all(sel)[0] || null; }
}
global.DOMRect = class { constructor(x, y, width, height) {
  Object.assign(this, { x, y, width, height, left: x, top: y, right: x + width, bottom: y + height }); } };
const view = new El('section'), root = new El('main'), byId = { view, toast: new El('div'), error: new El('p') };
root.append(view);
const kept = {};
global.localStorage = { getItem: (k) => kept[k] ?? null, setItem: (k, v) => { kept[k] = v; },
  removeItem: (k) => { delete kept[k]; } };
global.innerWidth = 1200;
global.location = { origin: 'http://hub', hash: '', pathname: '/', search: '', reload() {} };
global.history = { replaceState() {}, pushState() {} };
global.window = { BEACON: { timezone: 'UTC', owner: { names: [] }, machines: [], project_names: {} },
  addEventListener() {}, setTimeout };
global.document = { documentElement: Object.assign(new El('html'), { dataset: { own: '' } }), body: new El('body'),
  activeElement: null, hidden: false,
  addEventListener() {}, createElement: (t) => new El(t), createElementNS: (_, t) => new El(t),
  querySelector: () => null, querySelectorAll: () => [], getElementById: (id) => byId[id] || root.all('#' + id)[0] || null };
for (const k of ['addEventListener', 'scrollTo']) global[k] = () => {};
global.requestAnimationFrame = () => 0; global.setInterval = () => 0;
global.matchMedia = () => ({ matches: false, addEventListener() {} });
global.MutationObserver = global.ResizeObserver = class { observe() {} disconnect() {} };
global.CSS = { escape: (x) => x };
global.fetch = async (url, o) => { if (o?.body) sent.push(JSON.parse(o.body));
  return new Response(JSON.stringify(answers[new URL(url, 'http://hub').pathname] ?? {}), { status: 200 }); };
const rest = () => new Promise((ok) => setTimeout(ok, 20));
const words = (sel) => view.all(sel).map((e) => e.text);
const tap = async (sel, text = '') => { const e = view.all(sel).find((x) => x.text.includes(text));
  e.on.click({ currentTarget: e, preventDefault() {} }); await rest(); };
const say = (x) => { console.log(JSON.stringify(x)); process.exit(0); };
await import(`file://${web}/${page}.js`); await rest();
"""


def draw(page, answers, js):
    """What `js` says (`say(...)`) after `page` drew `answers` ({path: the hub's answer})."""
    out = subprocess.run(['node', '--no-warnings', '--input-type=module', '-e', BROWSER + js, str(WEB), page,
                          json.dumps(answers)], capture_output=True, text=True, timeout=60, check=False)
    if out.returncode or not out.stdout:
        raise AssertionError(out.stderr[-2000:] or 'the page said nothing')
    return json.loads(out.stdout)
