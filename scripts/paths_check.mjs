// What he does on Beacon, start to finish, as himself on a throwaway hub (run by scripts/layout_check.py): each path
// clicks what a person clicks, by its words, and ends on proof that it happened: what the hub now holds, or what the
// page shows him of it (docs/reference.md "User paths").
// Usage: TASKS_TOKEN=... USAGE_TOKEN=... node scripts/paths_check.mjs <hub url>
import { context, launch, MODES, open, VIEWS } from './browser.mjs';

const [, , HUB = 'http://127.0.0.1:4829'] = process.argv;
const HIM = { extraHTTPHeaders: { 'X-Forwarded-For': '100.64.0.99' } };  // scripts/hub_as_him.py knows this device
const WAIT = 20000;
const [PHONE, DESKTOP] = VIEWS;

const send = async (path, data, token = process.env.TASKS_TOKEN) => {  // what an agent or a collector posts
  const r = await fetch(HUB + path, { method: 'POST', body: JSON.stringify(data),
    headers: { 'Content-Type': 'application/json', Authorization: `Bearer ${token}` } });
  if (!r.ok) throw new Error(`${path} answered ${r.status}: ${await r.text()}`);
  return r.json();
};
const read = async (path) => (await fetch(HUB + path)).json();
const see = (place) => place.first().waitFor({ timeout: WAIT });
const gone = (place) => place.first().waitFor({ state: 'hidden', timeout: WAIT });
/** Asks the hub until `ok` holds: the page may say it a moment before the hub has it. */
const until = async (what, get, ok) => {
  let got;
  for (const end = Date.now() + WAIT; Date.now() < end; await new Promise((r) => { setTimeout(r, 200); })) {
    if (ok(got = await get())) return got;
  }
  throw new Error(`${what}: the hub has ${JSON.stringify(got)?.slice(0, 200)}`);
};
const task = async (title) => (await read(`/api/find?q=${encodeURIComponent(title)}`)).groups
  .flatMap((g) => g.hits).find((h) => h.kind === 'task' && h.title === title);
const ask = (question, options, more = {}) => send('/api/questions', { question, options, project: 'snow-game', see_none: 'made up', ...more });
const answered = async (asked, want) => {
  const kept = await until('the answer', () => read(`/api/questions/${asked.id}`), (q) => q.status !== 'open');
  if (kept.answer !== want) throw new Error(`he tapped ${want}, the hub has ${JSON.stringify(kept.answer)}`);
};
const add = async (page, line) => {
  await page.getByRole('textbox', { name: 'New task' }).fill(line);
  await page.getByRole('button', { name: 'Add', exact: true }).click();
  await see(page.getByText(/^Added to /));
};

