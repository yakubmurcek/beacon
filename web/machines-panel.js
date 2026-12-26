// A machine's detail (the panel over the Network map) and the job rows the Jobs tab shares with it: an icon and a few
// words per line, charts for numbers, nothing folded. A tap on a line swaps the panel to that one thing, with a way back.
// A failing job shows once, in "Needs a look"; the dots under it count only the jobs that run fine.
import { api, dateTime, dayMonth, h, s } from './shared.js';
import { LOGO } from './logos.js';
import { byWorkflow, cadence, jobName, keyWords, osOf, otherProblems, PURPOSE, purpose, reason, reasons, routeWords, seenWords, shortRole, span, versionRows } from './machines-words.js';

const BAD = new Set(['failed', 'overdue', 'gone']);
const KEY_WARN_SEC = 30 * 86400;
const ICON = {
  ram: 'M6 19v-3M10 19v-3M14 19v-3M18 19v-3M8 11V9M16 11V9M12 11V9M2 15h20M2 7a2 2 0 0 1 2-2h16a2 2 0 0 1 2 2v1.1a2 2 0 0 0 0 3.837V17a2 2 0 0 1-2 2H4a2 2 0 0 1-2-2v-5.1a2 2 0 0 0 0-3.837Z',
  disk: 'M22 12H2M5.45 5.11 2 12v6a2 2 0 0 0 2 2h16a2 2 0 0 0 2-2v-6l-3.45-6.89A2 2 0 0 0 16.76 4H7.24a2 2 0 0 0-1.79 1.11zM6 16h.01M10 16h.01',
  chip: 'M6 6h12v12H6zM9 2v4M15 2v4M9 18v4M15 18v4M2 9h4M2 15h4M18 9h4M18 15h4',
  jobs: 'M8 6h13M8 12h13M8 18h13M3 6h.01M3 12h.01M3 18h.01',
  close: 'M6 6l12 12M18 6L6 18',
  back: 'M15 18l-6-6 6-6',
  check: 'M20 6 9 17l-5-5',
  chev: 'M9 18l6-6-6-6',
  heat: 'M14 14.8V4a2 2 0 0 0-4 0v10.8a4 4 0 1 0 4 0Z',
  clock: 'M12 3a9 9 0 1 0 0 18 9 9 0 0 0 0-18ZM12 7v5l3 2',
  load: 'M3 12h4l3 8 4-16 3 8h4',
  link: 'M9 17H7A5 5 0 0 1 7 7h2M15 7h2a5 5 0 0 1 0 10h-2M8 12h8',
  key: 'M15 7a4 4 0 1 1-3.4 6.1L8 16.7V19H5.5v2.5H2v-3l7.9-7.9A4 4 0 0 1 15 7Z',
  copy: 'M9 9h11v11H9zM5 15H4V4h11v1',
  info: 'M12 3a9 9 0 1 0 0 18 9 9 0 0 0 0-18ZM12 11v5M12 8h.01',
  open: 'M14 4h6v6M20 4l-9 9M18 14v6H4V6h6',
  bot: 'M5 9h14v10H5zM12 5v4M12 4h.01M9 14h.01M15 14h.01',
  // the purposes (machines-words.js PURPOSE)
  always: 'M4 4h16v6H4zM4 14h16v6H4zM8 7h.01M8 17h.01',
  chore: 'M12 3l1.8 5.2L19 10l-5.2 1.8L12 17l-1.8-5.2L5 10l5.2-1.8zM19 16v5M16.5 18.5h5',
  watch: 'M2 12s3.6-7 10-7 10 7 10 7-3.6 7-10 7S2 12 2 12ZM12 9a3 3 0 1 0 0 6 3 3 0 0 0 0-6Z',
  ai: 'M5 9h14v10H5zM12 5v4M12 4h.01M9 14h.01M15 14h.01',
  sync: 'M20 11a8 8 0 0 0-14.3-4L3 10M3 4v6h6M4 13a8 8 0 0 0 14.3 4l2.7-3M21 20v-6h-6',
  other: 'M4 20V10M10 20V4M16 20v-7M22 20H2',
  system: 'M12 8a4 4 0 1 0 0 8 4 4 0 0 0 0-8ZM12 2v3M12 19v3M2 12h3M19 12h3M4.9 4.9 7 7M17 17l2.1 2.1M19.1 4.9 17 7M7 17l-2.1 2.1',
};
/** The hub pages a machine serves, found from its own report (hub/routes.py). */
const PAGE_LABEL = { power: 'Power', budget: 'Budget', lighthouse: 'Lighthouse', buildlog: 'Build log' };
/** Outage kinds in plain words (uptime-watch on the box that probes it). */
const OUTAGE_KIND = { unreachable: 'No answer', reboot: 'Rebooted', planned: 'Planned', 'down now': 'Still down' };
/** The state of an agent on a failing job, when the hub sends one (`repair`): one short chip on its line. */
const REPAIR = { looking: ['run', 'Agent on it'], needs_you: ['warn', 'Needs you'], fixed: ['ok', 'Fixed'] };

