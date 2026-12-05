// Czech, an optional switch next to English (the header's CZ / EN button, hub.js).
// The pages are written in English; with Czech on, the head script on each page loads this file before the body
// parses, and it rewrites the hub's own words as the page draws them. Only whole strings are swapped: a text node or
// a placeholder / title / aria-label that matches an entry exactly, or one of the patterns with numbers in it.
// Data the agents write (task titles, narration, card text) never matches a whole entry, so it stays as written.
// The words live in i18n-cs.js (window.HUB_CS: exact entries and {name} patterns).
(function () {
  const root = document.documentElement;
  root.lang = 'cs';
  const DICT = window.HUB_CS || { exact: {}, patterns: {} };
  const exact = new Map(Object.entries(DICT.exact));
  const rules = new Intl.PluralRules('cs');

  // "{n} tasks open" -> /^(.+?) tasks open$/ ; Czech side "{n|úkol|úkoly|úkolů} otevřeno" picks the plural form
  const esc = (s) => s.replace(/[.*+?^$()|[\]\\]/g, '\\$&');
  const patterns = Object.entries(DICT.patterns).map(([en, cs]) => {
    const names = [];
    // {n}: a number; {w}: one word (a box's or a job's name: "Check {w}" must not take a sentence agents wrote);
    // {m}: one of the deployment's machines (/config.js), so "Fix {x} on {m}" takes a job's name with spaces in it
    // but not a sentence agents wrote ("Fix the alarm on phones"); else any text
    const src = esc(en).replace(/\\?\{(\w+)\\?\}/g, (_, name) => {
      names.push(name);
      return /^n\d?$/.test(name) ? '([\\d.,\\s]*\\d)' : /^[wm]\d?$/.test(name) ? '(\\S+)' : '(.+?)';
    });
    return { re: new RegExp('^' + src + '$'), names, cs, parts: en.includes(' · ') };
  });
  const boxes = () => (window.BEACON && window.BEACON.machines) || [];  // read when needed: /config.js loads after this file
  const NAME = /^[mw]\d?$/;  // holes that hold a name: a box called 'other' is never 'jiné'
  const hole = (name, v) => (NAME.test(name) || boxes().includes(v) ? v : tr(v) ?? v);  // a name stays a name
  function fill(cs, vals) {
    return cs.replace(/\{(\w+)(?:\|([^}]*))?\}/g, (all, name, forms) => {
      const v = vals[name];
      if (v === undefined) return all;
      if (!forms) return hole(name, v);
      const [one, few, many] = forms.split('|');
      const num = Number.parseFloat(String(v).replace(/\s/g, '').replace(/,(?=\d{1,2}$)/, '.').replace(/,/g, ''));  // 1,234 and Czech 1 234 or 1,5
      const cat = Number.isInteger(num) ? rules.select(num) : 'many';
      return v + ' ' + (cat === 'one' ? one : cat === 'few' ? few : many);
    });
  }
  function tr(text) {
    const hit = exact.get(text);
    if (hit !== undefined) return hit;
    // "last seen 3 d ago · key expired 2 d ago" is a run of parts, each swapped on its own: a one-part pattern
    // ("last seen {t} ago") may not swallow the whole run, or its words come out twice ("před před 3 d")
    const run = text.includes(' · ');
    const whole = match(text, run);
    if (whole !== null || !run) return whole;
    const parts = text.split(' · '), out = parts.map((x) => tr(x) ?? x);
    return out.some((x, i) => x !== parts[i]) ? out.join(' · ') : match(text, false);
  }
  function match(text, run) {
    for (const p of patterns) {
      if (run && !p.parts) continue;
      const m = p.re.exec(text);
      if (!m || p.names.some((name, i) => /^m\d?$/.test(name) && !boxes().includes(m[i + 1]))) continue;
      const vals = {};
      p.names.forEach((name, i) => { vals[name] = m[i + 1]; });
      return fill(p.cs, vals);
    }
    return null;
  }
  // has: the layout check asks whether the word list knows a line
  // (in a run of parts, every part with words in it must be known: one swapped part does not cover the others)
  // (and like tr: when no part is known on its own, a one-part pattern may still take the whole run)
  const has = (text) => {
    const run = text.includes(' · ');
    if (exact.has(text) || match(text, run) !== null) return true;
    if (!run) return false;
    const parts = text.split(' · ');
    if (parts.every((x) => !/[A-Za-z]{3}/.test(x) || has(x))) return true;
    return parts.every((x) => (tr(x) ?? x) === x) && match(text, false) !== null;
  };
  window.hubT = Object.assign((text) => tr(text) ?? text, { has });

  const SKIP = 'script,style,textarea,input,code,pre,[contenteditable]';
  // translate="no" covers an element's text and its title, placeholder and label, down to a child saying translate="yes"
  // (HTML's own rule): a box's node on the map is its name, its caption under it is Czech
  const raw = (el) => el.closest('[translate]')?.getAttribute('translate') === 'no';
  const done = new WeakSet();
  function text(node) {
    if (done.has(node)) { done.delete(node); return; }  // our own write coming back as a mutation
    const v = node.nodeValue, t = v.trim();
    if (!t || t.length > 600 || !/[A-Za-z]/.test(t)) return;
    const p = node.parentElement;
    if (!p || p.closest(SKIP) || raw(p)) return;
    const out = tr(t.replace(/\s+/g, ' '));
    if (out === null || out === t) return;
    done.add(node);
    node.nodeValue = v.replace(t, out);
  }
  const ATTRS = ['placeholder', 'title', 'aria-label'];
  function attr(el, a) {
    const v = el.getAttribute(a);
    if (!v || raw(el)) return;
    const out = tr(v.trim().replace(/\s+/g, ' '));  // as for text: two spaces in the page's source are one
    if (out !== null && out !== v) el.setAttribute(a, out);
  }
  const attrs = (el) => { for (const a of ATTRS) attr(el, a); };
  function walk(node) {
    if (node.nodeType === 3) { text(node); return; }
    if (node.nodeType !== 1 || node.matches('script,style')) return;
    attrs(node);
    const it = document.createTreeWalker(node, NodeFilter.SHOW_ELEMENT | NodeFilter.SHOW_TEXT);
    for (let n2 = it.nextNode(); n2; n2 = it.nextNode()) {
      if (n2.nodeType === 3) text(n2); else attrs(n2);
    }
  }
  new MutationObserver((list) => {
    for (const m of list) {
      if (m.type === 'childList') m.addedNodes.forEach(walk);
      else if (m.type === 'characterData') text(m.target);
      else if (m.type === 'attributes') attr(/** @type {Element} */ (m.target), m.attributeName);
    }
  }).observe(root, { childList: true, subtree: true, characterData: true, attributes: true, attributeFilter: ATTRS });
  walk(root);
})();
