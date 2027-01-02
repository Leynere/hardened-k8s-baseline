#!/usr/bin/env bash
# forbidden-values pre-commit hook: pre-commit passes the staged file paths.
#
# `.forbidden-values`, at the repository root, lists the values this public
# repository must never hold, such as the VPS IP, the OVH service name and the
# account IDs: one value per line, a line starting with `#` is a comment, and
# nothing may follow a value (a `#` or whitespace inside a line refuses every
# commit, since an inline comment would make the value match nothing). Save it
# as plain UTF-8 text (a UTF-8 BOM and CRLF line endings are accepted). It is
# git-ignored and only the maintainer has it, so the hook does nothing when it
# is absent, which is always the case in CI. In a linked worktree (`git
# worktree add`), which never has the ignored file, the hook reads the list of
# the main checkout, so commits made there are checked too.
#
# The hook refuses a file whose name or content (for a symlink, its link text,
# without following it) holds one of the values (fixed string,
# case-insensitive), and never prints the value. It refuses every
# commit when the list is tracked or not ignored, or when it is not UTF-8 (a
# UTF-16 list, which Windows PowerShell 5.1 writes with `>` or `Out-File`,
# would otherwise match nothing). A commit made with --no-verify skips it:
# `task merge` runs it again before it signs, on the message, the
# author and the committer too.
set -euo pipefail

root="$(git rev-parse --show-toplevel)"
values="$root/.forbidden-values"

# A linked worktree shares the main checkout's git directory, so its hooks run
# here too, but its own root never holds the git-ignored list: fall back to
# the main checkout's, next to the common `.git` directory.
if [[ ! -e "$values" ]]; then
  common="$(git rev-parse --path-format=absolute --git-common-dir)"
  if [[ "${common##*/}" == .git && -e "${common%/*}/.forbidden-values" ]]; then
    root="${common%/*}"
    values="$root/.forbidden-values"
  fi
fi

[[ -e "$values" ]] || exit 0

# Fails for a tracked file, a file that is not ignored, and a git error alike.
if ! git -C "$root" check-ignore -q -- .forbidden-values; then
  echo ".forbidden-values must stay untracked and git-ignored: keep it in .gitignore, and run git rm --cached .forbidden-values if it is tracked" >&2
  exit 1
fi

# A UTF-16 or UTF-32 byte order mark, or any NUL byte, means an encoding the
# hook cannot read: every value would silently match nothing.
bom="$(LC_ALL=C head -c 2 -- "$values" | od -An -tx1 | tr -d ' \n')"
if [[ "$bom" == "fffe" || "$bom" == "feff" ]] ||
  [[ "$(LC_ALL=C tr -d '\000' <"$values" | wc -c)" -ne "$(wc -c <"$values")" ]]; then
  echo "forbidden-values: .forbidden-values is not UTF-8 text (UTF-16 or NUL bytes found): save it as UTF-8, for example with Set-Content -Encoding UTF8 in PowerShell" >&2
  exit 1
fi

# One value per line: a UTF-8 BOM on the first line, trailing whitespace (with
# the \r of a CRLF ending) and leading whitespace trimmed.
trimmed="$(LC_ALL=C sed -e $'1s/^\xef\xbb\xbf//' -e 's/^[[:space:]]*//' -e 's/[[:space:]]*$//' "$values")"

# A value followed by an inline comment, or by anything after whitespace,
# would become a pattern that matches nothing: refuse it, naming only the line.
bad="$(LC_ALL=C awk '!/^#/ && /[#[:space:]]/ { printf "%s%d", sep, NR; sep = ", " }' <<<"$trimmed")"
if [[ -n "$bad" ]]; then
  echo "forbidden-values: .forbidden-values has a # or whitespace after a value on line(s) $bad, so the value would match nothing: put one value alone on each line, and comments on their own lines starting with #" >&2
  exit 1
fi

# Comment and blank lines dropped.
patterns="$(LC_ALL=C sed -e '/^#/d' -e '/^$/d' <<<"$trimmed")"

# An empty pattern would match every file.
[[ -n "$patterns" ]] || exit 0

status=0
for file in "$@"; do
  if grep -qiF -e "$patterns" <<<"$file"; then
    echo "forbidden-values: a staged file name holds a value from .forbidden-values (the name is not printed)" >&2
    status=1
    continue
  fi

  # Git commits a symlink as its link text: check that text, and never follow
  # the link to whatever file it points at.
  rc=0
  if [[ -L "$file" ]]; then
    if target="$(readlink -- "$file")"; then
      grep -qiF -e "$patterns" <<<"$target" || rc=$?
    else
      rc=2
    fi
    what="the link target of $file"
  else
    grep -qiF -e "$patterns" -- "$file" || rc=$?
    what="$file"
  fi
  case "$rc" in
    0)
      echo "forbidden-values: $what holds a value from .forbidden-values" >&2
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
