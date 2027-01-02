// A page check signed in as an agent, and only reading: a door in front of the hub for the length of one run
// (scripts/layout_check.mjs). Without a login the hub answers the pages that are his alone with "unauthorized", and
// the nightly run on live data then called 19 right selectors stale (2026-12-31).
// Why a door and not a header in the browser: the browser would send the token with every request, a map tile's
// server included, and a page under an agent's login could write. Here the token stays in this process, anything but
// a read is refused, and only the run's own browser (its cookie) gets in.
import { execFileSync } from 'node:child_process';
import { randomBytes } from 'node:crypto';
import http from 'node:http';

const COOKIE = 'page-check';

/** The agents' token: the env's, else the vault's (as client/tasks finds it); '' when this box has neither. */
function token() {
  if (process.env.TASKS_TOKEN) return process.env.TASKS_TOKEN;
  const quiet = { encoding: 'utf8', timeout: 20000, stdio: ['ignore', 'pipe', 'ignore'] };
  try {
    return execFileSync('secrets', ['get', 'TASKS_TOKEN'], quiet).trim();  // NOSONAR(S4036): the operator's own key helper, on their PATH
  } catch { return ''; }
}

/** Opens the door to `hub`, a hub on this box: the token is sent nowhere else, whatever address was typed. Returns its address, the cookie that opens it and close(). Throws when the hub knows no such login. */
export async function signedIn(hub, key = token()) {
  const { hostname, port } = new URL(hub);
  if (!['127.0.0.1', 'localhost'].includes(hostname)) throw new Error(`${hub} is not on this box: run the page check where the hub runs`);
  const home = { host: '127.0.0.1', port: Number(port) || 80 };
  const auth = key ? { authorization: `Bearer ${key}` } : {};
  const who = await fetch(`http://${home.host}:${home.port}/api/tasks/auth`, { headers: auth });
  await who.body?.cancel();
  if (!who.ok) {
    throw new Error(`not signed in to ${hub} (${key ? 'the hub refused TASKS_TOKEN' : 'no TASKS_TOKEN in the env or the vault'}):`
      + ' the pages that are his alone would be drawn empty and nothing on them checked');
  }
  const pass = randomBytes(24).toString('hex');
  const agent = new http.Agent({ keepAlive: true });
  const server = http.createServer((req, res) => {
    const no = (code, error) => { req.resume(); res.writeHead(code, { 'content-type': 'application/json' }).end(JSON.stringify({ error })); };
    if (!(req.headers.cookie || '').split('; ').includes(`${COOKIE}=${pass}`)) { no(403, 'only for the page check'); return; }
    if (req.method !== 'GET' && req.method !== 'HEAD') { no(403, 'the page check only reads'); return; }
    const { cookie: _, ...headers } = req.headers;
    const sent = { ...headers, host: `${home.host}:${home.port}`, ...auth };
    // NOSONAR(S5144, S5146, S6109) on the two lines below: passing on is the job. The host and port are fixed above, only the
    // run's own browser gets this far, and what comes back is the hub's own answer, headers and all.
    const up = http.request({ ...home, path: req.url, method: req.method, agent, headers: sent }, (got) => {  // NOSONAR
      res.writeHead(got.statusCode || 502, got.headers);  // NOSONAR
      got.on('error', () => res.destroy());
      got.pipe(res);
    });
    up.on('error', () => { if (res.headersSent) res.destroy(); else no(502, 'the hub did not answer'); });
    res.on('close', () => up.destroy());
    up.end();
  });
  await new Promise((ok, bad) => { server.once('error', bad); server.listen(0, '127.0.0.1', () => ok(null)); });
  const url = `http://127.0.0.1:${server.address().port}`;
  return {
    url,
    cookie: { name: COOKIE, value: pass, url, httpOnly: true, sameSite: 'Strict' },
    close: () => { server.close(); server.closeAllConnections(); agent.destroy(); },
  };
}
