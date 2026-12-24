// What the Machines page says about a box, in plain words: pure functions of the hub's data (GET /api/machines) and
// the time, so tests/test_machines.py can run them on a made-up view.

const DAY = 86400;
const pct = (used, total) => (total > 0 ? Math.round((used / total) * 100) : 0);
// Go's zero time (year 1) is what tailscale reports for a node that is online right now.
const lastSeen = (ts) => (ts && ts > 0 ? ts : null);

/** 3 min, 5 h, 2 d */
export function span(sec) {
  sec = Math.abs(sec);
  if (sec < 90) return `${Math.max(1, Math.round(sec))} s`;
  if (sec < 3600) return `${Math.round(sec / 60)} min`;
  if (sec < 2 * DAY) return `${Math.round(sec / 3600)} h`;
  return `${Math.round(sec / DAY)} d`;
}

/** The line under a box's name on the map: a state word or a number, never a whole problem (that is in its sheet).
 * @param {any} m a machine of the view  @param {number} now epoch seconds */
export function detail(m, now) {
  const n = (m.problems || []).length;
  if (n && m.online) return n === 1 ? '1 problem' : `${n} problems`;
  if (!m.online) {
    const seen = lastSeen(m.tailscale?.last_seen) || m.seen_at;
    return (m.state === 'asleep' ? 'asleep' : 'offline') + (seen ? ` · ${span(now - seen)}` : '');
  }
  const s = m.stats;
  if (!s) return m.tailscale?.os ? m.tailscale.os : 'online';
  return `RAM ${pct(s.mem_total - s.mem_avail, s.mem_total)}%${s.temp_c != null ? ` · ${s.temp_c}°` : ''}`;
}

/** "1 needs a look", "3 need a look": the map's count, its own phrase per number (Czech has its own forms). */
export const needsWords = (n) => (n === 1 ? '1 needs a look' : `${n} need a look`);

/** How a box reaches the hub, in words: "direct to cloud", "through relay Frankfurt"; null for the hub itself. */
export function routeWords(m, hub) {
  const ts = m.tailscale;
  if (!ts || !ts.online || m.machine === hub) return null;
  return ts.direct ? `direct to ${hub}` : ts.relay ? `through relay ${ts.relay}` : 'through a relay';
}

/** "key expired 3 d ago" / "key expires in 5 d" when its tailnet key ends within `warn` seconds, else null. */
export function keyWords(ts, now, warn) {
  if (!ts || !ts.key_expiry || ts.key_expiry - now >= warn) return null;
  return ts.key_expiry < now ? `key expired ${span(now - ts.key_expiry)} ago` : `key expires in ${span(ts.key_expiry - now)}`;
}

/** "last seen 3 d ago", or "never seen" when tailscale has no time for it. */
export function seenWords(ts, now) {
  const at = lastSeen(ts?.last_seen);
  return at ? `last seen ${span(now - at)} ago` : 'never seen';
}

/** A phone or other device's row: its parts, each one phrase ("online", "relay Frankfurt", "key expired 3 d ago"). */
export function deviceWords(m, now, warn) {
  const ts = m.tailscale || {};
  const how = ts.online ? (ts.direct ? 'direct' : ts.relay ? `relay ${ts.relay}` : null) : null;
  return [ts.online ? 'online' : seenWords(ts, now), how, keyWords(ts, now, warn)].filter(Boolean);
}

/** The words of a version table: OS, Claude, Codex, Tailscale, Python, and the day its collector last updated. */
export function versionRows(v) {
  v = v || {};
  return [['OS', v.os], ['Claude', v.claude?.replace(' (Claude Code)', '')], ['Codex', v.codex?.replace('codex-cli ', '')],
    ['Tailscale', v.tailscale], ['Python', v.python], ['Collector', v.collector]].filter(([, x]) => x);
}

// ---- what a job is for: the Jobs view's groups (tests/test_machines.py runs these on the hub's own job shape)

/** @type {[string, string, (j: any, text: string) => boolean][]} */
export const PURPOSE = [  // first match wins; checked against the live job list so "Other" stays small
  ['always', 'Apps and servers', (j) => j.kind === 'daemon' || j.desc === 'always on' || (j.kind === 'schtask' && j.status === 'running' && !j.next_run)],
  ['chore', 'Cleanup', (j) => /sweep|reaper|archiv|clean|follow-main|organiz|brake|guard/i.test(j.name)],
  ['watch', 'Watchers and alarms', (j, t) => /\b(watch|alarm|alert|check|checks|monitor|health|notify)\b|telegram/i.test(t)],
  ['ai', 'AI agents at work', (j) => !!j.ai],  // the hub sends ai: true for a job that calls a model (page_job)
  ['sync', 'Sync and backups', (j, t) => /sync|backup|snapshot|push|pull|zaloha|copy|corpus|ingest|collect|update/i.test(t)],
  ['other', 'Data and helpers', () => true],
];
/** The group a job of /api/machines goes in. @param {any} j */
export const purpose = (j) => PURPOSE.find(([, , test]) => test(j, `${j.name} ${j.desc || ''}`))[0];