/** A stroked 24x24 icon. */
export const icon = (d, size = 14, cls = '') => s('svg', { width: size, height: size, viewBox: '0 0 24 24', fill: 'none', stroke: 'currentColor',
  'stroke-width': 2, 'stroke-linecap': 'round', 'stroke-linejoin': 'round', 'aria-hidden': 'true', class: cls || null }, s('path', { d: ICON[d] || d }));
/** A brand mark, filled. */
export const logo = (os, size) => s('svg', { width: size, height: size, viewBox: '0 0 24 24', 'aria-hidden': 'true', class: 'net-logo' },
  s('path', { d: LOGO[os] || LOGO.ubuntu, fill: 'currentColor' }));

const pct = (used, total) => (total > 0 ? Math.round((used / total) * 100) : 0);
export const ramPct = (m) => (m.stats?.mem_total && m.stats.mem_avail != null ? pct(m.stats.mem_total - m.stats.mem_avail, m.stats.mem_total) : null);
// a disk as the hub words it (hub/machines.py plain_disks): its label, and the % and state its alarm reads
const diskP = (d) => d.pct ?? pct(d.size - d.free, d.size);
const disksOf = (m) => m.stats?.disks || [];
/** The fullest disk, by the hub's own % (the one its alarm reads). A USB disk is an archive meant to fill up, so it never
 * stands for the machine (hub/machines.py watched()); it is listed under the others. */
const fullest = (m) => {
  const own = disksOf(m).filter((d) => !d.external);
  return (own.length ? own : disksOf(m)).reduce((a, d) => (a && diskP(a) >= diskP(d) ? a : d), null);
};
export const diskPct = (m) => { const d = fullest(m); return d ? diskP(d) : null; };
export const tone = (p) => (p >= 90 ? 'bad' : p >= 75 ? 'warn' : 'ok');
/** A disk's colour is the hub's own verdict, the one its alarm reads; a hub too old to send one: the shared scale. */
const diskState = (d) => (d ? d.state || tone(diskP(d)) : null);
export const diskTone = (m) => diskState(fullest(m));
const GB = 1e9;
const size = (b) => (b >= 1000 * GB ? `${(b / GB / 1000).toFixed(1)} TB` : `${b >= 10 * GB ? Math.round(b / GB) : (b / GB).toFixed(1)} GB`);

export const isBad = (j) => BAD.has(j.status);
const failing = (m) => (m.jobs || []).filter((j) => j.own && isBad(j)).map((j) => ({ j, m: m.machine }));
/** His workflows that are broken on these machines: each is one line, one count, everywhere on the page. */
export const broken = (...machines) => byWorkflow(machines.flatMap(failing));

const cap = (text, right) => h('div', { class: 'np-cap' }, h('span', {}, text), right || null);

// ------------------------------------------------------------------ job rows and dots (panel and Jobs tab)

/** One line of broken(): what it is, what broke in plain words, for how long; the agent's state when one is on it.
 * @param {ReturnType<typeof broken>[number]} x @param {number} now @param {{where?: boolean, onclick: () => void}} o */
