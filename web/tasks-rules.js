// Which pile a task belongs to, decided from the task alone (web/tasks.js draws them).
import { DAY, pragueToday } from './shared.js';

/** @typedef {{ tags: string[], status: string, updated_at: number, due?: string | null }} Task */

export const STALE_DAYS = 14;

/** Set aside in the backlog. @param {Task} t */
export const isParked = (t) => t.tags.includes('parked');

/** An agent's own follow-up is an idea, not a task (2026-12-13): out of every live list, in Ideas until he picks it
 * (adds claude) or it expires after 14 days into dropped + expired-idea, never deleted. @param {Task} t */
export const isIdea = (t) => t.tags.includes('auto') && !t.tags.includes('claude') && t.status !== 'doing';

/** @param {Task} t */
export const isAside = (t) => isParked(t) || isIdea(t);

/** Untouched for weeks and not planned: Clean up offers to drop these, a whole project in one tap. One with a day from
 * today on waits for that day, however long ago it was planned (hub/tasks.py list(stale) has the same rule).
 * @param {Task} t */
export const isStale = (t) => !isAside(t) && t.updated_at < Date.now() / 1000 - STALE_DAYS * DAY
  && !(t.due && t.due.slice(0, 10) >= pragueToday());
