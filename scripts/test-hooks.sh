#!/usr/bin/env bash
# Tests the forbidden-values hook and the gitleaks rules on scratch fixtures,
# so the guards of the public repository are checked on every pull request.
#
# Everything happens in a temporary directory, with git isolated from the
# user's and the system's configuration: a user-level ignore file could
# otherwise hide a missing `.gitignore` entry. The values are fake (TEST-NET-3
# and a made-up account ID), and the OVH service name is generated at runtime,
# so this file never holds one.
set -euo pipefail

repo="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
hook="$repo/scripts/check-forbidden-values.sh"
tmp="$(mktemp -d)"
trap 'rm -rf "$tmp"' EXIT

: >"$tmp/gitconfig"
export GIT_CONFIG_NOSYSTEM=1 GIT_CONFIG_GLOBAL="$tmp/gitconfig" XDG_CONFIG_HOME="$tmp/xdg"

ip="203.0.113.7"
account="Example-Account-ID"
failures=0

fail() {
  echo "FAIL $1"
  sed 's/^/  | /' "$tmp/out"
  failures=$((failures + 1))
}

# expect <name> <wanted exit> <command...>
expect() {
  local name="$1" want="$2" got=0
  shift 2
  "$@" >"$tmp/out" 2>&1 || got=$?
  if [[ "$got" == "$want" ]]; then
    echo "ok   $name"
  else
    fail "$name (exit $got, wanted $want)"
  fi
}

# hidden <name>: the last captured output does not show the IP.
hidden() {
  if grep -qF -- "$ip" "$tmp/out"; then
    fail "$1"
  else
    echo "ok   $1"
  fi
}

# says <name> <text>: the last captured output holds the text.
says() {
  if grep -qF -- "$2" "$tmp/out"; then
    echo "ok   $1"
  else
    fail "$1"
  fi
}

# check <file...>: runs the hook as pre-commit does, from inside the repository.
check() {
  (cd "$scratch" && bash "$hook" "$@")
}

# --- forbidden-values hook ---------------------------------------------------

scratch="$tmp/repo"
git init -q -b main "$scratch"
printf '.forbidden-values\n' >"$scratch/.gitignore"
printf 'nothing to see here\n' >"$scratch/clean.txt"
printf 'server: %s\n' "$ip" >"$scratch/leak.txt"
printf 'nothing to see here\n' >"$scratch/notes-$ip.txt"
printf 'owner: example-account-id\n' >"$scratch/case.txt"

expect "no .forbidden-values: everything passes" 0 check clean.txt leak.txt

printf '# values this repository must never hold\n\n  %s  \r\n%s\n' "$ip" "$account" >"$scratch/.forbidden-values"
expect "a clean file passes" 0 check clean.txt
expect "a value in a file's content is refused" 1 check leak.txt
hidden "the content message does not show the value"
expect "a value in a file name is refused" 1 check "notes-$ip.txt"
hidden "the file name message does not show the value"
expect "matching ignores case" 1 check case.txt

# Git commits a symlink as its link text. Windows without symlink rights
# cannot create one, so these cases run on Linux and macOS, such as in CI.
if ln -s "host_vars/$ip.yml" "$scratch/inventory.yml" 2>/dev/null && [[ -L "$scratch/inventory.yml" ]]; then
  ln -s leak.txt "$scratch/pointer.txt"
  expect "a value in a symlink's link text is refused" 1 check inventory.yml
  hidden "the link text message does not show the value"
  expect "a symlink is not followed to the file it points at" 0 check pointer.txt
  rm -f "$scratch/inventory.yml" "$scratch/pointer.txt"
else
  echo "skip symlink cases: this system cannot create symlinks"
fi

# What Windows PowerShell 5.1 writes: Set-Content -Encoding UTF8 adds a UTF-8
# BOM and CRLF endings, and `>` or Out-File write UTF-16LE with a BOM.
printf '\xef\xbb\xbf%s\r\n%s\r\n' "$ip" "$account" >"$scratch/.forbidden-values"
expect "a UTF-8 BOM and CRLF list still matches its first value" 1 check leak.txt
expect "a UTF-8 BOM and CRLF list still passes a clean file" 0 check clean.txt

