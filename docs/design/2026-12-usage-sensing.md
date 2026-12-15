# Design note: Beacon learns from how its owner uses it

Status: accepted in direction 2026-12-14; layer 2 (the collector) is the focus now. Task 2496.

## 1. Problem

Beacon grew one request at a time: six tabs, about twenty pages, and on each page cards, rows and buttons that were
added because they were asked for once. Nobody knows which of them the owner actually uses. On the phone, where he
uses Beacon most, some parts take a fifth of the screen and are, by his account, never touched (his example: the
add-task form; agents file tasks, he never does).

Today this cannot be checked, because **no usage history exists**:

- the hub's request log keeps only `POST /api/ingest` (`hub/server.py`, `log_message`), not page loads;
- Caddy in front of it writes no access log;
- `Tasks.create` takes an `author` but does not store it, so "he never added a task by hand" cannot be proven
  for the past (agents and his browser both write through the same API);
- the only signal of his own is the feedback pen (`web/feedback.js`): 8 uses, all on 2026-11-23 and 11-24, and a
  short tap memory in `localStorage` (`hub.fb.taps`) that is sent only with a feedback note.

**Goal.** Three layers, each useful on its own and each built only after the one below it works:

1. **Map**: every page part has a stable name, and Beacon shows the list of its features (what exists, on which
   page, since when).
2. **Sense**: a small collector records the owner's own use of those parts (visits, time, what was on screen, taps,
   signs of struggle), phone and desktop apart, and Beacon shows it.
3. **Adapt**: from that data, Beacon proposes changes to the layout (demote, fold, move down, make compact), applies
   the ones he accepts, keeps a history of every change and undoes any of them in one tap, to the exact state before.

**Not goals.** No deletion of pages or features by the system, ever: removal stays a human call on a task. No
tracking of anyone but the owner. No eye tracking. No third-party analytics service: the data stays on his machines
(his rule: raw inputs are the asset).

## 2. What others already know

| Source | What it teaches | Taken |
|---|---|---|
| PostHog autocapture, heatmaps, session replay (rrweb) | Capture every click with its element path automatically; replay is the richest signal but heavy (full DOM snapshots) | Auto-capture of taps on named parts; **no** replay now (storage and noise for one user), revisit after layer 2 |
| Microsoft Clarity "insights" | Rage clicks, dead clicks, quick backs and excessive scrolling are the cheap, reliable struggle signals | All four, same definitions |
| Findlater & McGrenere, CHI 2004, static vs adaptive vs adaptable menus; Gajos et al., AVI 2006, design space of adaptive UIs | Interfaces that rearrange themselves are disliked when the change is unpredictable or frequent; users accept **adaptable** (they confirm) and **split** designs (the frequent part promoted, the full original still there in a stable place) | Changes are proposed, not silent; nothing moves out of its place without a stable "More" where the full original still sits; at most one change per page per week |
| Feature flags (OpenFeature, LaunchDarkly) | Ship every variant in the code, switch which one is live as data; a rollback is a flag flip, not a deploy | Rollback design in section 6 |

