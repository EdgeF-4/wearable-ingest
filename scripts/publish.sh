#!/usr/bin/env sh
# Local release preflight only. Publishing is deliberately an explicit owner
# action performed with the owner's preferred authenticated workflow.
set -eu

repo_root=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)
cd "$repo_root"

git diff --check
test -z "$(git status --porcelain)" || {
  echo "release preflight failed: worktree is not clean" >&2
  exit 1
}
test -f README.md
test -f LICENSE

echo "local release preflight passed"
echo "no remote was created, changed, or contacted"
