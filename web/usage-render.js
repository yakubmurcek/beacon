// Usage page render: the totals and the order the sections draw in.
import { $, clock, dayShort, h, num, s, usd } from './shared.js';
import { initials, pname } from './names.js';
import { icon } from './usage-icons.js';
import { LAYERS, layerTotal, months, renderCalendar, renderHours, renderTrend } from './usage-charts.js';
import { isRange, spanDays, state } from './usage-state.js';
import { isFloor, renderAgents, renderModels, renderProjects, renderSessions } from './usage-tables.js';
import { FLAT, hideTip, moveTip, renderTimeline, roving, showTip, tipRow } from './usage-timeline.js';
import { minutesPerHour } from './usage-hours.js';
import { count, fmtMin, fmtShare, fmtTok, projectColor, sessName } from './usage-util.js';

export function render() {
  const d = state.data;
  const v = state.view;
  $('timeline-panel').hidden = v !== 'day';
  $('trend-panel').hidden = v === 'day';
  $('calendar-panel').hidden = v !== '365';
  $('hours-panel').hidden = v === 'day';
  renderKpis(d);
  if (v === 'day') renderTimeline(d); else renderTrend(d);
  if (v === '365') renderCalendar(d);
  if (v !== 'day') renderHours(d);
  renderProjects(d);
  renderAgents(d);
  renderModels(d.by_model);
  renderSessions();
}

// A delta as a small colored pill: ▲ 75% (the comparison is in its tooltip).
function pill(cur, base, label) {
  if (!base || cur == null) return null;  // nothing to compare with: no pill ("new" on all four tiles said nothing)
  const r = cur / base;
  if (Math.abs(r - 1) < 0.03) return h('span', { class: 'pill same', title: `about the same as ${label}` }, '≈ usual');
  const txt = r >= 10 ? '10×+' : r >= 2 ? `${r.toFixed(1)}×` : `${Math.round(Math.abs(r - 1) * 100)}%`;
  return h('span', { class: 'pill ' + (r > 1 ? 'up' : 'down'), title: `vs ${label}` }, `${r > 1 ? '▲' : '▼'} ${txt}`);
}
function tile(ic, label, value, pillEl, pic, title) {
  return h('div', { class: 'kpi pic' },
    h('div', { class: 'k-top', title }, h('span', { class: 'k-ic' }, icon(ic)), h('span', { class: 'label' }, label), pillEl),
    h('div', { class: 'value' }, value), h('div', { class: 'k-pic' }, pic));
}

