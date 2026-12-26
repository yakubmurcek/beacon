// Work that is finished and never went out: leads whose draft is written but not sent. The job search's applications
// are counted as one line, so the few client pitches are never buried; every other draft always gets its own row.
/** Drafts someone put on hold in the next step's own words: not waiting to go out, only counted. */
export const onHold = (r) => /(do not|don['’]t) send|\bon hold\b/i.test(r.next || '');
export const JOBS = 'job-search';

/**
 * @param {any[]} leads the page's leads
 * @param {(day: string) => number} daysAgo
 */
export function unsent(leads, daysAgo) {
  const drafts = leads.filter((r) => r.status === 'drafted' && r.ad !== 'closed');
  const rows = drafts.filter((r) => !onHold(r))
    .map((r) => ({ lead: r, days: r.touched ? Math.max(0, daysAgo(r.touched)) : null }))  // days since it last moved
    .sort((a, b) => (b.days ?? -1) - (a.days ?? -1));
  const items = rows.filter((x) => x.lead.project !== JOBS), jobs = rows.filter((x) => x.lead.project === JOBS);
  return { count: items.length, days: items.length ? items[0].days : null, items, held: drafts.filter((r) => onHold(r) && r.project !== JOBS).length,
    jobs: jobs.length, jobDays: jobs.length ? jobs[0].days : null };
}
