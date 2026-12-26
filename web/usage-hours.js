import { clock } from './shared.js';

// Minutes with an agent running in each hour on the wall clock, from the day's minutes since midnight. On the day the
// clocks change the day has 23 or 25 hours, so an hour is read off the clock, not counted from midnight.
export function minutesPerHour(concurrency, start) {
  const out = Array(24).fill(0);
  for (let i = 0; i < concurrency.length; i += 60) {
    const hour = Number(clock(start + i * 60).slice(0, 2));
    out[hour] = Math.min(60, out[hour] + concurrency.slice(i, i + 60).filter((c) => c > 0).length);
  }
  return out;
}