export function brokenRow(x, now, o) {
  const { j } = x, many = x.all.length > 1;
  const fix = REPAIR[j.repair];
  const age = j.bad_since ? span(now - j.bad_since) : '';
  return h('button', { type: 'button', class: 'mp-row st-bad', onclick: o.onclick },
    h('span', { class: 'mp-ic' }, icon(purpose(j), 16)),
    h('span', { class: 'mp-txt' }, h('b', {}, many ? j.flow_title : jobName(j)), h('small', { title: many ? reasons(x) : null }, reasons(x))),
    o.where ? h('span', { class: 'mp-where', translate: 'no' }, [...new Set(x.all.map((y) => y.m))].join(', ')) : null,
    fix ? h('span', { class: `mp-chip st-${fix[0]}` }, fix[1]) : age ? h('span', { class: 'mp-age' }, age) : null,
    icon('chev', 14, 'np-go'));
}

const dotTone = (j) => (j.status === 'running' ? 'run' : j.status === 'ok' ? 'ok' : isBad(j) ? 'off' : 'none');

/** The jobs that run fine, by what they are for: [key, label, jobs], the system's own last. */
export function groups(jobs) {
  const fine = jobs.filter(({ j }) => j.own && !isBad(j));
  const out = PURPOSE.map(([key, label]) => /** @type {[string, string, any[]]} */ ([key, label, fine.filter(({ j }) => purpose(j) === key)]));
  out.push(['system', 'System', jobs.filter(({ j }) => !j.own)]);
  return out.filter(([, , list]) => list.length);
}

const SHORT = { always: 'Apps', chore: 'Cleanup', watch: 'Watchers', ai: 'AI agents', sync: 'Backups', other: 'Data', system: 'System' };

/** One purpose as a line: its icon, a word, a bar of its jobs by state (cyan runs now, green is fine, grey says nothing), the count. */
export function groupRow([key, label, list], onclick, on = false) {
  const parts = ['run', 'ok', 'off', 'none'].map((t) => /** @type {[string, number]} */ ([t, list.filter(({ j }) => dotTone(j) === t).length])).filter(([, n]) => n);
  return h('button', { type: 'button', class: `mp-group${on ? ' on' : ''}`, onclick, title: label, 'aria-pressed': on ? 'true' : null },
    h('span', { class: 'mp-gic' }, icon(key, 14)), h('span', { class: 'mp-gn' }, SHORT[key] || label),
    h('span', { class: 'mp-mix', 'aria-hidden': 'true' }, parts.map(([t, n]) => h('i', { class: `d-${t}`, style: `flex-grow:${n}`, title: `${n} ${MIX_WORD[t]}` }))),
    h('b', {}, String(list.length)));
}

const MIX_WORD = { run: 'running now', ok: 'fine', off: 'stopped', none: 'not reporting' };
const STATE_WORD = { running: 'running', never: 'not yet run', unknown: 'no report', moved: 'moved' };

/** One healthy job as a line: a dot, its name, how often. */
export function jobLine({ j, m }, now, onclick, showMachine = false) {
  const when = STATE_WORD[j.status] || (isBad(j) ? 'stopped' : cadence(j) || (j.last_run ? `${span(now - j.last_run)} ago` : 'fine'));
  return h('button', { type: 'button', class: 'mp-line', onclick }, h('i', { class: `mp-dot d-${dotTone(j)}` }), h('span', {}, jobName(j)),
    showMachine ? h('em', { translate: 'no' }, m) : null, h('small', {}, when));
}

// ------------------------------------------------------------------ the panel

/** @typedef {{kind: string, id?: string} | null} Sub  what the panel is swapped to; null is the machine itself */

/** The panel's content for a machine: the machine, or the one thing of it he tapped.
 * @param {any} m @param {Sub} sub
 * @param {{now: number, hub: string, links: any[], close: () => void, go: (sub: Sub) => void, select: (name: string) => void}} c */
