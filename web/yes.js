// One yes finishes them (task 2764): the finished changes only he may allow, on top of Decisions. One at a time, or all
// of them with ticks when he asks for that; his passkey signs exactly what is written here, and the merge gate does the rest (hub/owneryes.py, client/yesgate.py).
// What is shown and what is signed come from the same item: never draw a word here that is not in it.
import { ago, api, h, keepFresh, s, snap, toast } from './shared.js';
import { loadProjectColors } from './names.js';
import { projPill } from './qdeck.js';
import { signedText } from './yes-text.js';

/** @typedef {{url: string, changes: string, head: string, title: string, says: string, pick: string, pick_why: string, risk: string,
 *   area: string, review: string, checks: number, files: number, lines: number, seen: number, state: string, note: string, since: number}} Item */
/** @typedef {{url: string, title: string, says: string, at: number, live: string}} Done */
/** @typedef {{id: string, key: string, rp: string, origin: string}} Key */
/** @typedef {{repos: Record<string, {items: Item[], done: Done[], paused: string, at: number}>, keys: Key[],
 *   yeses: {yes: {items: Item[], at: number}, back?: string[]}[], nos: {url: string, changes: string}[],
 *   offer: {code: string, pr?: string, note?: string} | null}} View */

const ICONS = {
  finger: '<path d="M12 11v3a9 9 0 0 1-1.2 4.5"/><path d="M8.5 20.5A12 12 0 0 0 9 14v-3a3 3 0 0 1 6 0v2"/><path d="M15 17a17 17 0 0 1-.8 4"/><path d="M5.5 17A9 9 0 0 0 6 14v-3a6 6 0 0 1 11-3.3"/><path d="M18 11v2a22 22 0 0 1-.4 4"/>',
  check: '<path d="m5 12 5 5L20 7"/>',
  eye: '<path d="M2 12s3.5-7 10-7 10 7 10 7-3.5 7-10 7S2 12 2 12z"/><circle cx="12" cy="12" r="3"/>',
  no: '<path d="m6 6 12 12"/><path d="M18 6 6 18"/>',
  shield: '<path d="M12 3 5 6v5c0 5 3 8.500 7 10 4-1.500 7-5 7-10V6z"/>',
  rocket: '<path d="M12 15 9 12c1-5 4-9 11-9 0 7-4 10-9 11z"/><path d="M9 12H5l2-4h4"/><path d="M12 15v4l4-2v-4"/><path d="M5 16c-1.500 1-2 5-2 5s4-.5 5-2"/>',
  fix: '<path d="M14.500 6.500a4 4 0 0 0 5 5L11 20a2.800 2.800 0 0 1-4-4z"/>',
};
/** @param {keyof typeof ICONS} name */
const ico = (name) => s('svg', { class: 'ti', viewBox: '0 0 24 24', fill: 'none', stroke: 'currentColor', 'stroke-width': '2.2',
  'stroke-linecap': 'round', 'stroke-linejoin': 'round', 'aria-hidden': 'true', html: ICONS[name] });
/** @type {Record<string, {icon: keyof typeof ICONS, word: string}>} */
const PICKS = { merge: { icon: 'check', word: 'Merge' }, look: { icon: 'eye', word: 'Look first' }, dont: { icon: 'no', word: "Don't" } };

const MY_CODE = 'yes.code';  // the code of the passkey made here, worked out here: the hub's word for it proves nothing
const box = /** @type {HTMLElement} */ (document.getElementById('yes'));
/** @type {{view: View | null, ticks: Map<string, boolean>, saying: string, busy: boolean, more: boolean, one: string, sig: string}} */
const st = { view: null, ticks: new Map(), saying: '', busy: false, more: false, one: '', sig: '' };

