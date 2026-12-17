#!/usr/bin/env bash
# forbidden-values pre-commit hook: pre-commit passes the staged file paths.
#
# `.forbidden-values`, at the repository root, lists the values this public
# repository must never hold, such as the VPS IP, the OVH service name and the
# account IDs: one value per line, `#` starts a comment line. It is git-ignored
# and only the maintainer has it, so the hook does nothing when it is absent,
# which is always the case in CI.
#
# The hook refuses a file whose name or content holds one of the values (fixed
# string, case-insensitive), and never prints the value. A commit made with
# --no-verify skips it, until `task merge` (#4) gates the merge.
set -euo pipefail

root="$(git rev-parse --show-toplevel)"
values="$root/.forbidden-values"

[[ -e "$values" ]] || exit 0

# Fails for a tracked file, a file that is not ignored, and a git error alike.
if ! git -C "$root" check-ignore -q -- .forbidden-values; then
  echo ".forbidden-values must stay untracked and git-ignored: keep it in .gitignore, and run git rm --cached .forbidden-values if it is tracked" >&2
  exit 1
fi

# One value per line: trailing whitespace (with the \r of a CRLF ending) and
# leading whitespace trimmed, comment and blank lines dropped.
patterns="$(sed -e 's/^[[:space:]]*//' -e 's/[[:space:]]*$//' -e '/^#/d' -e '/^$/d' "$values")"

# An empty pattern would match every file.
[[ -n "$patterns" ]] || exit 0

status=0
for file in "$@"; do
  if grep -qiF -e "$patterns" <<<"$file"; then
    echo "forbidden-values: a staged file name holds a value from .forbidden-values (the name is not printed)" >&2
    status=1
    continue
  fi

  rc=0
  grep -qiF -e "$patterns" -- "$file" || rc=$?
  case "$rc" in
    0)
      echo "forbidden-values: $file holds a value from .forbidden-values" >&2
      status=1
      ;;
    1) ;;
    *)
      echo "forbidden-values: cannot read $file" >&2
      status=1
      ;;
  esac
done

exit "$status"
