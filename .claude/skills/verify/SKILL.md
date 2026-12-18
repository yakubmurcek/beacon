---
name: verify
description: How to run a throwaway Beacon hub and check that a page (e.g. Tasks) renders real rows.
---

# Verify a Beacon page against a throwaway hub

Never touch the live hub (port 4829). Use a free port 8791-8799 (`ss -ltn "sport = :8791"`).

1. Start (own DB in a temp dir, stop it later by PID):
   `D=$(mktemp -d); USAGE_PORT=8791 USAGE_DB=$D/usage.db TASKS_TOKEN=demo USAGE_TOKEN=demo python3 hub/server.py > $D/hub.log 2>&1 & echo $! > /tmp/verify_hub_pid`
2. Seed made-up data: `TASKS_TOKEN=demo HUB=http://127.0.0.1:8791 python3 scripts/demo.py` (5 tasks, 3 decisions).
3. Look at phone (390 px) and desktop: `node scripts/ui_states.mjs http://127.0.0.1:8791 $D/shots full --pages /tasks`
   (Playwright is installed; it saves screenshots and each page's visible text). Read the PNGs, and try one failing case
   (an empty or wrong input) for the part you changed.
4. Stop: `kill $(cat /tmp/verify_hub_pid)`.

Notes: `/tasks` and `/tasks.html` both serve the page; reads need no token. Rows are drawn by JS,
so plain curl shows no rows; use the browser. Home screen shows "Agents are on it" rows (4 of 5 demo tasks;
the rest are on the Projects tab).
