#!/usr/bin/env bash
# The Stop check for a session without the owner's ~/.claude (a cloud session): settings.json runs the shared
# ~/.claude/hooks/check-on-stop.sh when it is there and this otherwise. From claude.dev, "Rethinking Claude Code best
# practices": exit 2 sends Claude back with the output. It gives up after three tries on the same change; while the
# change keeps moving, Claude Code itself lets go after eight blocks in a row (CLAUDE_CODE_STOP_HOOK_BLOCK_CAP).
# Cloud only: a hook runs outside the sandbox.
set -uo pipefail
[[ "${CLAUDE_CODE_REMOTE:-}" = "true" ]] || exit 0
cd "${CLAUDE_PROJECT_DIR:-.}" || exit 2
[[ -n "$(git status --porcelain)" ]] || exit 0  # nothing uncommitted: a question-only turn costs nothing
# Counted per change, so one that was given up on never spends the tries of the next.
change="$({ git diff HEAD; git ls-files -o --exclude-standard -z | xargs -0 -r sha256sum; } | sha256sum | cut -c1-16)"
tries="$(git rev-parse --absolute-git-dir)/stop-check-tries"
read -r seen n 2>/dev/null < "$tries" || true
[[ "${seen:-}" = "$change" ]] || n=0
if [[ "$n" -ge 3 ]]; then
  echo "The check still fails after 3 tries on this change: letting the session end." >&2
  exit 0
fi
if out="$(STOP_CHECK=1 bash scripts/check --fast 2>&1)"; then
  rm -f "$tries"
  exit 0
fi
echo "$change $((n + 1))" > "$tries"
printf 'scripts/check --fast failed. Fix it before you finish, or say plainly why it fails:\n%s\n' "$(tail -n 30 <<<"$out")" >&2
exit 2
