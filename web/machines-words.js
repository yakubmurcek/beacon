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
  if (/\b(mac\w*|laptop|iphone|ipad|phone|tablet)\b/i.test(role) && !/android/i.test(os)) return 'apple';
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
  const words = pick.split(/\s+/).slice(0, 3).join(' ');
  return words.charAt(0).toUpperCase() + words.slice(1);
}