// ---- the Network map's card: an OS logo and a short role, from what the box reports and its settings role

/** The logo a box gets on the map: 'raspberrypi' | 'apple' | 'windows' | 'android' | 'ubuntu' (any other Linux).
 * Read from its role, its OS version and tailscale's OS, in that order; a box with none of them is 'ubuntu'.
 * @param {any} m a machine of the view */
export function osOf(m) {
  const role = String(m.role || '');
  const os = `${(m.versions?.os) || ''} ${(m.tailscale?.os) || ''}`;
  if (/\b(pi|raspberry)\b/i.test(role) || /raspbian|raspberry/i.test(os)) return 'raspberrypi';
  if (/\b(mac(book|mini)?s?|laptop|iphone|ipad|phone|tablet)\b/i.test(role) && !/android/i.test(os)) return 'apple';
  if (/mac ?os|darwin|\bios\b|ipados/i.test(os)) return 'apple';
  if (/windows/i.test(role) || /windows/i.test(os)) return 'windows';
  if (/android/i.test(role) || /android/i.test(os)) return 'android';
  return 'ubuntu';
}

/** The role in two or three words for the map card: "home server: dev, previews" -> "Home server",
 * "VPS: the hub" -> "The hub", "Pi: wall TV (beacon-tv)" -> "Wall TV". @param {any} m */
export function shortRole(m) {
  const role = String(m.role || '').replace(/\s*\([^)]*\)/g, '').trim();
  if (!role) return '';
  const [head, rest] = role.includes(':') ? [role.slice(0, role.indexOf(':')), role.slice(role.indexOf(':') + 1)] : [role, ''];
  const first = (rest.split(',')[0] || '').trim();
  const pick = head.trim().length > 3 && !/^(pi|box|vps|server|pc)$/i.test(head.trim()) ? head.trim() : first || head.trim();
  const words = pick.split(/\s+/).slice(0, 3).map((w) => WORDS[w.toLowerCase()] || w).join(' ');
  return /^i[A-Z]/.test(words) ? words : words.charAt(0).toUpperCase() + words.slice(1);
}

// ---- a job in a few words: its name, what broke, how often it runs (the panel and the Jobs tab show nothing longer)

const WORDS = { ai: 'AI', tv: 'TV', api: 'API', github: 'GitHub', ci: 'CI', ui: 'UI', pc: 'PC', vram: 'VRAM', ram: 'RAM', rgb: 'RGB', mcp: 'MCP', ios: 'iOS', mac: 'Mac', x: 'X' };

/** A job's name in words: its label when it has one, else its unit's own name: "app-store-metrics" -> "App store metrics",
 * "quiet@pause" -> "Quiet · pause", "com.me.mac-backup" -> "Mac backup". @param {any} j */
export function jobName(j) {
  if (j.title) return j.title;
  const [unit, copy] = String(j.name || '').replace(/^com\.[\w-]+\./i, '').split('@');
  const say = (/** @type {string} */ t) => t.replace(/[-_.]+/g, ' ').trim().split(/\s+/).map((w) => WORDS[w.toLowerCase()] || w).join(' ');
  const name = say(unit);
  return name.charAt(0).toUpperCase() + name.slice(1) + (copy ? ` · ${say(copy)}` : '');
}

/** @type {[RegExp, string][]} what a log line means, first match wins */
const REASON = [
  [/no such pool|dataset does not exist|not a mounted|pool missing|not mounted/i, 'Its disk is missing'],
  [/no space left|disk (is )?full/i, 'Disk full'],
  [/\b(HTTP|status|error):? 40[13]\b|unauthori[sz]ed|forbidden|(token|session|login|sign-?in|credential)s? (has |have |is )?expired|not (signed|logged) in|login required/i, 'Sign-in refused'],
  [/browser has been closed|page crashed/i, 'Browser closed early'],
  [/did not start/i, 'Did not start'],
  [/^one run has been going/i, 'Hung'],
  [/container keeps restarting/i, 'Keeps restarting'],
  [/own health check/i, 'Fails its health check'],
  [/no longer running/i, 'Stopped running'],
  [/no longer (scheduled|there)/i, 'Off the schedule'],
  [/timed? ?out|timeout|deadline exceeded/i, 'Took too long'],
  [/refused|unreachable|could not resolve|no route|connection (closed|reset)|network is (down|unreachable)/i, 'No connection'],
  [/actor run did not succeed|\b(HTTP|status|error):? 50[0-4]\b|service unavailable/i, 'Outside service failed'],
  [/failed to download|expected results but/i, 'Download failed'],
  [/still reports|no answer|not answering|did not answer/i, 'No answer'],
  [/(?:\b(?:canaries|check|checks|tests?)\b.*\b(?:red|failed)\b)|(?:\bred$)/i, 'Its checks are red'],
  [/(exit code|ended with error|last result|status) \w+$/i, 'Stopped with an error'],
  [/^[^[\]{}]{0,60}\bfailed\.?$/i, 'One step failed'],
];

