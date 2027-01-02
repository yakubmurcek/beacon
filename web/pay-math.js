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

/** An opening's stated pay against the surveyed middle pay of its job. @param {number} from  @param {number} to  @param {number} half */
export const against = (from, to, half) => (from > half ? 'Above the middle' : to < half ? 'Below the middle' : 'Around the middle');

/** Advertised pay in steps of 10,000 Kč, both ends open: how many ads in the country and in the region, and the step's
 * name. The first step holds everything lower too, so it says "under".
 * @param {[string, number, number, number][]} rows  @param {string} region */
export function steps(rows, region) {
  const paid = rows.filter((x) => x[2]), low = 20000, high = 140000, size = 10000;
  const out = Array.from({ length: (high - low) / size + 1 }, (_, i) => {
    const from = low + i * size, k = from / 1000, last = from === high;
    const words = last ? `${k},000 Kč or more` : i ? `${k},000 to ${k + 9},999 Kč` : `Under ${k + 10},000 Kč`;
    return { from, all: 0, here: 0, last, words, tick: last ? `${k}k+` : i ? `${k}k` : `<${k + 10}k` };
  });
  for (const [where, , from] of paid) {
    const bin = out[Math.min(out.length - 1, Math.max(0, Math.floor((from - low) / size)))];
    bin.all++;
    if (region === ALL || where === region) bin.here++;
  }
  return out;
}

/** The path of a line over points, null where there is no figure: the line breaks there instead of guessing, and a figure
 * alone between two gaps is a dot. @param {([number, number] | null)[]} points */
export function linePath(points) {
  return points.map((p, i) => {
    if (!p) return '';
    const before = points[i - 1], after = points[i + 1];
    return `${before ? 'L' : 'M'}${p[0]} ${p[1]}${before || after ? '' : 'h0'}`;
  }).join('');
}
