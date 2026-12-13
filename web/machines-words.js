// What the Machines page says about a box, in plain words: pure functions of the hub's data (GET /api/machines) and
// the time, so tests/test_i18n.py can run them on a made-up view and check every line has its Czech.
// Each line is one whole phrase ("asleep · 5 h", "1 needs a look"): the Czech switch swaps whole text nodes.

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
    const seen = lastSeen(m.tailscale && m.tailscale.last_seen) || m.seen_at;
    return (m.state === 'asleep' ? 'asleep' : 'offline') + (seen ? ' · ' + span(now - seen) : '');
  }
  const s = m.stats;
  if (!s) return m.tailscale && m.tailscale.os ? m.tailscale.os : 'online';
  return `RAM ${pct(s.mem_total - s.mem_avail, s.mem_total)}%` + (s.temp_c != null ? ` · ${s.temp_c}°` : '');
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
  const at = lastSeen(ts && ts.last_seen);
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
  return [['OS', v.os], ['Claude', v.claude && v.claude.replace(' (Claude Code)', '')], ['Codex', v.codex && v.codex.replace('codex-cli ', '')],
    ['Tailscale', v.tailscale], ['Python', v.python], ['Collector', v.collector]].filter(([, x]) => x);
}

// ---- what a job is for: the Jobs view's groups (tests/test_machines.py runs these on the hub's own job shape)

/** @type {[string, string, (j: any, text: string) => boolean][]} */
export const PURPOSE = [  // first match wins; checked against the live job list so "Other" stays small
  ['always', 'Apps and servers', (j) => j.kind === 'daemon' || j.desc === 'always on' || (j.kind === 'schtask' && j.status === 'running' && !j.next_run)],
  ['chore', 'Cleanup', (j) => /sweep|reaper|archiv|clean|follow-main|organiz|brake|guard/i.test(j.name)],
  ['watch', 'Watchers and alarms', (j, t) => /\b(watch|alarm|alert|check|checks|monitor|health)\b|telegram/i.test(t)],
  ['ai', 'AI agents at work', (j) => !!j.ai],  // the hub sends ai: true for a job that calls a model (page_job)
  ['sync', 'Sync and backups', (j, t) => /sync|backup|snapshot|push|pull|zaloha|copy|corpus|ingest|collect|update/i.test(t)],
  ['other', 'Data and helpers', () => true],
];
/** The group a job of /api/machines goes in. @param {any} j */
export const purpose = (j) => PURPOSE.find(([, , test]) => test(j, `${j.name} ${j.desc || ''}`))[0];

/** How often a job runs, in words: "always on", "daily", "every 5 min". */
export function cadence(j) {
  if (j.kind === 'daemon' || j.desc === 'always on') return 'always on';
  const every = (j.desc || '').match(/^every (\d+) s$/);
  if (every) return often(+every[1]);
  if (j.next_run && j.last_run && j.next_run > j.last_run) return often(j.next_run - j.last_run);
  return '';
}
function often(sec) {  // timers drift a little: 3590 s reads "hourly", not "every 60 min"
  if (Math.abs(sec - DAY) < 1800) return 'daily';
  if (Math.abs(sec - 3600) < 120) return 'hourly';
  if (sec < 90) return 'every minute';
  return `every ${sec >= 3300 && sec < 2 * DAY ? `${Math.round(sec / 3600)} h` : span(sec)}`;
}