/** What broke in two to four plain words; the log line itself is a tap away. A line no rule knows is never dressed up
 * as a reason: it says there is none. @param {any} j a job of /api/machines */
export function reason(j) {
  if (j.plain) return j.plain;
  const why = String(j.why || '').trim();
  if (!why) return 'No reason given';
  const some = why.match(/\b(\d+ of \d+ \p{L}+)\b.*\bnot\b/u);  // "1 of 14 mails … are not in the corpus"
  if (some) return `${some[1]} missing`;
  const said = why.match(/^(\p{Lu}[\p{L} ']{3,60})(,[\p{L} ']+)?\.$/u);  // the hub's own plain sentence, cut at its comma
  return REASON.find(([re]) => re.test(why))?.[1] || said?.[1] || (/^[\p{L} ',]{3,44}$/u.test(why) ? why : 'No clear reason');
}

/** Failing jobs as he counts them: the jobs of one workflow are one, as on the Workflows page; the newest break leads.
 * @param {{j: any, m: string}[]} pairs @returns {{j: any, m: string, all: {j: any, m: string}[]}[]} */
export function byWorkflow(pairs) {
  /** @type {Map<string, {j: any, m: string}[]>} */
  const sets = new Map();
  for (const x of pairs) {
    const key = x.j.flow_title ? `flow ${x.j.flow}` : `job ${x.m} ${x.j.name}`;
    sets.set(key, [...(sets.get(key) || []), x]);
  }
  return [...sets.values()].map((all) => {
    all.sort((a, b) => (b.j.bad_since || 0) - (a.j.bad_since || 0));
    return { ...all[0], all };
  });
}

/** What broke in a line of byWorkflow(): one reason, or each job with its own. @param {{all: {j: any}[]}} x */
export const reasons = (x) => (x.all.length === 1 ? reason(x.all[0].j) : x.all.map(({ j }) => `${jobName(j)}: ${reason(j)}`).join(' · '));

/** "daily", "hourly", "every 15 min", "always on"; '' when nothing says it. @param {any} j */
export function cadence(j) {
  if (j.kind === 'daemon' || j.desc === 'always on') return 'always on';
  const every = String(j.desc || '').match(/^every (\d+) s$/);
  const gap = !every && j.next_run && j.last_run && j.next_run > j.last_run ? j.next_run - j.last_run : 0;
  const sec = every ? Number(every[1]) : gap;
  if (!sec) return '';
  if (Math.abs(sec - DAY) < 1800) return 'daily';  // timers drift a little: 3590 s reads "hourly"
  if (Math.abs(sec - 3600) < 120) return 'hourly';
  if (gap && Math.abs(gap - 7 * DAY) < 1800) return 'weekly';
  // From the last run to the next is the job's rhythm only when it is a whole share of a day: after a run started by
  // hand it is any odd stretch ("every 7 h" for a daily job), and that says nothing.
  if (gap && !(gap < DAY && DAY % (Math.round(gap / 300) * 300) === 0 && Math.abs(gap - Math.round(gap / 300) * 300) < 60)) return '';
  return `every ${sec >= 3300 && sec < 2 * DAY ? `${Math.round(sec / 3600)} h` : span(sec)}`;
}

/** What needs a look on a box beyond its failing jobs and its full disk (each has its own place in the panel), as a
 * short name and a short why: "telegram-alarm is an old copy (missing changes from 557 h ago)" -> "telegram-alarm",
 * "23 d behind". A line no rule knows keeps its own words. @param {any} m @returns {{what: string, why: string, text: string}[]} */
export function otherProblems(m) {
  const bad = (m.jobs || []).map((/** @type {any} */ j) => `${j.name} `);
  const aboutJob = (/** @type {string} */ p) => bad.some((/** @type {string} */ n) => p.startsWith(n))
    && /(keeps failing|failed on its one run|did not run when it should have|is no longer \w+)$/.test(p);
  return (m.problems || []).filter((/** @type {string} */ p) => !aboutJob(p) && !/\b\d{1,3}% full$/.test(p) && !/^(offline|stopped reporting)$/.test(p))
    .map((/** @type {string} */ text) => {
      const at = text.search(/ is (?:an old copy|outdated)/), hours = text.match(/\b(\d{1,6}) h\b/);
      if (at > 0 && hours) return { what: text.slice(0, at), why: `${span(Number(hours[1]) * 3600)} behind`, text };
      const tool = text.match(/^(\S+) ([\d.]+) is outdated \(newest here ([\d.]+)\)/);
      if (tool) return { what: `${tool[1].charAt(0).toUpperCase()}${tool[1].slice(1)} ${tool[2]}`, why: `${tool[3]} is out`, text };
      if (/post no cards/.test(text)) return { what: 'Session cards', why: 'Not arriving', text };
      return { what: text, why: '', text };
    });
}
