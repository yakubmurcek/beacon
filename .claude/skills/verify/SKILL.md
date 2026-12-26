---
name: verify
description: Use before calling a Beacon web change done - runs a throwaway hub on a free port with demo data and screenshots the pages you changed (--pages takes a comma-separated list).
---

# Verify a Beacon page against a throwaway hub

Never touch the live hub (port 4829). Use a free port 8791-8799 (`ss -ltn "sport = :8791"`).

Run steps 1-4 in ONE Bash call: shell variables don't carry between calls, and the PID stays in your own temp dir.

1. Start (own DB in a temp dir): `D=$(mktemp -d); echo "$D"; USAGE_PORT=8791 USAGE_DB=$D/usage.db TASKS_TOKEN=demo USAGE_TOKEN=demo python3 hub/server.py > $D/hub.log 2>&1 & P=$!; sleep 3`
2. Seed made-up data: `TASKS_TOKEN=demo HUB=http://127.0.0.1:8791 python3 scripts/demo.py` (5 tasks, 3 decisions).
3. Phone (390 px) and desktop: `node scripts/ui_states.mjs http://127.0.0.1:8791 $D/shots full --pages /tasks`
   (Playwright is installed; it saves screenshots and each page's visible text).
4. Stop: `kill $P`.

Then read the PNGs in `$D/shots`, and try one failing case (an empty or wrong input) for the part you changed.

Notes: `/tasks` and `/tasks.html` both serve the page; reads need no token. Rows are drawn by JS,
so plain curl shows no rows; use the browser.