const b64 = (/** @type {ArrayBuffer} */ raw) => btoa(String.fromCharCode(...new Uint8Array(raw))).replace(/\+/g, '-').replace(/\//g, '_').replace(/=+$/, '');
const bytes = (/** @type {string} */ text) => Uint8Array.from(atob(text.replace(/-/g, '+').replace(/_/g, '/')), (c) => c.charCodeAt(0));
const random = (/** @type {number} */ n) => crypto.getRandomValues(new Uint8Array(n));
const secure = () => isSecureContext && !!navigator.credentials;
const https = () => (window.BEACON?.hub?.https || '').replace(/\/$/, '');
const project = (/** @type {string} */ slug) => slug.split('/').pop() || slug;
const words = (/** @type {number} */ n, /** @type {string} */ one) => `${n} ${one}${n === 1 ? '' : 's'}`;

/** @returns {{slug: string, item: Item}[]} */
const all = () => Object.entries(st.view?.repos || {}).flatMap(([slug, r]) => r.items.map((item) => ({ slug, item })));
/** He said yes to this very content and did not take it back (the gate's own word follows with its next pass). A yes the
 * gate has seen and did not take (`seen`) counts no more. */
const agreed = (/** @type {Item} */ i) => i.state !== 'fixing'
  && (st.view?.yeses || []).some((y) => y.yes.at > (i.seen || 0) && !(y.back || []).includes(i.url) && y.yes.items.some((x) => x.url === i.url && x.changes === i.changes));
const asks = (/** @type {Item} */ i) => i.state !== 'fixing' && !agreed(i) && !refused(i);
const refused = (/** @type {Item} */ i) => (st.view?.nos || []).some((n) => n.url === i.url && n.changes === i.changes);
const open = () => all().filter(({ item }) => asks(item));
const idOf = (/** @type {Item} */ i) => `${i.url} ${i.changes}`;
/** A yes covers only what stands on his screen: one change, or all of them once he taps "See all". The one stays until
 * it is settled, so a refresh never swaps it for another under his finger. */
function shown() {
  const waiting = open();
  if (st.more) return waiting;
  const one = waiting.find((x) => idOf(x.item) === st.one) || waiting[0];
  st.one = one ? idOf(one.item) : '';
  return one ? [one] : [];
}
const single = () => shown().length === 1;
/** The only change on the screen needs no tick: the button under it is about that one. */
const ticked = (/** @type {Item} */ i) => single() || (st.ticks.get(idOf(i)) ?? i.pick === 'merge');

/** What a passkey failure means for him. */
function why(/** @type {unknown} */ e) {
  if (e instanceof DOMException && e.name === 'NotAllowedError') return 'Not confirmed. Nothing was sent.';
  return e instanceof Error ? e.message : String(e);
}

async function act(/** @type {() => Promise<string>} */ run) {
  st.busy = true;
  paint();
  try { toast(await run()); } catch (e) { toast(why(e)); }
  st.busy = false;
  await load();
  paint();
}

async function sayYes() {
  const items = shown().map((x) => x.item).filter(ticked);
  const yes = { at: Math.floor(Date.now() / 1000), nonce: b64(random(16).buffer),
    items: items.map(({ url, changes, head, title, says, pick, pick_why, area, review }) => ({ url, changes, head, title, says, pick, pick_why, area, review })) };
  const mine = (st.view?.keys || []).filter((k) => k.origin === location.origin);
  const challenge = await crypto.subtle.digest('SHA-256', new TextEncoder().encode(signedText(yes)));
  const got = /** @type {PublicKeyCredential} */ (await navigator.credentials.get({ publicKey: { challenge, rpId: mine[0]?.rp,
    userVerification: 'required', allowCredentials: mine.map((k) => ({ type: 'public-key', id: bytes(k.id) })) } }));
  const r = /** @type {AuthenticatorAssertionResponse} */ (got.response);
  await api('/api/yes/say', { yes, proof: { id: b64(got.rawId), client: b64(r.clientDataJSON), auth: b64(r.authenticatorData), signature: b64(r.signature) } });
  return `Yes to ${words(items.length, 'change')}. The rest happens by itself.`;
}

async function makeKey() {
  const name = window.BEACON?.owner?.name || 'Owner';
  const got = /** @type {PublicKeyCredential} */ (await navigator.credentials.create({ publicKey: { challenge: random(32), rp: { id: location.hostname, name: 'Beacon' },
    user: { id: random(16), name, displayName: name }, pubKeyCredParams: [{ type: 'public-key', alg: -7 }],
    authenticatorSelection: { userVerification: 'required', residentKey: 'preferred' } } }));
  const key = /** @type {AuthenticatorAttestationResponse} */ (got.response).getPublicKey();
  if (!key) throw new Error('This device made no usable key. Try your phone.');
  const device = /iPhone|iPad|Macintosh|Windows|Android/.exec(navigator.userAgent)?.[0] || 'device';
  const hash = new Uint8Array(await crypto.subtle.digest('SHA-256', key));
  const code = [...hash.slice(0, 4)].map((x) => x.toString(16).padStart(2, '0')).join('').toUpperCase();
  localStorage.setItem(MY_CODE, `${code.slice(0, 4)}-${code.slice(4)}`);
  await api('/api/yes/key', { id: b64(got.rawId), key: b64(key), rp: location.hostname, origin: location.origin, device });
  return 'Made. One last step: your Merge click.';
}

// ------------------------------------------------------------------ drawing

/** The button that needs his face or finger; a page without https can't ask for it, so there it is a link to one that can. */
function confirmButton(/** @type {string} */ label, /** @type {() => Promise<string>} */ run, disabled = false) {
  if (secure()) return h('button', { class: 'yes-go', disabled: disabled || st.busy, onclick: () => act(run) }, ico('finger'), label);
  return h('a', { class: 'yes-go', href: `${https()}/decisions` }, ico('finger'), 'Open the secure page');
}

function sayNo(/** @type {Item} */ i) {
  const note = h('input', { placeholder: 'What should change? (optional)', 'aria-label': 'What should change', enterkeyhint: 'send' });
  const send = () => { st.saying = ''; void act(async () => { await api('/api/yes/no', { url: i.url, note: note.value.trim() }); return 'Stopped. Its agent hears why.'; }); };
  note.addEventListener('keydown', (/** @type {KeyboardEvent} */ e) => { if (e.key === 'Enter' && !e.isComposing) send(); });
  return h('div', { class: 'yes-no' }, note, h('button', { class: 'yes-btn', onclick: send }, 'Send no'),
    h('button', { class: 'yes-btn', onclick: () => { st.saying = ''; paint(); } }, 'Cancel'));
}

function proof(/** @type {Item} */ i) {
  return h('p', { class: 'yes-proof' }, h('span', { class: 'chip', title: i.risk }, ico('shield'), i.area),
    h('span', { class: `chip ${i.review === 'Reviewed' ? 'ok' : 'warn'}` }, ico(i.review === 'Reviewed' ? 'check' : 'eye'), i.review),
    h('span', { class: 'chip' }, ico('check'), words(i.checks, 'check')));
}

function stateLine(/** @type {Item} */ i) {
  if (i.state === 'fixing') return h('p', { class: 'yes-state' }, ico('fix'), i.note);
  if (refused(i)) return h('p', { class: 'yes-state' }, ico('no'), 'You said no. It leaves the list with the next look.');
  if (agreed(i)) return h('p', { class: 'yes-state go' }, ico('rocket'), i.state === 'going' ? 'Being checked on the newest version, then it goes live' : 'Your yes is in, it waits its turn');
  return i.note ? h('p', { class: 'yes-state warn' }, ico('eye'), i.note) : null;
}

function row(/** @type {{slug: string, item: Item}} */ { slug, item: i }) {
  const asking = asks(i);
  const pick = PICKS[i.pick] || PICKS.look;
  const tick = asking && !single() && h('input', { type: 'checkbox', checked: ticked(i), 'aria-label': `Yes to ${i.title}`,
    onchange: (/** @type {Event} */ e) => { st.ticks.set(idOf(i), /** @type {HTMLInputElement} */ (e.currentTarget).checked); paint(); } });
  return h('li', { class: `yes-row${asking ? '' : ' settled'}${asking && single() ? ' alone' : ''}` },
    h('label', { class: 'yes-main' }, tick || (!asking && h('span', { class: 'yes-dot', 'aria-hidden': 'true' })),
      h('span', { class: 'yes-text' }, h('strong', {}, i.title), h('span', { class: 'yes-says' }, i.says))),
    ...[asking && h('p', { class: `yes-pick ${i.pick}` }, h('b', {}, ico(pick.icon), pick.word), i.pick_why), stateLine(i), asking && proof(i),
      st.saying === i.url ? sayNo(i) : h('p', { class: 'yes-links' }, projPill(project(slug)),
        h('a', { href: i.url, target: '_blank', rel: 'noopener' }, 'See the change'),
        asking && h('button', { onclick: () => { st.saying = i.url; paint(); /** @type {HTMLElement | null} */ (box.querySelector('.yes-no input'))?.focus(); } }, 'Not this one'),
        agreed(i) && h('button', { onclick: () => act(async () => { await api('/api/yes/back', { url: i.url }); return 'Taken back.'; }) }, 'Take back'))].filter(Boolean));
}

function doneList() {
  const done = Object.values(st.view?.repos || {}).flatMap((r) => r.done).sort((a, b) => b.at - a.at);
  if (!done.length) return null;
  const bad = (/** @type {Done} */ d) => !['', 'live', 'it goes live with the next pass'].includes(d.live);
  return h('details', { class: 'yes-done', open: done.some(bad) }, h('summary', {}, ico('rocket'), `${words(done.length, 'change')} finished with your yes`),
    h('ul', {}, ...done.map((d) => h('li', { class: bad(d) ? 'bad' : '' }, h('a', { href: d.url, target: '_blank', rel: 'noopener' }, d.title),
      h('span', {}, bad(d) ? `Merged, not live: ${d.live}` : `${d.live === 'live' ? 'Live' : 'Merged'} ${ago(d.at)}`)))));
}

/** Before the first list: his passkey, made with one tap and trusted by his own Merge click. */
function setUp() {
  const offer = st.view?.offer;
  const head = h('div', { class: 'yes-head' }, h('h2', {}, ico('finger'), offer?.code === localStorage.getItem(MY_CODE) ? 'One click left' : 'Finish risky changes with one yes'));
  if (offer && offer.code !== localStorage.getItem(MY_CODE)) {
    return [head, h('p', { class: 'yes-state warn' }, ico('eye'), `A key with the code ${offer.code} waits, and it was not made on this device. Finish it on the device that made it. If that was not you, merge nothing.`),
      confirmButton('Use this device instead', makeKey)];
  }
  if (offer?.note) return [head, h('p', { class: 'yes-state warn' }, ico('eye'), offer.note), confirmButton('Set it up again', makeKey)];
  if (offer) {
    return [head, h('p', { class: 'yes-lead' }, 'Merge the change below only if its title ends with ', h('b', { class: 'yes-code' }, offer.code), '. From then on your face or finger is the yes.'),
      offer.pr ? h('a', { class: 'yes-go', href: offer.pr, target: '_blank', rel: 'noopener' }, ico('check'), 'Open it and press Merge')
        : h('p', { class: 'yes-state' }, ico('rocket'), 'It is being prepared, up to 10 minutes. This page shows it by itself.')];
  }
  return [head, h('p', { class: 'yes-lead' }, 'Tick finished changes here, confirm once with your face or finger, and they go live by themselves. No agent can do that for you.'),
    confirmButton('Set it up on this device', makeKey)];
}

function yesLabel(/** @type {Item | undefined} */ first, /** @type {number} */ chosen) {
  if (single()) return first?.pick === 'merge' ? 'Yes, finish it' : 'Yes, finish it anyway';
  return chosen ? `Yes to ${chosen}` : 'Tick what may go';
}

function theList() {
  const waiting = open(), now = shown(), chosen = now.filter((x) => ticked(x.item)).length;
  const urls = new Set(waiting.map((x) => x.item.url)), rest = all().filter((x) => !urls.has(x.item.url));
  const paused = [...new Set(Object.values(st.view?.repos || {}).filter((r) => r.items.length && r.paused).map((r) => r.paused))];
  const elsewhere = secure() && !(st.view?.keys || []).some((k) => k.origin === location.origin);
  return [now.length > 0 && h('div', { class: 'yes-head' }, h('h2', {}, ico('finger'), single() ? 'Ready for your yes' : `${words(waiting.length, 'change')} ready for your yes`)),
    ...paused.map((p) => h('p', { class: 'yes-state warn' }, ico('eye'), p)),
    now.length > 0 && h('ul', { class: 'yes-list' }, ...now.map(row)),
    now.length > 0 && h('div', { class: 'yes-foot' }, elsewhere ? h('a', { class: 'yes-go', href: `${st.view?.keys[0]?.origin}/decisions` }, ico('finger'), 'Open the secure page')
      : confirmButton(yesLabel(now[0]?.item, chosen), sayYes, !chosen),
      waiting.length > 1 && h('button', { class: 'yes-btn', onclick: () => { st.more = !st.more; paint(); } }, st.more ? 'One at a time' : `${waiting.length - 1} more after this. See all`)),
    rest.length > 0 && h('ul', { class: 'yes-list' }, ...rest.map(row)), doneList(), st.view?.offer && h('div', { class: 'yes-offer' }, ...setUp())];
}

function paint() {
  const v = st.view;
  const here = ['', '#', '#/'].includes(location.hash);
  const parts = !v || !here ? [] : (v.keys.length ? theList() : setUp()).filter(Boolean);
  box.replaceChildren(.../** @type {Node[]} */ (parts));
  box.hidden = !parts.length;
}

async function load() {
  /** @type {View} */
  let view;
  try { view = await api('/api/yes'); } catch { return; }  // the page's own error line speaks for the hub
  if (st.saying || st.busy) return;  // what is signed is what is drawn: nothing new behind a page that can't redraw now
  st.view = view;
  snap.set('yes', view);
  const sig = JSON.stringify(st.view);
  if (sig !== st.sig) { st.sig = sig; paint(); }
}

addEventListener('hashchange', paint);
keepFresh(load, 20000, () => !st.saying && !st.busy);
st.view = snap.get('yes');  // what it showed last time, at once; a yes to an item that changed since is refused by the hub
if (st.view) paint();
void loadProjectColors().then(paint);
/** The first answer is drawn: the deck under it waits for this on a first visit, so it does not jump. */
export const drawn = load();