utf16le() {
  local s="$1" i
  for ((i = 0; i < ${#s}; i++)); do printf '%s\0' "${s:i:1}"; done
}
{ printf '\xff\xfe'; utf16le "$ip"; printf '\r\0\n\0'; } >"$scratch/.forbidden-values"
expect "a UTF-16LE list refuses every commit" 1 check clean.txt
says "the UTF-16 message asks for UTF-8" "save it as UTF-8"
{ utf16le "$ip"; printf '\n\0'; } >"$scratch/.forbidden-values"
expect "a list with NUL bytes and no BOM refuses every commit" 1 check clean.txt

printf '# only a comment\n\n' >"$scratch/.forbidden-values"
expect "a comment-only list matches nothing" 0 check leak.txt

# An inline comment would turn the value into a pattern that matches nothing.
printf '# values\n%s  # VPS IP\n' "$ip" >"$scratch/.forbidden-values"
expect "an inline comment after a value refuses every commit" 1 check clean.txt
says "the inline comment message names the line" "on line(s) 2,"
hidden "the inline comment message does not show the value"
printf '%s\n%s\t# VPS IP\r\n' "$account" "$ip" >"$scratch/.forbidden-values"
expect "an inline comment after a tab refuses every commit" 1 check clean.txt
printf '%s#VPS\n' "$ip" >"$scratch/.forbidden-values"
expect "a # right after a value refuses every commit" 1 check clean.txt
printf '%s other\n' "$ip" >"$scratch/.forbidden-values"
expect "whitespace inside a line refuses every commit" 1 check clean.txt

: >"$scratch/.gitignore"
expect "a list that is not git-ignored refuses every commit" 1 check clean.txt
printf '.forbidden-values\n' >"$scratch/.gitignore"

git -C "$scratch" add -f .forbidden-values
expect "a tracked list refuses every commit" 1 check clean.txt
git -C "$scratch" rm -q --cached .forbidden-values

# A linked worktree shares the main checkout's hooks but never holds the
# ignored list: the hook, run from the worktree's root as pre-commit does,
# reads the main checkout's list.
printf '%s\n' "$ip" >"$scratch/.forbidden-values"
git -C "$scratch" add .gitignore clean.txt
git -C "$scratch" -c user.name=test -c user.email=test@example.invalid commit -q -m init
git -C "$scratch" worktree add -q "$tmp/linked"
printf 'server: %s\n' "$ip" >"$tmp/linked/leak.txt"
linked() {
  (cd "$tmp/linked" && bash "$hook" "$@")
}
expect "a linked worktree is checked against the main checkout's list" 1 linked leak.txt
expect "a linked worktree still passes a clean file" 0 linked clean.txt

expect "this repository ignores .forbidden-values" 0 git -C "$repo" check-ignore -q .forbidden-values

# --- gitleaks rules ------------------------------------------------------------

mkdir -p "$tmp/service" "$tmp/placeholder"
printf 'service: vps-%s.vps.ovh.net\n' 0a1b2c3d >"$tmp/service/notes.txt"
printf 'service: vps-….vps.ovh.net\n' >"$tmp/placeholder/notes.txt"

expect "gitleaks refuses an OVH service name" 1 \
  gitleaks dir --config "$repo/.gitleaks.toml" --no-banner --redact \
  --report-format json --report-path "$tmp/report.json" "$tmp/service"
if grep -qF '"ovh-vps-service-name"' "$tmp/report.json"; then
  echo "ok   the finding comes from rule ovh-vps-service-name"
else
  cp "$tmp/report.json" "$tmp/out"
  fail "the finding comes from rule ovh-vps-service-name"
fi

expect "gitleaks passes the docs placeholder" 0 \
  gitleaks dir --config "$repo/.gitleaks.toml" --no-banner --redact "$tmp/placeholder"

if ((failures > 0)); then
  echo "$failures hook test(s) failed" >&2
  exit 1
fi
echo "all hook tests passed"