export function panelParts(m, sub, c) {
  const job = sub?.kind === 'job' ? jobsOf(m).find(({ j }) => j.name === sub.id)?.j : null;
  if (job) return [subHead(m, c, purpose(job), jobName(job), isBad(job) ? 'bad' : 'ok'), ...jobView(job, m, c.now), sameFlow(job, m, c)];
  if (sub?.kind === 'group') {
    const g = groups(jobsOf(m)).find(([key]) => key === sub.id);
    if (g) {
      return [subHead(m, c, g[0], SHORT[g[0]] || g[1]), h('div', { class: 'mp-lines dt-in' },
        g[2].map((x) => jobLine(x, c.now, () => c.go({ kind: 'job', id: x.j.name }))))];
    }
  }
  if (sub?.kind === 'outages') return [subHead(m, c, 'clock', 'Outages'), outages(m)];
  if (sub?.kind === 'about') return [subHead(m, c, 'info', 'Details'), about(m, c)];
  if (sub?.kind === 'note') {
    const p = otherProblems(m).find((x) => x.text === sub.id);
    if (p) return [subHead(m, c, 'copy', p.what, 'warn'), h('p', { class: 'mp-say dt-in' }, p.text)];
  }
  return main(m, c);
}

/** A machine's jobs; one that is off does not say how they run now, so what ran fine then turns grey. */
const jobsOf = (m) => (m.jobs || []).map((j) => ({ j: m.online || isBad(j) ? j : { ...j, status: 'unknown' }, m: m.machine }));

function main(m, c) {
  const off = !m.online;
  const jobs = jobsOf(m);
  const own = jobs.filter(({ j }) => j.own), bad = broken(m), notes = otherProblems(m);
  const d = fullest(m), ram = ramPct(m), key = keyWords(m.tailscale, c.now, KEY_WARN_SEC);
  const net = (m.tailscale ? m.tailscale.online : !off) ? 'Online' : m.state === 'asleep' ? 'Asleep' : 'Offline';
  const fine = groups(jobs);
  const needs = [
    ...bad.map((x) => brokenRow(x, c.now, { onclick: () => c.go({ kind: 'job', id: x.j.name }) })),
    ...(key ? [noteRow('key', 'Network key', key.replace(/^key /, '').replace(/^./, (x) => x.toUpperCase()), () => c.go({ kind: 'about' }))] : []),
    ...notes.map((p) => noteRow('copy', p.what, p.why, () => c.go({ kind: 'note', id: p.text }))),
  ];
  return [
    h('div', { class: 'dt-in np-head', style: '--d:0s' },
      h('span', { class: 'np-chip dt-chip' }, logo(osOf(m), 22)),
      h('div', {}, h('h3', { translate: 'no', title: m.machine }, m.machine), h('p', {}, shortRole(m) || String(m.tailscale?.os || ''))),
      h('span', { class: `np-net ${net === 'Online' ? 'on' : net === 'Offline' && m.always_on ? 'off bad' : 'off'}`, title: 'Tailscale' }, h('i', {}), net),
      closeBtn(c.close)),
    h('div', { class: 'np-tiles' },
      tile('RAM', 'chip', ram, m.stats?.mem_avail != null ? `${size(m.stats.mem_avail)} free` : 'not measured', '.08s'),
      tile('Disk', 'disk', d ? diskP(d) : null, d ? `${size(d.free)} free` : 'not measured', '.14s', d?.state),
      jobsTile(own.length, bad.length, off, '.2s')),
    needs.length ? h('div', { class: 'np-sec' }, cap('Needs a look'), h('div', { class: 'mp-rows' }, needs)) : null,
    fine.length ? h('div', { class: 'np-sec' }, cap(bad.length ? 'Other jobs' : 'Jobs'),
      h('div', { class: 'mp-groups' }, fine.map((g) => groupRow(g, () => c.go({ kind: 'group', id: g[0] }))))) : null,
    uptime(m, c),
    vitals(m),
    moreDisks(m, d),
    worksWith(m, c),
    h('button', { type: 'button', class: 'mp-all', onclick: () => c.go({ kind: 'about' }) }, icon('info', 14), h('span', {}, 'All details'), icon('chev', 14, 'np-go')),
  ];
}

export function closeBtn(fn) {
  return h('button', { type: 'button', class: 'np-close', 'aria-label': 'Close', title: 'Close', onclick: (e) => { e.stopPropagation(); fn(); } }, icon('close', 16));
}

function subHead(m, c, ic, name, st = '') {
  return h('div', { class: 'np-sub' },
    h('div', { class: 'np-bar' }, h('button', { type: 'button', class: 'np-back', onclick: () => c.go(null) }, icon('back', 16), h('span', { translate: 'no' }, m.machine)), closeBtn(c.close)),
    h('div', { class: 'np-head dt-in' }, h('span', { class: `np-chip dt-chip${st ? ` st-${st}` : ''}` }, icon(ic, 20)), h('div', {}, h('h3', {}, name))));
}

