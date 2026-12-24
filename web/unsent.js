// Work that is finished and never went out: leads whose draft is written but not sent. A group with many of them
// (a job search) is one line, so the few client pitches next to it are never buried.
/** Drafts someone put on hold in the next step's own words: they are not finished, so they are not waiting to go out. */
export const onHold = (r) => /do not send|don't send/i.test(r.next || '');
const MANY = 5;  // a group with more drafts than this is one line

/**
 * @param {any[]} leads the page's leads
 * @param {(day: string) => number} daysAgo
 */
export function unsent(leads, daysAgo) {
  const rows = leads.filter((r) => r.status === 'drafted' && r.ad !== 'closed' && !onHold(r))
    .map((r) => ({ lead: r, days: r.touched ? Math.max(0, daysAgo(r.touched)) : null }))
    .sort((a, b) => (b.days ?? -1) - (a.days ?? -1));
  /** @type {Map<string, typeof rows>} */
  const by = new Map();
  for (const x of rows) by.set(x.lead.project, [...(by.get(x.lead.project) || []), x]);
  const groups = [...by].filter(([, xs]) => xs.length > MANY).map(([project, xs]) => ({ project, n: xs.length, days: xs[0].days }));
  const items = rows.filter((x) => (by.get(x.lead.project) || []).length <= MANY);
  return { count: items.length, days: items.length ? items[0].days : null, items, groups };
}