const PATHS = [
  ['a task written in one line, found by search, and done', DESKTOP, async (page) => {
    await open(page, `${HUB}/tasks`);
    await add(page, 'Water the office plants #snow-game !1');
    const filed = await until('the new task', () => task('Water the office plants'), Boolean);
    const { project, status, priority } = await read(`/api/tasks/${filed.id}`);
    if (project !== 'snow-game' || status !== 'todo' || priority !== 1) throw new Error(`filed as ${JSON.stringify({ project, status, priority })}`);
    await page.getByRole('button', { name: /^Search/ }).click();
    await page.getByRole('combobox', { name: 'Search Beacon' }).fill('office plants');
    await page.getByRole('option', { name: /Water the office plants/ }).click();
    const panel = page.getByRole('complementary', { name: 'Task', exact: true });
    await see(panel.getByRole('heading', { name: 'Water the office plants' }));
    await panel.getByRole('button', { name: 'Done', exact: true }).click();
    await until('the finished task', () => task('Water the office plants'), (t) => t?.status === 'done');
  }],
  ['a task added by mistake and taken back', PHONE, async (page) => {
    await open(page, `${HUB}/tasks`);
    await add(page, 'Typed by mistake #snow-game');
    await page.getByRole('button', { name: 'Undo', exact: true }).click();  // at once: the offer stays 6 s
    await until('the task taken back', () => task('Typed by mistake'), (t) => t?.status === 'dropped');
  }],
  ['a decision opened from a ping and answered', PHONE, async (page) => {
    const asked = await ask('Paint the test shed green or blue?', ['Green', 'Blue']);
    await open(page, `${HUB}/decisions#/q/${asked.id}`);
    await page.getByRole('article').getByRole('button', { name: 'Blue' }).click();
    await see(page.getByText('Decided: Blue'));
    await answered(asked, 'Blue');
  }],
  ['a decision answered in the pile, and the next one up', DESKTOP, async (page) => {
    const asked = await ask('Ship the test poster today?', ['Ship it', 'Keep it'], { blocking: true });
    await open(page, `${HUB}/decisions`);
    await see(page.getByText(asked.question));
    const card = page.getByRole('article').filter({ has: page.getByRole('heading', { name: asked.question }) });
    if (!await card.isVisible()) await page.getByRole('button', { name: asked.question }).click();  // from the list beside it
    await card.getByRole('button', { name: 'Ship it' }).click();
    await answered(asked, 'Ship it');
    await gone(page.getByText(asked.question));
    await see(page.getByRole('article').getByRole('heading'));
    await page.reload();
    await see(page.getByRole('article').getByRole('heading'));
    await gone(page.getByText(asked.question));
  }],
  ['an urgent decision on top when he comes back', DESKTOP, async (page) => {
    await open(page, `${HUB}/decisions`);  // the page keeps this list and paints it first next time
    await see(page.getByRole('article').getByRole('heading'));
    const fix = await send('/api/tasks', { title: 'Test backups run again', project: 'snow-game', priority: 1,
      body: '## Goal\nx\n## Done-test\ny\n## Steps\n1. z' });
    const asked = await ask('Plug the test disk back in?', ['Plugged in', 'Not now'], { blocking: true, task_id: fix.id });
    await ask('Tidy the test shelf?', ['Tidy', 'Leave it'], { blocking: true });  // newer, and no task of it is urgent
    await open(page, `${HUB}/decisions`);
    await see(page.getByRole('article').getByRole('heading', { name: asked.question }));
    await page.getByRole('article').getByRole('button', { name: 'Plugged in' }).click();
    await answered(asked, 'Plugged in');
  }],
  ['the card a link names, not the one on top', DESKTOP, async (page) => {
    const asked = await ask('Rename the test drawer?', ['Rename', 'Leave it']);
    await ask('Lock the test cupboard?', ['Lock it', 'Leave it'], { blocking: true });  // stands above it
    await open(page, `${HUB}/decisions`);  // the page keeps this list and paints it first next time
    await see(page.getByRole('article').getByRole('heading'));
    await open(page, `${HUB}/decisions?new=${asked.id}`);
    await see(page.getByRole('article').getByRole('heading', { name: asked.question }));
    await page.getByRole('article').getByRole('button', { name: 'Rename' }).click();
    await answered(asked, 'Rename');
  }],
  ['a mail he fixes on its card before it goes out', PHONE, async (page) => {
    const asked = await ask('Send the test mail to the guests?', ['Send', 'Skip'], { draft: 'Hi all,\nsee you on Monday.' });
    await open(page, `${HUB}/decisions#/q/${asked.id}`);
    await page.getByRole('textbox', { name: 'The text that goes out' }).fill('Hi all,\nsee you on Tuesday.\n');
    await page.getByRole('article').getByRole('button', { name: 'Send', exact: false }).first().click();
    await see(page.getByText('The text as you left it'));
    await answered(asked, 'Send');
    const { draft_final } = await read(`/api/questions/${asked.id}`);
    if (draft_final !== 'Hi all,\nsee you on Tuesday.\n') throw new Error(`the hub kept ${JSON.stringify(draft_final)}`);
  }],
  ['an alarm that shows, and goes once it is fixed', PHONE, async (page) => {
    const alarm = { key: 'job:devbox:systemd:backup', title: '🔴 devbox: backup keeps failing' };
    await send('/api/notify', { ...alarm, level: 'urgent' });
    await open(page, `${HUB}/inbox#/broken`);
    await see(page.getByRole('button', { name: 'Backup keeps failing on devbox' }));
    await send('/api/notify', { key: `${alarm.key}:ok`, title: '🟢 fixed: devbox: backup keeps failing', level: 'inbox' });
    await page.reload();
    await see(page.getByRole('link', { name: 'Earlier' }));
    await gone(page.getByRole('button', { name: 'Backup keeps failing on devbox' }));
    await page.getByRole('link', { name: 'Earlier' }).click();
    await see(page.getByRole('button', { name: 'Backup works again on devbox' }));
  }],
  ['a week of usage that adds up, and one project of it', DESKTOP, async (page) => {
    // Opus 5.5 list price, $4 in and $20 out per million: Snow Game $2 now and $1 a day and a half ago (so its
    // week is not its day), another project $1
    const call = (id, project, hours, input, output) => ({ id, project, input, output, agent: 'Claude Code', kind: 'call',
      session: `Claude Code:${id}`, model: 'claude-opus-5-5', ts: Date.now() / 1000 - hours * 3600 });
    await send('/api/ingest', { machine: 'devbox', events: [call('now', 'snow-game', 0, 250000, 50000),
      call('before', 'snow-game', 36, 0, 50000), call('other', 'habit-app', 36, 0, 50000)] }, process.env.USAGE_TOKEN);
    await until('the project list', () => read('/api/meta'), (m) => m.options.project.includes('snow-game'));  // held 10 s
    await open(page, `${HUB}/usage`);
    await gone(page.getByRole('heading', { name: 'No data yet' }));
    await page.getByRole('button', { name: '7 days' }).click();
    const total = page.locator('#kpis');
    await see(total.getByText('$4.00'));
    await page.getByRole('combobox', { name: 'Project' }).selectOption({ label: 'Snow Game' });
    await see(total.getByText('$3.00'));
    await gone(total.getByText('$4.00'));
  }],
];

const browser = await launch();
let bad = 0;
for (const [name, view, walk] of PATHS) {
  const ctx = await context(browser, view, MODES[0], {}, HIM);
  const page = await ctx.newPage();
  const broke = [];
  page.on('pageerror', (e) => broke.push(`the page broke: ${e.message}`));
  try {
    await walk(page);
  } catch (e) {
    const shown = await page.locator('main').innerText({ timeout: 2000 }).catch(() => '(no page)');
    broke.unshift(e.message, `the page then showed: ${shown.replace(/\s+/g, ' ').slice(0, 400)}`);
  }
  if (broke.length) {
    bad++;
    console.log(`path "${name}" (${view.name}, at ${page.url().replace(HUB, '')}):\n  ${broke.join('\n  ')}`);
  }
  await ctx.close();
}
await browser.close();
if (bad) process.exit(1);
console.log(`paths ok: ${PATHS.length} walked start to finish`);
