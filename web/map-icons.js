// The Workflows page's pictures and state words, shared by the sky (web/map.js) and one job's view (web/map-job.js).
import { s } from './shared.js';

export const ICON = {
  agents: 'M12 8V4H8M4 8h16v12H4zM2 14h2M20 14h2M9 13v2M15 13v2',
  brain: 'M12 5a3 3 0 1 0-5.997.125 4 4 0 0 0-2.526 5.77 4 4 0 0 0 .556 6.588A4 4 0 1 0 12 18zM12 5a3 3 0 1 1 5.997.125 4 4 0 0 1 2.526 5.77 4 4 0 0 1-.556 6.588A4 4 0 1 1 12 18zM12 5v13',
  work: 'M3 7h18v13H3zM8 7V4h8v3M3 13h18',
  apps: 'M7 2h10v20H7zM11 18h2',
  backup: 'M2 12h20M5.45 5.11 2 12v6a2 2 0 0 0 2 2h16a2 2 0 0 0 2-2v-6l-3.45-6.89A2 2 0 0 0 16.76 4H7.24a2 2 0 0 0-1.79 1.11zM6 16h.01M10 16h.01',
  watch: 'M2 12s3.5-7 10-7 10 7 10 7-3.5 7-10 7S2 12 2 12zM12 9a3 3 0 1 0 0 6 3 3 0 1 0 0-6',
  home: 'M3 10 12 3l9 7v11H3zM9 21v-6h6v6',
  clean: 'M12 3l1.9 5.1L19 10l-5.1 1.9L12 17l-1.9-5.1L5 10l5.1-1.9zM19 16l.8 2.2L22 19l-2.2.8L19 22l-.8-2.2L16 19l2.2-.8z',
  other: 'M12 2a10 10 0 1 0 0 20 10 10 0 1 0 0-20',
};
export const UI = {
  stars: 'M12 3l1.9 5.1L19 10l-5.1 1.9L12 17l-1.9-5.1L5 10l5.1-1.9z',
  cards: 'M3 4h7v7H3zM14 4h7v7h-7zM3 15h7v5H3zM14 15h7v5h-7z',
  close: 'M6 6l12 12M18 6L6 18',
  back: 'M15 18l-6-6 6-6',
  chev: 'M9 18l6-6-6-6',
  clock: 'M12 7v5l3 2M12 3a9 9 0 1 0 0 18 9 9 0 0 0 0-18',
  steps: 'M8 6h13M8 12h13M8 18h13M3 6h.01M3 12h.01M3 18h.01',
  why: 'M9 18h6M10 22h4M12 2a7 7 0 0 0-4 12.7V17h8v-2.3A7 7 0 0 0 12 2z',
  gift: 'M21 16V8l-9-5-9 5v8l9 5zM3.3 7 12 12l8.7-5M12 22V12',
};
// a step's picture, by the name hub/plainwords.py gives it
export const STEP = {
  ai: UI.stars,
  bell: 'M18 8a6 6 0 0 0-12 0c0 7-3 9-3 9h18s-3-2-3-9M13.7 21a2 2 0 0 1-3.4 0',
  mic: 'M12 2a3 3 0 0 0-3 3v7a3 3 0 0 0 6 0V5a3 3 0 0 0-3-3zM19 10v2a7 7 0 0 1-14 0v-2M12 19v3',
  git: 'M6 3v12M18 9a3 3 0 1 0 0-6 3 3 0 0 0 0 6zM6 21a3 3 0 1 0 0-6 3 3 0 0 0 0 6zM18 9a9 9 0 0 1-9 9',
  sync: 'M21 12a9 9 0 0 1-15 6.7L3 16M3 12a9 9 0 0 1 15-6.7L21 8M21 3v5h-5M3 21v-5h5',
  web: 'M12 2a10 10 0 1 0 0 20 10 10 0 1 0 0-20M2 12h20M12 2a15 15 0 0 1 0 20M12 2a15 15 0 0 0 0 20',
  check: 'M20 6 9 17l-5-5',
  disk: ICON.backup,
  file: 'M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8zM14 2v6h6',
  clock: UI.clock,
  gear: 'M4 6h9M17 6h3M15 4v4M4 12h3M11 12h9M9 10v4M4 18h11M19 18h1M17 16v4',
};
// the factory map's parts, by the name web/factory.json gives them (web/factory.js)
export const PART = {
  chat: 'M21 12a8 8 0 0 1-11.6 7.1L4 20l1-4.6A8 8 0 1 1 21 12z',
  tasks: 'M4 3h16v18H4zM8 12l3 3 5-6',
  agent: ICON.agents,
  merge: STEP.git,
  cards: 'M7 7h13v13H7zM4 16V4h12',
  back: 'M9 14 4 9l5-5M4 9h10a6 6 0 0 1 0 12h-3',
  plug: 'M9 2v6M15 2v6M6 8h12v3a6 6 0 0 1-12 0zM12 17v5',
  flag: 'M5 22V4M5 4h13l-3 4 3 4H5',
  shield: 'M12 2l9 4v6c0 5-4 9-9 10-5-1-9-5-9-10V6z',
  hand: 'M9 11V5a2 2 0 0 1 4 0v6M13 10a2 2 0 0 1 4 0v2M17 12a2 2 0 0 1 3 1.7V16a6 6 0 0 1-6 6h-1.5a6 6 0 0 1-4.7-2.3L4 14.5a1.8 1.8 0 0 1 2.7-2.3L9 14',
  compass: 'M12 2a10 10 0 1 0 0 20 10 10 0 1 0 0-20M16 8l-2.5 5.5L8 16l2.5-5.5z',
  you: 'M12 11a4 4 0 1 0 0-8 4 4 0 0 0 0 8zM4 21a8 8 0 0 1 16 0',
  queue: 'M4 6h16M4 12h16M4 18h9',
  broom: ICON.clean,
  check: STEP.check,
  pause: 'M12 2a10 10 0 1 0 0 20 10 10 0 1 0 0-20M10 9v6M14 9v6',
  gate: 'M4 21V5M20 21V5M4 9h16M4 15h16M9 9v6M15 9v6',
  stop: 'M12 2a10 10 0 1 0 0 20 10 10 0 1 0 0-20M5 5l14 14',
  rule: 'M4 5h16M4 12h10M4 19h7M16 17l2 2 4-5',
  live: 'M12 13a1 1 0 1 0 0-2 1 1 0 0 0 0 2zM8 8a6 6 0 0 0 0 8M16 8a6 6 0 0 1 0 8M5 5a10 10 0 0 0 0 14M19 5a10 10 0 0 1 0 14',
  terminal: 'M3 4h18v16H3zM7 9l3 3-3 3M13 15h4',
  again: STEP.sync,
  copy: 'M8 8h12v12H8zM16 8V4H4v12h4',
  spark: UI.stars,
  send: 'M5 12h14M13 6l6 6-6 6',
  server: 'M3 4h18v7H3zM3 13h18v7H3zM7 7.5h.01M7 16.5h.01',
  crack: 'M12 3 2 21h20zM12 10v5M12 18h.01',
  open: 'M14 4h6v6M20 4l-9 9M18 14v6H4V6h6',
  up: 'M3 17l6-6 4 4 8-8M14 7h7v7',
  gear: STEP.gear,
};
// the Cards view's columns: what a job is for (hub/featuremap.py ROLE_RULES)
export const ROLE = {
  collects: ['Collects', 'M12 3v12M7 10l5 5 5-5M5 21h14'],
  works: ['Does work', 'M14.7 6.3a4 4 0 0 0-5.4 5.4L3 18l3 3 6.3-6.3a4 4 0 0 0 5.4-5.4l-2.6 2.6-2.4-.6-.6-2.4z'],
  serves: ['Serves you', 'M3 4h18v12H3zM8 20h8M12 16v4'],
  keeps: ['Keeps safe', 'M12 2l9 4v6c0 5-4 9-9 10-5-1-9-5-9-10V6z'],
  tells: ['Tells you', 'M18 8a6 6 0 0 0-12 0c0 7-3 9-3 9h18s-3-2-3-9M13.7 21a2 2 0 0 1-3.4 0'],
};
// a job's state in words: [class, headline]
export const STATE = {
  ok: ['ok', 'Healthy'], running: ['run', 'Working now'], bad: ['bad', 'Failing'], down: ['down', 'Its machine is off'],
  missing: ['quiet', 'Not seen running'], asleep: ['quiet', 'Its machine is asleep'], unwatched: ['quiet', 'No live check'],
  off: ['off', 'Off on purpose'],
};

export const icon = (d, size = 16, cls = '') => s('svg', { width: size, height: size, viewBox: '0 0 24 24', fill: 'none', stroke: 'currentColor',
  'stroke-width': 1.9, 'stroke-linecap': 'round', 'stroke-linejoin': 'round', 'aria-hidden': 'true', class: cls || null }, s('path', { d }));
export const giveIcon = (t) => icon(/phone|alarm/i.test(t) ? STEP.bell : /Beacon|site|page|app|wall/i.test(t) ? ROLE.serves[1] : /copy|snapshot|GitHub/i.test(t) ? ROLE.keeps[1]
  : /log|report|transcript/i.test(t) ? STEP.file : STEP.check, 16);

