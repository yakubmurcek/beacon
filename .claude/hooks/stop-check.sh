#!/usr/bin/env bash
# Stop hook: Claude can't end a turn with this repo's fast check red.
# Exit 0 lets it stop; exit 2 sends stderr back to Claude and it keeps working.
# Runs only when the checkout differs from origin/main (a chat-only turn costs nothing) and only once per
# tree (a passing tree is remembered). Gives up after 3 red runs in a row for one session, so a check that
# can't go green ends the turn with a warning instead of looping. CI and the merge gate still run everything.
set -u
input=$(cat)
cd "${CLAUDE_PROJECT_DIR:-.}" || exit 0
git rev-parse --git-dir >/dev/null 2>&1 || exit 0

changed=$( { git diff --name-only origin/main...HEAD 2>/dev/null; git status --porcelain | cut -c4-; } | sort -u)
[ -z "$changed" ] && exit 0

state="$(git rev-parse --git-dir)/stop-check"
mkdir -p "$state"
tree=$(git stash create 2>/dev/null || true)
tree=${tree:-$(git rev-parse HEAD)}
tree=$(git rev-parse "$tree^{tree}")
# New files are not in that tree: add their contents to the key.
tree=$( { echo "$tree"; git ls-files --others --exclude-standard -z | xargs -0 -r sha1sum; } | sha1sum | cut -c1-40)
[ -f "$state/pass-$tree" ] && exit 0

session=$(printf '%s' "$input" | python3 -c 'import json,sys; print(json.load(sys.stdin).get("session_id","x"))' 2>/dev/null || echo x)
tries_file="$state/tries-$session"
tries=$(cat "$tries_file" 2>/dev/null || echo 0)

if out=$(scripts/check --fast 2>&1); then
  rm -f "$tries_file"
  touch "$state/pass-$tree"
  exit 0
fi

tries=$((tries + 1))
echo "$tries" > "$tries_file"
if [ "$tries" -ge 3 ]; then
  rm -f "$tries_file"
  echo '{"systemMessage": "scripts/check --fast is still red after 3 tries; say so in your reply, do not call this done."}'
  exit 0
fi
{
  echo "scripts/check --fast is red (try $tries of 3). Fix the code, never the check; then finish."
  printf '%s\n' "$out" | tail -40
} >&2
exit 2
