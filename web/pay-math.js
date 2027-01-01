// The sums behind the Pay tab (outreach-pay.js), apart from the drawing so they can be tested (tests/test_jobpay.py).

/** One survey row: how many people it stands for, then the pay that 10, 25, 50, 75 and 90 of 100 of them stay under.
 * @typedef {[number, number, number, number, number, number]} Row */

export const ALL = '0';  // the whole country
const SHOWN = [10, 25, 50, 75, 90];

/** How many of 100 people in this row earn less than `pay`: read off a straight line between the survey's five points.
 * @param {Row} row  @param {number} at  @returns {{ n: number, words: string }} */
export function earnLess(row, at) {
  const points = row.slice(1);
  if (at < points[0]) return { n: 5, words: 'Fewer than 10 of 100' };
  if (at > points[4]) return { n: 95, words: 'More than 90 of 100' };
  const i = Math.max(1, points.findIndex((p) => at <= p));
  const n = Math.round(SHOWN[i - 1] + (SHOWN[i] - SHOWN[i - 1]) * (at - points[i - 1]) / (points[i] - points[i - 1] || 1));
  return { n, words: `About ${n} of 100` };
}

/** Advertised pay in steps of 10,000 Kč, the last step open-ended: how many ads in the country and in the region.
 * @param {[string, number, number, number][]} rows  @param {string} region */
export function steps(rows, region) {
  const paid = rows.filter((x) => x[2]), low = 20000, high = 140000, size = 10000;
  const out = Array.from({ length: (high - low) / size + 1 }, (_, i) => ({ from: low + i * size, all: 0, here: 0, last: low + i * size === high }));
  for (const [where, , from] of paid) {
    const bin = out[Math.min(out.length - 1, Math.max(0, Math.floor((from - low) / size)))];
    bin.all++;
    if (region === ALL || where === region) bin.here++;
  }
  return out;
}