const noteRow = (ic, what, why, onclick) => h('button', { type: 'button', class: 'mp-row st-warn', onclick },
  h('span', { class: 'mp-ic' }, icon(ic, 16)), h('span', { class: 'mp-txt' }, h('b', {}, what), why ? h('small', {}, why) : null), icon('chev', 14, 'np-go'));

/** Twelve segments, `lit` of them on. */
const segs = (cls) => h('div', { class: 'np-seg' }, Array.from({ length: 12 }, (_, i) => h('i', { class: cls(i), style: `animation-delay:${(0.35 + i * 0.025).toFixed(3)}s` })));

/** A detail tile: the number, twelve segments, a word. */
function tile(label, ic, p, sub, delay, state) {
  const lit = p == null ? 0 : Math.round((p / 100) * 12);
  const t = p == null ? 'none' : state || tone(p);
  return h('div', { class: `np-tile dt-in t-${t}`, style: `--d:${delay}` },
    h('div', { class: 'np-th' }, icon(ic, 13), label),
    h('div', { class: 'np-tv' }, h('span', { class: 'dt-num' }, p == null ? '—' : String(p)), p == null ? null : h('small', {}, '%')),
    segs((i) => (i < lit ? 'on' : '')), h('div', { class: 'np-ts' }, sub));
}

function jobsTile(n, bad, off, delay) {
  const red = n ? Math.max(bad ? 1 : 0, Math.round((12 * bad) / n)) : 0;
  return h('div', { class: `np-tile dt-in t-jobs${n ? '' : ' t-none'}`, style: `--d:${delay}` },
    h('div', { class: 'np-th' }, icon('jobs', 13), 'Jobs'),
    h('div', { class: 'np-tv' }, h('span', { class: 'dt-num' }, n ? String(n) : '—')),
    segs((i) => (!n ? '' : i >= 12 - red ? 'on bad' : off ? '' : 'on good')),
    h('div', { class: `np-ts ${bad ? 'bad-t' : n && !off ? 'good-t' : ''}` }, !n ? 'none here' : bad ? `${bad} failing` : off ? 'not reporting' : 'all fine'));
}

/** Uptime over 30 days from the box that probes it (hub/uptime.py): a block a day; a tap lists the outages. */
function uptime(m, c) {
  const u = m.uptime && !m.uptime.error && (m.uptime.days || []).length ? m.uptime : null;
  if (!u) return null;
  const up = Math.round(Number(u.uptime['30d']) * 10) / 10, some = (u.outages || []).length;
  const bars = h(some ? 'button' : 'div', { type: some ? 'button' : null, class: 'np-days', 'aria-label': `${up}% up in 30 days${some ? ', see the outages' : ''}`,
    onclick: some ? () => c.go({ kind: 'outages' }) : null },
  u.days.map((d, i) => h('i', { class: `dt-bar st-${dayState(d)}`, style: `--i:${i}`, title: dayTitle(d) })));
  return h('div', { class: 'np-sec' }, cap('Up · 30 days', h('b', { class: `np-big ${up < 90 ? 'bad-t' : up < 99 ? 'warn-t' : 'good-t'}` }, `${up}%`)), bars);
}

const vital = (ic, value, label, st, title) => h('div', { class: `mp-vital${st ? ` st-${st}` : ''}`, title: title || null }, icon(ic, 14), h('b', {}, value), h('small', {}, label));

/** The machine's pulse in small tiles: processor, heat, how long it is up. */
function vitals(m) {
  const st = m.stats || {};
  const out = [
    st.cpu_pct != null ? vital('load', `${st.cpu_pct}%`, 'CPU', st.cpu_pct >= 90 ? 'warn' : '') : null,
    st.temp_c != null ? vital('heat', `${st.temp_c}°`, 'Heat', st.temp_c >= 85 ? 'bad' : st.temp_c >= 75 ? 'warn' : '') : null,
    st.cpus ? vital('chip', String(st.cpus), 'Cores') : null,
    st.uptime_s && m.online ? vital('clock', span(st.uptime_s), 'Running') : null].filter(Boolean);
  return out.length ? h('div', { class: 'np-sec' }, cap('Pulse'), h('div', { class: 'mp-vitals' }, out)) : null;
}