// Little pictures, each from data the page already has.
const SW = 240, SH = 56;
function areaPic(today, base, upTo) {
  const max = Math.max(0.01, ...today, ...base);
  const X = (i, n) => (i / Math.max(1, n - 1)) * SW, Y = (v) => SH - 3 - (v / max) * (SH - 8);
  const line = (xs) => xs.map((v, i) => `${i ? 'L' : 'M'}${X(i, base.length).toFixed(1)} ${Y(v).toFixed(1)}`).join('');
  const t = today.slice(0, upTo);
  return s('svg', { viewBox: `0 0 ${SW} ${SH}`, preserveAspectRatio: 'none', class: 'k-svg' },
    s('path', { d: line(base), style: 'fill:none;stroke:var(--faint);stroke-width:1.5;stroke-dasharray:4 3', 'vector-effect': 'non-scaling-stroke' }),
    t.length > 1 ? s('path', { d: `${line(t)}L${X(t.length - 1, base.length)} ${SH}L0 ${SH}Z`, style: 'fill:var(--s1);opacity:0.16' }) : null,
    t.length > 1 ? s('path', { d: line(t), style: 'fill:none;stroke:var(--s1);stroke-width:2.5', 'vector-effect': 'non-scaling-stroke' }) : null);
}
function columnsPic(values, color, labels) {
  const max = Math.max(1e-9, ...values), n = values.length, bw = SW / n;
  return s('svg', { viewBox: `0 0 ${SW} ${SH}`, preserveAspectRatio: 'none', class: 'k-svg' },
    values.map((v, i) => s('rect', { x: i * bw + bw * 0.15, width: bw * 0.7, y: SH - Math.max(v ? 2 : 0, (v / max) * SH), height: Math.max(v ? 2 : 0, (v / max) * SH),
      rx: Math.min(3, bw * 0.3), style: `fill:${color}` }, labels ? s('title', null, labels[i]) : null)));
}
// The day as 24 hour columns, taller the more minutes an agent ran in that hour. Night hours sit on a
// darker band, hours still to come are faded, and the axis reads like a clock: 00 06 12 18.
const isNight = (k) => k < 6 || k >= 22;
function hoursPic(perHour, nowHour) {
  const busiest = perHour.indexOf(Math.max(...perHour));
  const hh = (k) => String(k).padStart(2, '0') + ':00';
  return h('div', { class: 'h24' },
    oneStop(h('div', { class: 'h24-bars' }, perHour.map((m, k) => {
      const future = nowHour != null && k > nowHour, now = nowHour != null && k === Math.floor(nowHour);
      return h('i', {
        class: ['h24-c', isNight(k) && 'night', future && 'future', now && 'now'].filter(Boolean).join(' '),
        'aria-label': `${hh(k)}: ${Math.round(m)} min`,
        ...tipOn(() => [h('b', null, `${hh(k)}–${hh(k + 1)}`), h('div', null, future ? 'not yet' : m ? `agents worked ${Math.round(m)} of 60 min` : 'nothing ran'),
          k === busiest && m ? h('div', { class: 'tip-detail' }, 'busiest hour') : null]),
      }, m ? h('b', { style: `height:${Math.max(8, Math.min(100, (m / 60) * 100)).toFixed(0)}%` }) : null);
    }))),
    h('div', { class: 'h24-axis' }, [0, 6, 12, 18].map((k) => h('span', { style: `left:${(k / 24) * 100}%` }, String(k).padStart(2, '0')))));
}
// Hover, focus or tap shows the tooltip at once (a native title waits a second and never shows on a phone).
function tipOn(nodes) {
  return { tabindex: '0', onmouseenter: (e) => showTip(e, nodes()), onmousemove: moveTip, onmouseleave: hideTip,
    onfocus: (e) => showTip(e, nodes()), onblur: hideTip, onclick: (e) => { e.stopPropagation(); showTip(e, nodes()); } };
}
document.addEventListener('click', hideTip);
/** A row of marks as one Tab stop, the arrows move inside it (84 session dots were 84 stops). */
function oneStop(row) {
  roving(row, '[tabindex]', FLAT);
  return row;
}
// Projects as bubbles, area ∝ agent time; the top three are named underneath.
/** @param {any[]} rows the projects to draw @param {number} all minutes of every row, the ones outside any project too */
function bubblesPic(rows, all) {
  const max = Math.max(1, ...rows.map((r) => r.active_min));
  const size = (r) => Math.round(10 + 34 * Math.sqrt(r.active_min / max));
  const top = rows.slice(0, 7).filter((r) => size(r) >= 24);  // smaller ones can't hold their initials: they join the +N
  const pct = (m) => `${Math.round((m / (all || 1)) * 100)}% of agent time`;
  const rest = rows.slice(top.length);
  return h('div', { class: 'bubbles-wrap' }, oneStop(h('div', { class: 'bubbles' }, top.map((r) => {
    const d = size(r);
    return h('i', { class: 'av', style: `width:${d}px;height:${d}px;--c:${projectColor(r.name)};font-size:${Math.max(12, Math.round(d * 0.32))}px`, 'aria-label': `${pname(r.name)}: ${fmtMin(r.active_min)}`,
      ...tipOn(() => [h('b', null, pname(r.name)), h('div', null, `${fmtMin(r.active_min)} · ${pct(r.active_min)}`)]) }, initials(r.name));
  }), rest.length ? h('em', tipOn(() => [h('b', null, `${rest.length} more`),
    ...rest.slice(0, 12).map((r) => tipRow(projectColor(r.name), fmtMin(r.active_min), pname(r.name))),
    rest.length > 12 ? h('div', null, `+${rest.length - 12} smaller`) : null]), `+${rest.length}`) : null)),
  h('div', { class: 'bubbles-k' }, top.slice(0, 3).map((r) => h('span', null, h('i', { style: `background:${projectColor(r.name)}` }), pname(r.name)))));
}
// Sessions as dots: filled = you typed something, ring = it ran on its own; color = project. Batches count once.
const typed = (x) => x.prompts > 0 && !(x.first_prompt || '').startsWith('[scheduled]');
function dotsPic(sessions) {
  const seen = new Set(), dots = [];
  for (const x of sessions) {
    const k = x.first_prompt ? `${x.project}|${x.first_prompt.slice(0, 60)}` : x.key;
    if (seen.has(k)) continue;
    seen.add(k);
    dots.push({ asked: typed(x), color: projectColor(x.project), x });
  }
  const shown = dots.slice(0, 84);
  const asked = sessions.filter(typed).length;  // sessions, not dots: the two add up to the tile's number
  const why = () => [h('b', null, `${dots.length} dots for ${count(sessions.length, 'session')}`),
    h('div', null, 'Sessions with the same first prompt in one project (a batch run) share one dot.'),
    h('div', null, 'Filled: you typed to it. Ring: it started on its own. Color: its project.')];
  return h('div', { class: 'dots-wrap' }, oneStop(h('div', { class: 'dots' }, shown.map((d) => h('i', {
    class: d.asked ? 'on' : 'off', style: `--c:${d.color}`, 'aria-label': `${pname(d.x.project)}: ${sessName(d.x)}`,
    ...tipOn(() => [h('b', null, sessName(d.x)), tipRow(d.color, clock(d.x.start), pname(d.x.project)),
      h('div', { class: 'tip-detail' }, d.asked ? 'you asked' : 'ran on its own')]) })))),
  h('div', { class: 'dots-k', ...tipOn(why) }, h('span', null, h('i', { class: 'on' }), `${asked} you asked`),
    h('span', null, h('i', { class: 'off' }), `${sessions.length - asked} on their own`)));
}

