// What comes first: the one order of his moves (Tasks) and of the cards waiting on him (Decisions).
// Both pages used to lead with a date: Tasks with the oldest late task (the same one for 35 days, while an urgent task
// with no day sat last), Decisions with the newest card (housekeeping before the work an agent paused for). From his
// taps, 2027-01-01: Tasks opened 39 times in two weeks and left within seconds 30 times.
import { DAY } from './shared.js';

/** Waiting longer than this, a thing that is not urgent lets newer ones go first. */
export const OLD_DAYS = 14;
const URGENT = 1, HIGH = 2, PLAIN = 3;  // as in hub/tasks.py: 1 urgent to 4 low

/** @typedef {{ id: number, priority?: number | null, due?: string | null, updated_at: number }} Move */
/** @typedef {{ id: number, blocking?: boolean, created_at: number, task_priority?: number | null }} Card */

/** Days since the day it was for, below zero while it is ahead; null without one. @param {Move} t @param {string} today */
function daysLate(t, today) {
  return t.due ? Math.round((Date.parse(today) - Date.parse(t.due.slice(0, 10))) / (DAY * 1000)) : null;
}

/** Its day passed more than two weeks ago. @param {Move} t @param {string} today */
export const isLongLate = (t, today) => (daysLate(t, today) ?? 0) > OLD_DAYS;

/** Smaller comes first, number by number. @param {number[]} a @param {number[]} b */
function byNumbers(a, b) {
  for (const [i, n] of a.entries()) if (n !== b[i]) return n - b[i];
  return 0;
}

/** The minute of the day it is for; 0 without one. @param {Move} t */
const minuteOf = (t) => Number(t.due?.slice(11, 13) || 0) * 60 + Number(t.due?.slice(14, 16) || 0);

/** Its place among moves of one kind: today's, late, high priority, no day, planned ahead.
 * @param {number | null} late @param {number} prio @param {boolean} old */
function place(late, prio, old) {
  if (late === 0) return 0;
  if (late !== null && late < 0) return 4;
  if (late !== null && !old) return 1;
  return prio <= HIGH ? 2 : 3;
}

/**
 * Urgent first, with a day or without; then today's, late ones, high priority, no day at all. One planned ahead (he
 * tapped Tomorrow) waits for its day, urgent or not. What is late by more than two weeks comes last of all but urgent:
 * he has passed it over for weeks, and it hid the rest.
 * @param {string} today YYYY-MM-DD
 * @returns {(a: Move, b: Move) => number}
 */
export function moveOrder(today) {
  /** @param {Move} t */
  const key = (t) => {
    const late = daysLate(t, today), prio = t.priority || PLAIN;
    const ahead = late !== null && late < 0, old = isLongLate(t, today);
    return [prio === URGENT && !ahead ? 0 : 1, Number(old), place(late, prio, old), ahead ? 0 : prio,
      Math.abs(late ?? 0), minuteOf(t), -t.updated_at, t.id];
  };
  return (a, b) => byNumbers(key(a), key(b));
}

/**
 * The card whose task is urgent first; then the ones an agent paused its work for, by their task's priority, the
 * newest first. A card up for more than two weeks lets newer ones go first.
 * @param {number} now seconds
 * @returns {(a: Card, b: Card) => number}
 */
export function cardOrder(now) {
  /** @param {Card} q */
  const key = (q) => {
    const prio = q.task_priority || PLAIN;
    return [prio === URGENT ? 0 : 1, now - q.created_at > OLD_DAYS * DAY ? 1 : 0, q.blocking ? 0 : 1, prio, -q.created_at, -q.id];
  };
  return (a, b) => byNumbers(key(a), key(b));
}
