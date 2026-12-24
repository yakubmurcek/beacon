"""The pill that says a decision came in (web/hub.js) sits on every page, also one shared on a call: it says how many,
never what is asked."""
import json
import os
import subprocess
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

# hub.js's first block run with a page of stubs; prints what the pill shows and where each tap leads, per answer.
JS = """
import { readFileSync } from 'node:fs';
const [path, rounds] = process.argv.slice(1);
const el = () => ({ dataset: {}, kids: [], attrs: {}, classList: { add() {}, remove() {} },
  setAttribute(k, v) { this.attrs[k] = v; }, append(...k) { this.kids.push(...k); }, addEventListener() {},
  remove() { page.kids = page.kids.filter((k) => k !== this); } });
const page = el(), badge = el(), kept = { 'hub.decisionsSeen': '1' }, out = [];
const all = (n) => JSON.stringify(n, (k, v) => (typeof v === 'function' ? undefined : v));
globalThis.window = {};
globalThis.setInterval = () => 0;
globalThis.addEventListener = (name, fn) => { if (name === 'load') fn(); };  // a page that is already loaded
globalThis.location = { pathname: '/journey' };
globalThis.localStorage = { getItem: (k) => kept[k] ?? null, setItem: (k, v) => { kept[k] = v; } };
globalThis.document = { hidden: false, body: page, createElement: el, getElementById: () => badge, addEventListener() {} };
const src = readFileSync(path, 'utf8');
const code = src.slice(0, src.indexOf('})();') + 5);
for (const questions of JSON.parse(rounds)) {
  globalThis.fetch = async () => ({ ok: true, json: async () => ({ questions }) });
  if (window.hubRefreshBadge) window.hubRefreshBadge(); else new Function(code)();
  await new Promise((r) => setTimeout(r, 5));
  const pill = page.kids[0];
  out.push({ all: all(page), text: pill?.kids[0].kids[0].textContent, href: pill?.kids[0].href });
}
console.log(JSON.stringify(out));
"""


class NewDecisionPillTest(unittest.TestCase):
    def test_it_counts_and_never_says_what_is_asked(self):
        def q(i):
            return {'id': i, 'question': f'Send the offer to client {i}?', 'title': 'Client offer'}
        rounds = [[q(1)], [q(1), q(2)], [q(3)], [q(3), q(4)]]
        got = subprocess.run(['node', '--no-warnings', '--input-type=module', '-e', JS, os.path.join(ROOT, 'web', 'hub.js'),
                              json.dumps(rounds)], capture_output=True, text=True, timeout=30, check=False)
        self.assertEqual(got.returncode, 0, got.stderr)
        out = json.loads(got.stdout)
        self.assertEqual([(o.get('text'), o.get('href')) for o in out], [
            (None, None), ('1 new decision', '/decisions?new=2'), ('1 new decision', '/decisions?new=3'),
            ('2 new decisions', '/decisions?new=4')])
        for o in out:
            self.assertNotIn('client', o['all'].lower())


if __name__ == '__main__':
    unittest.main()
