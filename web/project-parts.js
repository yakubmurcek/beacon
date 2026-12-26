// What every page that names a project shares: the way to its own page (/project, hub/project.py), its face, its milestone.
import { h } from './shared.js';

// folders that say nothing about a project (hub/studio.py LOOSE; tests/test_project.py keeps the two the same)
const LOOSE = /^\(|^(scratch|r|tmp|review|grade|\d+)$/;

/** The project's own page; null for a folder that is no project ("(home)", scratch), which has none. @param {string | null | undefined} p */
export const projectHref = (p) => (!p || LOOSE.test(p) ? null : `/project?k=${encodeURIComponent(p)}`);

/** What names a project (a title, a chip), as a link to the project's page when it has one. @param {string | null | undefined} p @param {...any} kids */
export function projectLink(p, ...kids) {
  const href = projectHref(p);
  return href ? h('a', { class: 'proj-link', href }, ...kids) : h('span', null, ...kids);
}

/** Its face: the project's own app icon or logo, else its emoji, else its initial; the tools card keeps 🧑‍💻. */
export function face(p, who = '🧑‍💻') {
  const ic = p.icon || {};
  if (ic.img) return h('span', { class: 'proj-face pic', 'aria-hidden': 'true' }, h('img', { src: ic.img, alt: '', width: '42', height: '42' }));
  return h('span', { class: `proj-face${ic.emoji ? '' : ' letter'}`, 'aria-hidden': 'true' }, ic.emoji || (p.kind === 'hq' ? who : (p.name || '?').trim().charAt(0).toUpperCase()));
}

// A milestone the project reached on the road to money (settings `stage`). Not yet out ('build') shows nothing:
// "Building v1" was jargon that said nothing (his note 2026-12-15: "useless and unecesary info").
export const STAGE = { out: '🚀 Live', players: '👥 Has players', money: '💰 Earning' };