/** The disks beyond the one in the tile on top: a bar and the room left each. */
function moreDisks(m, top) {
  const rest = disksOf(m).filter((d) => d !== top);
  return rest.length ? h('div', { class: 'np-sec' }, cap(rest.length === 1 ? 'Other disk' : 'Other disks'), h('div', { class: 'mp-disks' }, rest.map((d) =>
    h('div', { class: `mp-disk t-${diskState(d)}`, title: `${d.pct}% full` }, icon('disk', 14), h('b', {}, d.label),
      h('span', { class: 'nb-track' }, h('i', { style: `width:${d.pct}%` })), h('small', {}, `${size(d.free)} free`))))) : null;
}

/** The boxes this one exchanges work with and what flows, then the hub pages it serves. */
function worksWith(m, c) {
  const flows = c.links.filter((l) => l.a === m.machine || l.b === m.machine);
  const pages = (m.pages || []).filter((p) => PAGE_LABEL[p]);
  if (!flows.length && !pages.length) return null;
  return h('div', { class: 'np-sec' }, cap('Works with'), h('div', { class: 'mp-chips' },
    flows.map((l) => {
      const to = l.a === m.machine ? l.b : l.a;
      return h('button', { type: 'button', class: 'mp-link', title: l.workflows.slice(0, 6).join(' · '), onclick: () => c.select(to) },
        h('b', { translate: 'no' }, to), h('small', {}, l.label.toLowerCase()));
    }),
    pages.map((p) => h('a', { class: 'mp-link', href: `/${p}` }, icon('open', 12), h('b', {}, PAGE_LABEL[p])))));
}

// ------------------------------------------------------------------ what a tap opens

const fact = (label, value, st) => h('div', { class: `mp-fact${st ? ` st-${st}` : ''}` }, h('small', {}, label), h('b', {}, value));

/** A job's state in a word and its tone. @returns {[string, string]} */
function jobState(j) {
  if (isBad(j)) return ['Stopped', 'bad'];
  if (j.status === 'running') return ['Running', 'ok'];
  return j.status === 'ok' ? ['Fine', 'ok'] : ['No report', ''];
}

/** When a job last ran and when it runs next, in three small tiles with its state. */
function jobFacts(j, now) {
  const [word, st] = jobState(j);
  return h('div', { class: 'mp-facts dt-in', style: '--d:.06s' },
    isBad(j) && j.bad_since ? fact('Failing for', span(now - j.bad_since), 'bad') : fact('State', word, st),
    fact('Last run', j.last_run ? `${span(now - j.last_run)} ago` : 'not yet'),
    j.next_run && j.next_run > now ? fact('Next run', `in ${span(j.next_run - now)}`) : fact('Runs', cadence(j) || 'once'));
}

/** The other failing jobs of the same workflow on this machine: their one line above opened only this one. */
function sameFlow(j, m, c) {
  const rest = j.flow_title ? failing(m).filter((x) => x.j.flow === j.flow && x.j.name !== j.name) : [];
  return rest.length ? h('div', { class: 'np-sec' }, cap('Also failing in it'), h('div', { class: 'mp-lines' },
    rest.map((x) => jobLine(x, c.now, () => c.go({ kind: 'job', id: x.j.name }))))) : null;
}

/** One job: what it does, what broke, when, its last runs and the log's own line. */
function jobView(j, m, now) {
  const does = String(j.desc || '').replace(/^every \d+ s$|^calendar$|^on demand$|^always on$/, '');
  const runs = h('div', { class: 'np-sec', hidden: true });
  void loadRuns(j, m, runs, now);
  return [
    isBad(j) ? h('div', { class: 'mp-broke dt-in' }, icon('info', 16), h('b', {}, reason(j))) : null,
    jobFacts(j, now),
    runs,
    does ? h('div', { class: 'np-sec dt-in', style: '--d:.12s' }, cap('What it does'), h('p', { class: 'mp-say' }, does)) : null,
    j.why ? h('div', { class: 'np-sec dt-in', style: '--d:.16s' }, cap('Last line of its log'), h('p', { class: 'mp-log', translate: 'no' }, j.why)) : null,
  ];
}

