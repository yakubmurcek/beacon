// The Usage page's stroke icons, one set with the rest of Beacon: the number tiles, the sort buttons, a machine's kind.
import { s } from './shared.js';

/** @type {Record<string, string>} 24x24 paths */
const ICON = {
  coin: 'M12 3a9 9 0 1 0 0 18 9 9 0 0 0 0-18ZM14.8 9.2C14.3 8.4 13.3 8 12 8c-1.6 0-2.8.8-2.8 2s1.2 1.7 2.8 2 2.8.9 2.8 2-1.2 2-2.8 2c-1.3 0-2.3-.4-2.8-1.2M12 6.5V8M12 16v1.5',
  flame: 'M12 3c.5 3.5 5.5 5.5 5.5 10.5a5.5 5.5 0 0 1-11 0c0-2 1-3.5 2.2-4.5.3 1.5 1 2.3 1.8 2.5C10 9 10.5 5.5 12 3Z',
  timer: 'M12 6a7.5 7.5 0 1 0 0 15 7.5 7.5 0 0 0 0-15ZM12 10v3.5l2.2 1.5M9.5 2.5h5',
  folder: 'M3 7a2 2 0 0 1 2-2h4l2 2.5h8a2 2 0 0 1 2 2V17a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2Z',
  chat: 'M20 15a2 2 0 0 1-2 2H9l-5 4V6a2 2 0 0 1 2-2h12a2 2 0 0 1 2 2Z',
  clock: 'M12 3a9 9 0 1 0 0 18 9 9 0 0 0 0-18ZM12 7v5l3 2',
  laptop: 'M5 5h14v10H5zM2 19h20',
  cloud: 'M7 18a4.5 4.5 0 0 1-.5-9A6 6 0 0 1 18 9.5 4.3 4.3 0 0 1 17.5 18Z',
  gamepad: 'M7 7h10a5 5 0 0 1 5 5v2.5a2.5 2.5 0 0 1-4.6 1.4L16 14H8l-1.4 1.900A2.5 2.5 0 0 1 2 14.5V12a5 5 0 0 1 5-5ZM7 10v3M5.5 11.5h3M16 10.5h.01M18 12.5h.01',
  screen: 'M3 4h18v12H3zM8 20h8M12 16v4',
  phone: 'M7 2h10v20H7zM11 18h2',
};
/** @type {Record<string, string>} what a machine's emoji in the settings stands for (window.BEACON.machine_icons) */
const KIND = { '💻': 'laptop', '☁️': 'cloud', '🎮': 'gamepad', '📱': 'phone' };

/** @param {string} name @param {number} [size] */
export const icon = (name, size = 16) => s('svg', { width: size, height: size, viewBox: '0 0 24 24', fill: 'none', stroke: 'currentColor',
  'stroke-width': 2, 'stroke-linecap': 'round', 'stroke-linejoin': 'round', 'aria-hidden': 'true', class: 'ui' }, s('path', { d: ICON[name] || ICON.screen }));

/** What kind of computer a machine is, from the icon the settings give it. @param {string} name @param {number} [size] */
export const machineIcon = (name, size = 16) => icon(KIND[window.BEACON.machine_icons[name]] || 'screen', size);
