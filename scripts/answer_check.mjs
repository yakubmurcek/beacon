// An answer that does not reach the hub never looks sent (run by scripts/layout_check.py on its throwaway hub). Two ways
// it happens to him: the phone is offline, and the card was already answered in another tab. The page said "Sent" both
// times, and offline his typed words were gone (task 2710).
// Usage: TASKS_TOKEN=... node scripts/answer_check.mjs <hub url>
import { context, launch, MODES, VIEWS } from './browser.mjs';

const [, , HUB = 'http://127.0.0.1:4829'] = process.argv;
const WORDS = 'My own words, typed on a train';
const auth = { extraHTTPHeaders: { Authorization: `Bearer ${process.env.TASKS_TOKEN}` } };
const problems = [];
const check = (ok, what) => { if (!ok) problems.push(what); };
const browser = await launch();
const page = await (await context(browser, VIEWS[0], MODES[0], {}, auth)).newPage();
const toast = () => page.locator('#toast').innerText();
const top = () => page.locator('.deck-card').getAttribute('id');
const post = (path, body) => page.request.post(HUB + path, { data: body });

await page.goto(`${HUB}/decisions`, { waitUntil: 'load' });
await page.locator('.deck-card').waitFor();
const card = await top();
await page.route('**/answer', (r) => r.abort());
await page.locator('.deck-card .own input').fill(WORDS);
await page.keyboard.press('Enter');
await page.waitForFunction((id) => document.querySelector('#toast')?.textContent.startsWith('Not sent') && document.querySelector('.deck-card')?.id === id,
  card, { timeout: 15000 }).catch(() => {});
await page.waitForTimeout(3000);  // the leaving animation and the page's own refresh are over: neither may put another card here
check((await toast()).startsWith('Not sent'), `offline: the page says "${await toast()}"`);
check(await top() === card, 'offline: the card he answered did not come back');
check(await page.locator('.deck-card .own input').inputValue() === WORDS, 'offline: the words he typed are gone');

// The send fails only when he already writes on the next card: that one stays under his hands, and the first comes next.
await page.unroute('**/answer');
let fail = () => {};
await page.route('**/answer', (r) => { fail = () => void r.abort(); });
await page.locator('.deck-card .own input').press('Enter');
await page.waitForFunction((id) => document.querySelector('.deck-card')?.id !== id, card, { timeout: 15000 });
const second = await top();
await page.locator('.deck-card .own input').pressSequentially('For the second');
fail();
await page.waitForFunction(() => document.querySelector('#toast')?.textContent.startsWith('Not sent'), null, { timeout: 15000 }).catch(() => {});
await page.waitForTimeout(2500);
await page.keyboard.type(' card');
check(await top() === second, 'a late failed send: the card he was writing on was swapped away');
check(await page.locator('.deck-card .own input').inputValue() === 'For the second card', 'a late failed send: his words went to another card');
check((await toast()).startsWith('Not sent'), `a late failed send: the page says "${await toast()}"`);
await page.unroute('**/answer');
await page.keyboard.press('Enter');
await page.waitForFunction((id) => document.querySelector('.deck-card')?.id === id, card, { timeout: 15000 })
  .catch(() => check(false, 'a late failed send: the card that was not sent does not come next'));
check(await page.locator('.deck-card .own input').inputValue() === WORDS, 'a late failed send: the words of the first card are gone');

await post(`/api/questions/${card?.slice(1)}/answer`, { answer: 'From the other tab' });
await page.locator('.deck-card .own input').press('Enter');
await page.waitForFunction(() => document.querySelector('#toast')?.textContent.startsWith('Nothing sent'), null, { timeout: 15000 }).catch(() => {});
check((await toast()).startsWith('Nothing sent'), `answered in another tab: the page says "${await toast()}"`);
await page.waitForTimeout(2500);
check(await top() !== card, 'answered in another tab: the card is still on the deck');
await browser.close();
if (problems.length) {
  console.log(problems.join('\n'));
  process.exit(1);
}
console.log('answers ok: one that did not reach the hub never looks sent');