// The day's tokens as one bar cut by who drove them, the same colors as the 7 / 30 day chart.
function layersPic(t) {
  const all = layerTotal(t) || 1;
  const parts = LAYERS.filter((l) => t[l.key] > 0).sort((a, b) => t[b.key] - t[a.key]);
  return h('div', { class: 'tk-wrap' },
    h('div', { class: 'tk-bar' }, parts.map((l) => h('i', { style: `flex:${t[l.key]} 1 0;background:${l.color}`, 'aria-label': `${l.label}: ${fmtTok(t[l.key])}`,
      ...tipOn(() => [h('b', null, l.label), h('div', null, `${fmtTok(t[l.key])} tokens · ${fmtShare(t[l.key] / all)}`)]) }))),
    h('div', { class: 'bubbles-k' }, parts.slice(0, 3).map((l) => h('span', null, h('i', { style: `background:${l.color}` }), l.label.replace(/ \(.*/, '')))));
}

function tokensTile(t, day, base, baseLabel, buckets, blabel) {
  const total = layerTotal(t);
  const whose = Object.values(state.filter).some(Boolean) ? 'Tokens used by what the filters above pick' : 'Every token the agents used, on all machines';
  const title = `${whose}: ${fmtTok(t.cache_read)} re-read from the cache, ${fmtTok(t.cache_write_5m + t.cache_write_1h)} written to it, ${fmtTok(t.input)} other input, ${fmtTok(t.output)} written by the models.`;
  if (day) return tile('flame', 'Tokens', fmtTok(total), null, layersPic(t), `${title}\nBar: who drove them.`);
  return tile('flame', 'Tokens', fmtTok(total), pill(total, base && layerTotal(base), baseLabel),
    columnsPic(buckets.map(layerTotal), 'var(--s7)', buckets.map((x) => `${blabel(x)} · ${fmtTok(layerTotal(x))}`)), title);
}

function renderKpis(d) {
  const t = d.totals;
  const day = !isRange();
  const base = day ? d.baseline : d.previous;
  const baseLabel = day ? (d.is_today ? 'a usual day by this time' : 'a usual day') : `the previous ${spanDays()} days`;
  const saved = Math.max(0, t.uncached - t.cost);
  const pricedMin = (x) => x.priced_min ?? x.active_min;
  const perHour = (x) => (x && pricedMin(x) > 0 && x.cost > 0 ? x.cost / (pricedMin(x) / 60) : null);
  const unknown = !t.cost && t.unpriced_calls > 0;
  const costTitle = [
    unknown ? `${count(t.unpriced_calls, 'call')} with no verified price.` : `List price of the tokens used. Without the prompt cache: ${usd(t.uncached)} (cache saved ${usd(saved)}).`,
    t.unpriced_calls && !unknown ? `Excludes ${count(t.unpriced_calls, 'unpriced call')}.` : null,
    perHour(t) != null ? `${usd(perHour(t))} per active hour.` : null,
    day ? 'Line: today so far. Dashes: a usual day.' : null,
  ].filter(Boolean).join('\n');
  const cum = (xs) => { let a = 0; return xs.map((v) => (a += v)); };
  const nowH = d.is_today ? Math.min(24, Math.ceil((Date.now() / 1000 - d.start) / 3600)) : 24;
  const buckets = !day && spanDays() > 90 ? months(d.days) : d.days;
  const blabel = (x) => (x.month ? x.date.slice(0, 7) : dayShort(x.date));
  // Minutes with an agent running, per hour (a day), or per day (a range).
  const perHourMin = day ? minutesPerHour(d.concurrency, d.start) : null;
  const [nowHr, nowMin] = clock(Date.now() / 1000).split(':').map(Number);
  // the bubbles are the projects the tile counts: work outside any project ("(home)") is in neither
  const projects = d.by_project.filter((p) => p.active_min > 0 && !p.name.startsWith('(')).sort((a, b) => b.active_min - a.active_min);
  const sessTitle = [`${count(t.prompts, 'prompt')} · ${count(t.calls, 'model call')}.`,
    t.hands_off != null ? `Hands-off: ${fmtShare(t.hands_off)} of ${fmtTok(layerTotal(t))} tokens ran without you driving (${count(t.asks, 'ask')}, ${count(t.nudges, 'nudge')}, ${num(t.steers)} mid-run).` : null,
    day && t.peak ? `Peak: ${t.peak} agents at once at ${clock(t.peak_ts)}.` : null, 'A batch of identical runs is one dot.'].filter(Boolean).join('\n');
  const items = [
    tokensTile(t, day, base, baseLabel, buckets, blabel),
    tile('coin', 'API value', unknown ? 'unpriced' : isFloor(t) ? [h('span', { class: 'muted' }, '≥ '), usd(t.cost)] : usd(t.cost),
      unknown ? null : pill(t.cost, base?.cost, baseLabel),
      day ? areaPic(cum(d.cost_by_hour), cum(d.baseline_cost_by_hour), nowH) : columnsPic(buckets.map((x) => x.cost || 0), 'var(--s1)', buckets.map((x) => `${blabel(x)} · ${usd(x.cost || 0)}`)),
      costTitle),
    tile('timer', 'Agents working', fmtMin(t.active_min), pill(t.active_min, base?.active_min, baseLabel),
      day ? hoursPic(perHourMin, d.is_today ? nowHr + nowMin / 60 : null)
        : columnsPic(buckets.map((x) => x.active_min || 0), 'var(--s3)', buckets.map((x) => `${blabel(x)} · ${fmtMin(x.active_min)}`)),
      'Minutes with at least one agent working.'),
    tile('folder', 'Projects', num(t.projects), pill(t.projects, base?.projects, baseLabel), bubblesPic(projects, d.by_project.reduce((a, p) => a + p.active_min, 0)),
      projects[0] ? `Bubble size = agent time. Most: ${pname(projects[0].name)}.` : null),
    tile('chat', 'Sessions', num(t.sessions), pill(t.sessions, base?.sessions, baseLabel), dotsPic(d.sessions), sessTitle),
  ];
  $('kpis').replaceChildren(...items);
}