/** Each opened job's last runs: the panel redraws every few seconds, and the part must not vanish until the hub answers. */
const lastRuns = new Map();
/** The job's last runs, where the hub keeps them (GET /api/job-runs); an older hub has none and the part stays away. */
async function loadRuns(j, m, box, now) {
  if (!j.flow) return;  // no workflow in the registry names it: the hub keeps no runs to ask for
  const key = `${m.machine} ${j.name}`;
  drawRuns(box, lastRuns.get(key) || [], now);
  const data = await api(`/api/job-runs?job=${encodeURIComponent(j.flow)}&machine=${encodeURIComponent(m.machine)}&unit=${encodeURIComponent(j.name)}`).catch(() => null);
  // an older hub answers with every job of the workflow on every machine: only this one's runs belong here
  const runs = (Array.isArray(data?.runs) ? data.runs : []).filter((r) => r.ok != null && r.machine === m.machine && r.unit === j.name).slice(0, 20);
  if (!data) return;  // no answer: what stands keeps standing
  lastRuns.set(key, runs);
  drawRuns(box, runs, now);
}

function drawRuns(box, runs, now) {
  box.hidden = !runs.length;
  if (!runs.length) return;
  box.replaceChildren(cap('Last runs'), h('div', { class: 'mp-runs' }, runs.slice().reverse().map((r) =>
    h('i', { class: r.ok ? 'd-ok' : 'd-bad', title: `${dateTime(r.at)} · ${r.ok ? 'worked' : r.why || 'failed'} · ${span(now - r.at)} ago` }))));
}

function outages(m) {
  const list = m.uptime?.outages || [];
  return h('div', { class: 'mp-lines dt-in' }, list.map((o) => h('div', { class: 'mp-line', title: o.note || null },
    h('i', { class: `mp-dot d-${o.kind === 'planned' ? 'none' : 'bad'}` }), h('span', {}, OUTAGE_KIND[o.kind] || o.kind), h('em', {}, dateTime(o.start)),
    h('small', {}, o.end ? span(o.minutes * 60) : 'now'))));
}

/** Everything a machine reports, one short line each: the way in, the versions, the load. */
function about(m, c) {
  const ts = m.tailscale, st = m.stats || {}, key = keyWords(ts, c.now, KEY_WARN_SEC);
  const rows = [
    ts ? ['Tailscale', ts.online ? 'Online' : seenWords(ts, c.now)] : ['Tailscale', 'Not on the list'],
    ['Way in', routeWords(m, c.hub)],
    ['Address', ts?.ip],
    ['Network key', key ? key.replace(/^key /, '') : ts?.key_expiry ? `ends ${dayMonth(ts.key_expiry)}` : null],
    ['Reported', m.seen_at ? `${span(c.now - m.seen_at)} ago` : null],
    ['Load', st.load ? st.load.map((x) => x.toFixed(1)).join(' · ') : null],
    ...versionRows(m.versions).map(([k, v]) => [k === 'Tailscale' ? 'Tailscale app' : k, v]),
    ['Up, no planned stops', m.uptime?.uptime_unplanned ? `${Math.round(m.uptime.uptime_unplanned['30d'] * 10) / 10}%` : null],
  ].filter(([, v]) => v);
  return h('dl', { class: 'mp-about dt-in' }, rows.map(([k, v]) => h('div', {}, h('dt', {}, k), h('dd', { translate: 'no' }, v))));
}

/** One day's block: green = up all day, yellow = down under an hour, red = longer, grey = only planned or not watched. */
export function dayState(d) {
  if (!d.known) return 'none';
  if (d.down >= 60) return 'bad';
  if (d.down > 0) return 'warn';
  return d.planned > 0 ? 'planned' : 'good';
}

export function dayTitle(d) {
  if (!d.known) return `${dayMonth(d.day)}: not watched yet`;
  const parts = [d.down ? `down ${span(d.down * 60)}` : 'up all day', d.planned ? `planned ${span(d.planned * 60)}` : ''];
  return `${dayMonth(d.day)}: ${parts.filter(Boolean).join(', ')}`;
}