PostHog was considered both ways. Self-hosted: about 20 services (ClickHouse, Kafka, Redis …), 8 GB RAM as the
practical floor, while the hub server has 3.7 GB and already uses swap. PostHog Cloud: free at this volume (1M events
and 5k replays a month as of 2026-12), and it would give replay and heatmaps at once, but the raw data would live in a
third-party app (against the owner's keep-raw-inputs rule unless exported), and its events know CSS selectors, not
the named parts and layout forms that layer 3 needs. So the collector is our own; PostHog Cloud replay can be added
beside it later if the owner wants recordings. One user's events are a few thousand rows a day: a table is enough.

## 3. Layer 1: the feature map

- Every meaningful part of a page carries `data-ux="<page>.<part>"`, e.g. `tasks.add`, `tasks.filters`,
  `team.your-asks`, `decisions.deck`. A part is something a person would name: a card, a form, a row of chips, a
  button that does one thing. Not every `div`.
- One registry, `web/ux-map.js` (later the TS contracts package), lists each part once: id, label in plain words,
  page, kind (`card | form | control | list | nav`), whether it may ever be adapted (`fixed: true` for the header,
  Decisions deck, anything safety-related), and the forms it can take (section 6).
- A check (`tests/test_ux_map.py`, in `scripts/check`) fails when a `data-ux` in the HTML or JS has no registry
  entry, or an entry no longer exists on any page. One source, enforced by a check, not by instructions.
- The map is a page in Beacon (section 7), so he and every agent see all features in one place. This also serves
  the TS migration's "features nobody uses are listed for the owner after the cut-over" (its section 11) with data
  instead of guesses.

## 4. Layer 2: the collector

### What is recorded

| Signal | How | Phone | Desktop |
|---|---|---|---|
| Page view and time on page | navigation + Page Visibility API (time counts only while visible and focused) | yes | yes |
| What was on screen ("where he looks") | IntersectionObserver on each `data-ux` part: seconds at least half visible. A proxy: real gaze cannot be measured, and this says what was *shown*, not *read* | yes | yes |
| Taps and clicks | one listener on `document`, resolved to the nearest `data-ux` ancestor | yes | yes |
| Scroll depth | deepest point reached per view | yes | yes |
| Hover dwell | pointer resting on a part > 600 ms | no (no hover on touch) | his call, section 9 |
| Struggle | rage tap (3+ taps on one spot in 1 s), dead tap (tap with no navigation, DOM change or request within 1 s), quick back (left a page within 5 s of opening it), ⌘K search that opened nothing | yes | yes |
| Nav path | from which page to which | yes | yes |
| Part size and place | per view: each part's height and its share of the first screen, for the layer-3 engine | yes | yes |

Every event carries: time, page, part, device class (`phone` / `desktop` by viewport and pointer), theme, build
(git commit of `web/`) and the active form of each adaptable part on the page, so a later number is always tied to
the layout he actually saw.

### Only his use counts

- The browser sends events only when `navigator.webdriver` is false (agents' Playwright screenshots set it).
- Agents driving his own Chrome (Claude in Chrome) pass both checks; the first day's data held such visits
  (2026-12-15). `tasks hook-gate` notes each Beacon page such a call opens (`POST /api/ux/agent`) and the hub leaves
  out the tab that opened it (every event carries its tab id).
- The hub stores an event only when the caller's tailnet identity is his own login (the whois path in
  `hub/whois.py`), **not** the agent token that `task_writer()` also accepts.
- The TV wall (`/lighthouse/dashboard`) and the Lighthouse kiosk are tagged `ambient` and kept apart: a screen that
  is on all day would swamp every dwell number.
- Known gap: Money (`/budget`) and Lighthouse pages do not load `web/hub.js`, so they are not covered until their
  header copy loads the collector too (a second step, not the first build).

### Transport and storage

- `web/ux.js`, loaded by `web/hub.js` on every hub page, buffers events and sends them in batches with
  `navigator.sendBeacon('/api/ux', …)` every 15 s and on `pagehide`. Offline: kept in `localStorage`, capped,
  sent later. Cost on the page: one passive listener and one observer, measured before shipping (the "7 s load is a
  bug" rule).
- `POST /api/ux` takes a JSON array, validated against one schema (in `ts/packages/contracts` as a Zod schema and
  mirrored by the Python handler until the cut-over, so both hubs accept the same body). The TS migration's
  rule applies: the old hub serves it now; it moves with the API.
- Storage: one append-only table `ux_events` (raw, kept forever, per his data rule) and a daily roll-up
  `ux_daily(part, device, day, views, seconds_seen, taps, struggles)` that the page reads. A few thousand rows a
  day: years fit in a few hundred MB.
- The feedback pen's tap memory (`hub.fb.taps`) becomes a read of the same buffer: one tap log, not two.

### Is it working

- The page shows a health line: events in the last 24 h, last event, from which devices. Zero events for 24 h
  while the server answered his pages raises a notice in the inbox (the `notify` path), like every other job.
- The nightly roll-up is a job, so it shows on `/machines` with its schedule on the Jobs tab (`hub/limits.py`).
  It calls no model.

## 5. Layer 3: adapting the layout

Built only after **14 days** of data on both devices. Until then, layer 2's page is the product.

### When a part counts as unused

All must hold, per device separately:

- it was on screen at least 20 times in the window (a part he never scrolled to is "unseen", which is a different
  finding: it may be placed too low, not unwanted);
- he tapped it 0 times in 14 days (a control), or it was on screen under 2 s per view on average (a card he
  scrolls past);
- it is not `fixed` in the registry;
- no change was made to that page in the last 7 days.

"Hard to reach" is found the other way: a part he taps often that is below the fold, a ⌘K search that keeps
looking for one page, quick backs between two pages that always come in a pair.

### What a change can do

Only switch a part between the forms its registry entry lists, written by a developer ahead of time:
`full` (today's), `compact` (e.g. the add-task form becomes one "+ Task" button that opens it), `folded` (under a
"More" row that stays in the same place on the page), `lower` (moved below the page's main list). Never hidden with
no way back on the page, never deleted.

### A smarter engine than fixed thresholds (owner, 2026-12-14)

The thresholds above are the floor for what may be *considered*, not the decision. The engine should weigh the
part's screen cost (share of the first screen it takes, per device), trends (use falling or rising), how its use
moves with other parts and pages (a part used only right after another), the struggle signals around it, and how
past proposals of the same kind were answered. Design deferred until layer 2 has data; noted so layer 2 records
what such an engine needs (part size and position on screen per view, not only taps).

### Proposed, never silent (owner, 2026-12-14)

The analyzer turns findings into proposal cards on Decisions, one card per change, with the numbers that
led to it ("Add task: on screen 212 times in 14 days on the phone, tapped 0 times, 18 % of the first screen") and a
before/after picture. He answers Apply or Keep. Nothing applies by itself (his call 2026-12-14).

## 6. History and one-tap undo

- The live form of each part is **data**: a table `ux_forms(part, device, form, since, change_id)`. Pages read it
  with the page's first request (from `/config.js`, so there is no blink on load) and render that form.
- Every change is a row in `ux_changes`: part, device, form before, form after, reason, the evidence numbers,
  who decided (him or an auto rule), when, and the build.
- **Undo sets the form back to the row's "before" form**: one write, no git revert, no agent, no merge conflict,
  and the exact state before returns on the next reload. Undo is itself a row, so the history never loses anything.
- Use as an automatic signal: if he opens a folded part or uses a compact one more than a few times within a week,
  the history row says so and proposes undoing it.
- What *does* need code: a new form for a part (say a compact add-task button). That is an ordinary PR, reviewed
  and merged like any other; it ships inactive. The data layer only ever switches between forms that are already
  in the code. This is what keeps rollback clean: switching forms never touches code, and code changes never
  switch forms by themselves.
- The registry check (section 3) also fails when a `ux_forms` row names a form the code no longer has, so a
  removed form cannot leave a page broken.

## 7. What he sees in Beacon

One place in the nav (`scripts/nav.py`), "Usage map" under System (his call, section 9), with three views:

- **Map**: every page and its parts as a picture of the page, each part tinted by how much it is used, with the
  numbers on the part itself (no legend). Phone and desktop side by side. Parts never seen are marked as such.
- **Changes**: the history, newest first: what changed, why, the numbers before and after, his 👍 / 👎, and the
  Undo button on each row.
- **Health**: events in the last 24 h, devices, the roll-up's last run, what is not covered yet.

Its numbers are a Labs source (`hub/labs.py`), so he can ask "what do I never use on the phone?".

## 8. Did it help

- Per change, before and after, on that page and device: time from opening the page to his first action, scroll
  depth, quick backs, and how often he opens the part's new place. Shown on the history row after 7 days.
- His 👍 / 👎 on each row; a 👎 proposes the undo.
- The feedback pen stays the place for words; its use is too rare (8 notes in 3 weeks) to be the only measure.

## 9. His calls

1. Decided 2026-12-14: changes are only proposed, he applies them.
2. Desktop hover tracking: on (pick: on, it is the "where my cursor is" he asked for) or off.
3. Keep raw events forever (pick, his data rule) or a year.
4. Where the page lives: System > "Usage map" (pick) or its own tab.

## 10. Plan

| Step | What | Done when |
|---|---|---|
| 1 | Feature map: `data-ux` on every hub page, registry, drift check, the Map view listing features | check green; every page's parts listed in Beacon |
| 2 | Collector: `web/ux.js`, `POST /api/ux`, tables, his-devices-only filter, health line, roll-up job on /machines | a day of his real use visible; a Playwright run and the TV wall leave no trace in it |
| 3 | 14 days of collection, nothing adapts | the Map view reads true to him |
| 4 | Forms and history: `ux_forms`, `ux_changes`, Undo; the first compact form (add task) built inactive | Undo restores the exact page, checked by screenshot at 390 px and desktop |
| 5 | Weekly analyzer and proposal cards | first proposals on Decisions with their numbers |
| 6 | Money and Lighthouse covered | their header loads the collector |

## 11. Risks

| Risk | Plan |
|---|---|
| Agents' traffic counted as his | tailnet login + `navigator.webdriver`; a test fires a headless visit and expects no row |
| The collector slows pages | one passive listener, one observer, batched sends; measured at 390 px before and after |
| A part judged unused only because it is placed too low | "unseen" is its own finding, never a demotion |
| The layout keeps moving under him | one change per page per week, a stable "More" place, proposals first |
| The TS move leaves two collectors | one schema in the contracts package, the endpoint moves with the API |
| Rare but important parts demoted (backups, alarms) | `fixed: true` in the registry; the alarm path never adapts |
