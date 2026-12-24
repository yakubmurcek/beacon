// What a results card says when its period is not reported yet (GET /api/outcomes): one rule for Team and the Tasks
// board, which said "0 new users" beside Team's 19 because Roblox reports days late (2026-12-23).

/** The parts whose newest reported days stand in for the card's number, or null when the number itself is the answer:
 * a known 0 beside a platform not in yet is no answer, a 0 from a live platform is (nothing yet).
 * @param {{value: number | null, parts: any[]}} c */
export function standIns(c) {
  const parts = c.parts.filter((p) => p.last);
  return c.value || !parts.length || c.parts.some((p) => p.ok && /^read/.test(p.age)) ? null : parts;
}

/** The number a card shows: its own, else its newest reported days. @param {{value: number | null, parts: any[]}} c */
export function shownValue(c) {
  const parts = standIns(c);
  return parts ? parts.reduce((sum, p) => sum + p.last.value, 0) : c.value;
}
