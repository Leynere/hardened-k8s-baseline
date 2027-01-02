#!/usr/bin/env python3
"""Merges a pull request into `main`, as one commit that the maintainer signs.

  merge.py <number of the pull request> <full hash of the commit that was reviewed>

It starts from a clean `main` whose tip the maintainer's key signed, checks the
pull request, shows one squash commit, and asks. It signs that commit, pushes it to
the branch of the pull request, waits for green checks on that exact commit, then
fast-forwards `main` to it. After a stop during the wait, it gives the command that
goes on from the commit that is already signed.

The hash comes from the maintainer, and never from GitHub's answer: whoever can push
to the branch could add a commit between the review and this command.

Nothing of the branch is run or checked out before the merge: the commit is made
from git's objects, and the checks are those of `main`, in this checkout. GitHub's
API is only read, without a login, so this script cannot approve anything.
"""
import http.client
import json
import os
import re
import subprocess
import sys
import tempfile
import termios
import time
import unicodedata
import urllib.error
import urllib.request
from pathlib import Path
from typing import NamedTuple

API = "https://api.github.com"
PAUSE = 90

# PAUSE is in seconds, between two looks at the checks: without a login, GitHub
# takes 60 requests an hour. test-merge.py replaces these two lines in its copy.

ROOT = Path(__file__).resolve().parent.parent
FOUND = 3  # what gitleaks exits with on a finding: its own errors give 1
NAME = r"[A-Za-z0-9-]+/(?!\.{1,2}(?:\.git)?\Z)[A-Za-z0-9._-]+?"  # owner/name on GitHub
ORIGIN = re.compile(rf"(https://github\.com/|git@github\.com:|ssh://git@github\.com/)({NAME})(?:\.git)?")
CO_AUTHOR = re.compile(r"^[ \t]*co-authored-by:([^<>\n]*)<([^<>\n]+)>[ \t]*$", re.I | re.M)
CLOSES = re.compile(
    r"\b(?:close[sd]?|fix(?:e[sd])?|resolve[sd]?)(?::\s*|\s+)"
    r"((?:[\w.-]+/[\w.-]+)?#\d+|GH-\d+|https://github\.com/[\w.-]+/[\w.-]+/issues/\d+)",
    re.I | re.A,
)


class Stop(Exception):
    """Why the merge does not go on."""

    def __init__(self, why: str, code: int = 1):
        super().__init__(why)
        self.code = code


class PullRequest(NamedTuple):
    number: int
    title: str
    body: str
    page: str  # its address, for the maintainer
    repository: str  # owner/name of the one that holds the branch
    branch: str
    head: str  # the commit that the maintainer reviewed, and the head on GitHub


def hidden(character: str) -> bool:
    """A character that could change what the terminal shows, or that is not text."""
    return character not in "\n\t" and unicodedata.category(character) in ("Cc", "Cf", "Cs", "Zl", "Zp")


def say(text: str, end: str = "\n") -> None:
    print("".join("?" if hidden(c) else c for c in text), end=end, file=sys.stderr, flush=True)


# --- git ---


def run_git(*args: str, env: dict[str, str] | None = None, input: bytes | None = None) -> subprocess.CompletedProcess[bytes]:
    """What git prints is kept: a part of it comes from the branch or from a server."""
    return subprocess.run(
        ["git", "-c", "core.quotePath=true", "-c", "i18n.commitEncoding=UTF-8", "-c", "i18n.logOutputEncoding=UTF-8", *args],
        cwd=ROOT, env={**os.environ, "LC_ALL": "C", "GIT_NO_REPLACE_OBJECTS": "1", **(env or {})},
        input=input, stdin=subprocess.DEVNULL if input is None else None, capture_output=True,
    )


def text_of(output: bytes) -> str:
    return output.decode(errors="surrogateescape")


def git(*args: str, env: dict[str, str] | None = None, input: bytes | None = None) -> str:
    done = run_git(*args, env=env, input=input)
    if done.returncode:
        command = next(arg for arg in args if not arg.startswith("-"))
        raise Stop(f"git {command} failed: {text_of(done.stderr).strip()}")
    return text_of(done.stdout).removesuffix("\n")


def setting(name: str) -> str:
    """A value of the maintainer's git configuration, as it is written there."""
    return text_of(run_git("config", "--get", name).stdout).strip()


def fetch(*what: str) -> None:
    done = run_git("-c", "fetch.fsckObjects=true", "fetch", "--quiet", "--no-tags", "--recurse-submodules=no", *what)
    if done.returncode:
        raise Stop(f"git cannot fetch {what[-1]}: {text_of(done.stderr).strip()}")


def remote_main() -> str:
    fetch("origin", "+refs/heads/main:refs/remotes/origin/main")
    return git("rev-parse", "--verify", "refs/remotes/origin/main^{commit}")


def on_main() -> bool:
    return text_of(run_git("symbolic-ref", "--quiet", "HEAD").stdout).strip() == "refs/heads/main"


def push(address: str, *what: str) -> str:
    """Empty when the push is accepted, or what git says."""
    done = run_git("push", "--quiet", "--no-follow-tags", "--recurse-submodules=no", address, *what)
    return text_of(done.stderr).strip() or f"exit {done.returncode}" if done.returncode else ""


def tree(commit: str) -> str:
    return git("rev-parse", "--verify", f"{commit}^{{tree}}")


def signed(commit: str, fingerprint: str) -> bool:
    """The rule of ansible-pull-signed.sh, which is what the server accepts."""
    done = run_git("verify-commit", "--raw", commit)
    status = [line.split()[1:] for line in text_of(done.stderr).splitlines() if line.startswith("[GNUPG:] ")]
    # GOODSIG: not the one of a key that is expired or revoked. The last field of
    # VALIDSIG is the fingerprint of the primary key, also when a subkey signed.
    good = [fields for fields in status if fields[:1] == ["GOODSIG"]]
    valid = [fields[-1] for fields in status if fields[:1] == ["VALIDSIG"]]
    return done.returncode == 0 and len(good) == 1 and valid == [fingerprint]


# --- GitHub's API ---


class NoRedirect(urllib.request.HTTPRedirectHandler):
    """A redirect is an error: the answers come from API only."""

    def redirect_request(self, *_: object) -> None:
        return None


def limited(error: urllib.error.HTTPError) -> float | None:
    """The time at which GitHub takes requests again, when it refused one for their number."""
    if error.code not in (403, 429):
        return None
    after, reset = error.headers.get("retry-after", ""), error.headers.get("x-ratelimit-reset", "")
    if re.fullmatch(r"[0-9]{1,5}", after):
        return time.time() + int(after)
    if error.headers.get("x-ratelimit-remaining") == "0" and re.fullmatch(r"[0-9]{1,11}", reset):
        return float(reset)
    return None


def get(path: str):
    """The only way to the API in this script: a GET, without a login."""
    request = urllib.request.Request(API + path, method="GET", headers={
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
        "User-Agent": "task-merge",
    })
    while True:
        try:
            with urllib.request.build_opener(NoRedirect).open(request, timeout=30) as answer:
                return json.loads(answer.read())
        except urllib.error.HTTPError as error:
            until = limited(error)
            if until is None:
                raise Stop(f"GitHub's API answers HTTP {error.code} for {path}") from None
            say(f"GitHub's API takes no more requests for now: waiting until {time.strftime('%H:%M:%S', time.localtime(until))}.")
            time.sleep(max(1.0, until - time.time() + 1))
        except (OSError, http.client.HTTPException, ValueError) as error:
            raise Stop(f"GitHub's API cannot be read ({type(error).__name__}) for {path}") from None


def whole(path: str, key: str) -> list[dict]:
    """A list that has to fit in one page: what is not read could be a failure."""
    answer = get(f"{path}{'&' if '?' in path else '?'}per_page=100")
    if answer["total_count"] > len(answer[key]):
        raise Stop(f"GitHub's API has more than one page for {path}")
    return answer[key]


def workflow_runs(repository: str, commit: str) -> list[dict]:
    return whole(f"/repos/{repository}/actions/runs?head_sha={commit}", "workflow_runs")


def held(runs: list[dict]) -> list[str]:
    """The address of each run that waits for the maintainer's approval."""
    return [run["html_url"] for run in runs if run["status"] == "waiting" or "action_required" in (run["status"], run["conclusion"])]


def green(repository: str, commit: str) -> None:
    """Stops unless every check of this commit passed, those that `main` requires included.

    A branch can remove a job from its own workflow: so the names come from the ruleset.
    """
    required = [
        (check["context"], check.get("integration_id"))
        for rule in get(f"/repos/{repository}/rules/branches/main?per_page=100")
        if rule["type"] == "required_status_checks"
        for check in rule["parameters"]["required_status_checks"]
    ]
    if not required:
        raise Stop("the ruleset of main requires no check, so nothing says which ones have to pass")
    checks = whole(f"/repos/{repository}/commits/{commit}/check-runs", "check_runs")
    wrong = [
        f"{check['name']} ({check['conclusion'] or check['status']}) {check['html_url']}"
        for check in checks
        if (check["status"], check["conclusion"]) != ("completed", "success")
    ]
    there = {(check["name"], app) for check in checks for app in (None, (check["app"] or {}).get("id"))}
    wrong += [f"{name} (missing)" for name, app in required if (name, app) not in there]
    status = get(f"/repos/{repository}/commits/{commit}/status?per_page=100")
    if status["total_count"] and status["state"] != "success":
        wrong.append(f"the commit status ({status['state']})")
    if wrong:
        waiting = held(workflow_runs(repository, commit))
        approval = "".join(f"\n  waits for your approval: {address}" for address in waiting)
        raise Stop(f"these checks of {commit} are not green:" + "".join(f"\n  {one}" for one in wrong) + approval + "\n")


def wait_green(repository: str, commit: str) -> None:
    said = None
    while True:
        runs = workflow_runs(repository, commit)
        if waiting := held(runs):
            state = "The checks wait for your approval, which this command never gives:" + "".join(f"\n  {one}" for one in waiting)
        elif not runs:
            state = "No check has started yet."
        elif any(run["status"] != "completed" for run in runs):
            state = "The checks are running."
        else:
            return green(repository, commit)
        if state != said:
            say(state)
            said = state
        time.sleep(PAUSE)


# --- What is checked before the signature ---


def origin() -> tuple[str, str]:
    """What an address starts with, and owner/name. A fork is reached the same way."""
    found = ORIGIN.fullmatch(setting("remote.origin.url"))
    if not found:
        raise Stop("the remote `origin` is not a repository on github.com")
    return found[1], found[2]


def main_tip() -> str:
    if not on_main():
        raise Stop("main is not checked out")
    if git("status", "--porcelain", "--untracked-files=all", "--ignore-submodules=none"):
        raise Stop("the checkout is not clean")
    tip = remote_main()
    if git("rev-parse", "--verify", "HEAD^{commit}") != tip:
        raise Stop("main is not the same here and on GitHub")
    return tip


def maintainer() -> str:
    """The full fingerprint of the key that signs: a short key ID can be forged."""
    key = setting("user.signingKey")
    if not key:
        raise Stop("user.signingKey is not set in the git configuration")
    if (setting("gpg.format") or "openpgp") != "openpgp":
        raise Stop("gpg.format is not openpgp: the server and Argo CD only know GPG")
    program = setting("gpg.openpgp.program") or setting("gpg.program") or "gpg"
    try:
        done = subprocess.run([program, "--batch", "--with-colons", "--list-secret-keys", "--", key], capture_output=True)
    except OSError:
        raise Stop("gpg did not run") from None
    records = [line.split(":") for line in text_of(done.stdout).splitlines()]
    primary = [n for n, fields in enumerate(records) if fields[0] == "sec"]
    if done.returncode or len(primary) != 1:
        raise Stop(f"user.signingKey gives {len(primary)} secret keys, instead of one")
    fingerprint = next((fields[9] for fields in records[primary[0]:] if fields[0] == "fpr"), "")
    if not re.fullmatch(r"[0-9A-F]{40}", fingerprint):
        raise Stop("the fingerprint of user.signingKey is not 40 hex digits")
    return fingerprint


def pull_request(repository: str, number: int, reviewed: str) -> PullRequest:
    answer = get(f"/repos/{repository}/pulls/{number}")
    head, base = answer["head"], answer["base"]
    if answer["state"] != "open":
        raise Stop("the pull request is not open")
    if answer["draft"]:
        raise Stop("the pull request is a draft")
    if base["ref"] != "main" or base["repo"]["full_name"].lower() != repository.lower():
        raise Stop("the pull request is not for main of this repository")
    if not head["repo"]:
        raise Stop("the repository of the pull request's branch is deleted")
    source, branch = head["repo"]["full_name"], head["ref"]
    if not re.fullmatch(NAME, source) or not re.fullmatch(r"[0-9a-f]{40}", head["sha"]):
        raise Stop("GitHub's API gives a repository or a commit that is not one")
    if not re.fullmatch(r"[A-Za-z0-9._/-]+", branch):
        raise Stop(f"the name of the branch holds a character outside A-Z a-z 0-9 . _ / -: {ascii(branch)}")
    if source.lower() != repository.lower():
        if not answer["maintainer_can_modify"]:
            raise Stop('"Allow edits by maintainers" is off, so the signed commit cannot go to the fork')
    elif branch == "main":
        raise Stop("the branch of the pull request is main itself")
    if head["sha"] != reviewed:
        raise Stop(f"the head of the pull request is {head['sha']}, not HEAD, {reviewed}: review what changed first")
    return PullRequest(number, answer["title"].strip(), answer["body"] or "", answer["html_url"], source, branch, reviewed)


def details(commit: str) -> tuple[str, str, str, str]:
    """The name, the email and the date of the author, and the message."""
    name, email, date, message = git("show", "--no-patch", "--no-show-signature", "--date=raw", "--format=%an%x00%ae%x00%ad%x00%B", commit).split("\0")
    return name, email, date, message.strip()


def readable(*texts: str) -> None:
    for text in texts:
        if found := next(filter(hidden, text), None):
            raise Stop(f"the title, a message or an author holds a character that a terminal does not show: U+{ord(found):04X}")


def squash(request: PullRequest, tip: str) -> tuple[dict[str, str], str]:
    """The author and the message of the squash, as GitHub writes them in the history."""
    commits = [details(commit) for commit in git("rev-list", "--topo-order", "--reverse", f"{tip}..{request.head}").split()]
    name, email, date, only = commits[0]
    readable(request.title, *(text for commit in commits for text in commit))
    if "\n" in request.title or "\t" in request.title:
        raise Stop("the title of the pull request is not one line")
    authors: dict[str, str] = {}
    for other_name, other_email, _, message in commits:
        for co_name, co_email in [(other_name, other_email), *CO_AUTHOR.findall(message)]:
            authors.setdefault(co_email.lower(), f"Co-authored-by: {co_name.strip()} <{co_email}>")
    del authors[email.lower()]
    if len(commits) == 1:
        messages = [only.partition("\n")[2]]
    else:
        messages = [f"* {message}" for *_, message in commits]
    parts = [re.sub(r"\n{3,}", "\n\n", CO_AUTHOR.sub("", message)).strip() for message in messages]
    parts = [f"{request.title} (#{request.number})", *parts, "\n".join(authors.values())]
    author = {"GIT_AUTHOR_NAME": name, "GIT_AUTHOR_EMAIL": email, "GIT_AUTHOR_DATE": f"@{date}"}
    return author, "\n\n".join(part for part in parts if part) + "\n"


def no_secret(tip: str, commit: str) -> None:
    """gitleaks, with the rules of `main`, on what this commit adds to it."""
    # --text: git shows nothing of a file that it takes for a binary one, and a
    # single NUL byte is enough for that.
    shown = ("--text", "--no-renames", "--no-ext-diff", "--no-textconv", "--no-color")
    # gitleaks reads what its own `git log` prints, and a setting such as color.ui
    # can hide a secret from it. So it reads the commit from an empty repository,
    # which only borrows the objects of this one: no setting of the maintainer, of
    # the machine or of this clone applies there.
    env = {name: value for name, value in os.environ.items() if not name.startswith(("GITLEAKS_", "GIT_"))}
    env |= {"GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1", "GIT_ATTR_NOSYSTEM": "1", "GIT_NO_REPLACE_OBJECTS": "1", "LC_ALL": "C"}
    objects = git("rev-parse", "--path-format=absolute", "--git-path", "objects")
    with tempfile.TemporaryDirectory() as empty:
        if subprocess.run(["git", "init", "--quiet", "--bare", "--template=", empty], env=env, capture_output=True).returncode:
            raise Stop("git cannot make the empty repository that gitleaks reads")
        Path(empty, "objects", "info", "alternates").write_bytes(os.fsencode(f"{objects}\n"))
        try:
            done = subprocess.run(
                ["gitleaks", "git", "--config", ".gitleaks.toml", "--no-banner", "--no-color", "--redact", "--ignore-gitleaks-allow",
                 "--exit-code", str(FOUND), "--log-opts", " ".join((*shown, "-1", commit)), empty],
                cwd=ROOT, env=env, stdin=subprocess.DEVNULL, capture_output=True,
            )
        except OSError:
            raise Stop("gitleaks did not run") from None
    if done.returncode == FOUND:
        raise Stop(f"gitleaks finds a secret. To see where: gitleaks git --config .gitleaks.toml --redact --verbose "
                   f"--ignore-gitleaks-allow --log-opts '{' '.join((*shown, '-1', commit))}' .\n")
    # It exits with 0 when git could not read the commit: it then counts none. That
    # can be right only for a commit that adds no line.
    output = text_of(done.stderr)
    added = any(line.split("\t")[0] != "0" for line in git("diff", "--numstat", *shown, tip, commit).splitlines())
    read = re.search(r"\b([0-9]+) commits scanned", output)
    if done.returncode or re.search(r"\bERR\b", output) or not read or int(read[1]) < added:
        raise Stop("gitleaks failed")


def not_forbidden(tip: str, commit: str, message: str) -> None:
    """The hook of `main`, on the files, their names, the message, the author and the committer."""
    raw = git("diff-tree", "-r", "-z", "--raw", "--no-renames", "--no-abbrev", tip, commit).split("\0")
    files = []
    for entry, path in zip(raw[::2], raw[1::2]):
        _, mode, _, blob, status = entry.split(" ")
        if mode == "160000":
            raise Stop("the pull request adds or changes a submodule, which nothing here checks")
        if status != "D":
            files.append((path, blob))
    people = git("show", "--no-patch", "--no-show-signature", "--format=%an%n%ae%n%cn%n%ce", commit)
    with tempfile.TemporaryDirectory() as folder:
        # Numbers, and never the names of the branch, which could lead elsewhere.
        names = Path(folder, "names")
        names.write_bytes("\n".join([*(path for path, _ in files), people, message]).encode(errors="surrogateescape"))
        for n, (_, blob) in enumerate(files):
            done = run_git("cat-file", "blob", blob)
            if done.returncode:
                raise Stop("git cannot read a file of the pull request")
            Path(folder, str(n)).write_bytes(done.stdout)
        done = subprocess.run(
            ["bash", "scripts/check-forbidden-values.sh", str(names), *(str(Path(folder, str(n))) for n in range(len(files)))],
            cwd=ROOT, stdin=subprocess.DEVNULL, capture_output=True,
        )
        said = text_of(done.stderr).splitlines()
        if f"forbidden-values: {names} holds a value from .forbidden-values" in said:
            # No name then: it can be the one that holds the value.
            raise Stop("a value of .forbidden-values is in the name of a file, in the message, "
                       "or in the name or the email of the author or the committer")
        wrong = [ascii(path) for n, (path, _) in enumerate(files)
                 if f"forbidden-values: {Path(folder, str(n))} holds a value from .forbidden-values" in said]
    if wrong:
        raise Stop(f"a value of .forbidden-values is in {', '.join(wrong)}")
    if done.returncode:
        raise Stop(f"the check of .forbidden-values failed: {' '.join(said)}")
    # Where the hook looks for it: here, or in the main checkout of a worktree.
    common = Path(git("rev-parse", "--path-format=absolute", "--git-common-dir"))
    if not any((folder / ".forbidden-values").exists() for folder in (ROOT, common.parent)):
        say("There is no .forbidden-values here: nothing was checked against it.")


# --- The question, and what follows ---


def show(request: PullRequest, tip: str, commit: str, message: str) -> None:
    say(f"\nPull request: {request.page}\nReviewed commit: {request.head}\n")
    say(git("show", "--no-patch", "--no-show-signature", "--no-color", "--date=iso", commit,
            "--format=Parent:    %P%nAuthor:    %an <%ae>, %ad%nCommitter: %cn <%ce>%n"))
    # Indented, so that no line of it can pass for one of this script.
    say("".join(f"    {line}\n" for line in message.splitlines()))
    say(git("diff", "--stat=200", "--summary", "--no-color", "--no-ext-diff", "--no-textconv", tip, commit) + "\n")
    if closed := sorted(set(CLOSES.findall("\n".join((message, request.title, request.body))))):
        say(f"WARNING: this merge closes {', '.join(closed)}, by a word in the message or in the pull request.\n")


def ask(question: str) -> None:
    termios.tcflush(sys.stdin, termios.TCIFLUSH)  # what was typed before the question does not answer it
    say(f"{question} [yes/no] ", end="")
    answer = sys.stdin.buffer.readline()
    if not answer.endswith(b"\n"):
        say("")
        raise Stop("stopped", 130)
    if answer.strip() != b"yes":
        raise Stop("the answer is not yes")


def merge(number: int, reviewed: str, done: list[str]) -> None:
    """`done` gets what was done already, for the message of a stop."""
    prefix, repository = origin()
    tip = main_tip()
    fingerprint = maintainer()
    if not signed(tip, fingerprint):
        raise Stop(f"the tip of main, {tip}, is not signed by the key of user.signingKey")
    request = pull_request(repository, number, reviewed)
    address, ref = f"{prefix}{request.repository}.git", f"refs/heads/{request.branch}"
    fetch(address, ref)
    if git("rev-parse", "--verify", "FETCH_HEAD^{commit}") != request.head:
        raise Stop("the branch moved since GitHub's API gave its commit")
    # Only this hash counts from here on, and never the name of the branch.
    if run_git("merge-base", "--is-ancestor", tip, request.head).returncode:
        raise Stop(f"{request.head} does not descend from the tip of main: update the branch first")
    if tree(tip) == tree(request.head):
        raise Stop("the pull request changes nothing")

    # A squash that a run before this one signed and pushed: only the wait is left.
    goes_on = git("rev-parse", f"{request.head}^@") == tip and signed(request.head, fingerprint)
    if goes_on:
        commit = request.head
        *author, message = details(commit)
        readable(*author, message)
    else:
        green(repository, request.head)
        env, message = squash(request, tip)
        # One date for both, so that what is signed is what was shown.
        env["GIT_COMMITTER_DATE"] = f"@{int(time.time())} {time.strftime('%z')}"
        create = (tree(request.head), "-p", tip, "-F", "-")
        commit = git("commit-tree", *create, env=env, input=message.encode())
    no_secret(tip, commit)
    not_forbidden(tip, commit, message)

    show(request, tip, commit, message)
    if goes_on:
        ask("You signed this commit already. Wait for its checks, then move main to it?")
    else:
        ask(f"Sign this commit and push it to {request.repository}:{request.branch}?")
        # The passphrase prompt needs to know the terminal.
        env.setdefault("GPG_TTY", os.environ.get("GPG_TTY") or os.ttyname(sys.stdin.fileno()))
        commit = git("commit-tree", f"-S{fingerprint}", *create, env=env, input=message.encode())
        done.append("main did not move, and nothing was pushed.")
        if not signed(commit, fingerprint):
            raise Stop("the new commit is not signed by the key of user.signingKey")
        say(f"Signed: {commit}. It replaces {request.head} on {request.repository}:{request.branch}.")
        # GitHub can take the push without this command knowing it, such as on Ctrl+C.
        done.append(f"main did not move. If the pull request is at the signed commit now, `task merge PR={number} HEAD={commit}` goes on from it.")
        if refused := push(address, f"--force-with-lease={ref}:{request.head}", f"{commit}:{ref}"):
            raise Stop(f"the branch moved, or the push to it was refused: {refused}\n")
    goes_on_later = f"main did not move. Once that is solved, `task merge PR={number} HEAD={commit}` goes on from the signed commit."
    done.append(goes_on_later)

    wait_green(repository, commit)
    if remote_main() != tip:
        done.append("This command did not move main.")
        raise Stop("main moved during the wait: update the branch, and start again")
    done.append("Look at main on GitHub: this command does not know whether it moved.")
    if refused := push("origin", f"{commit}:refs/heads/main"):
        if remote_main() != commit:
            done.append(goes_on_later)
            raise Stop(f"the push to main was refused: {refused}\n")
    done.append(f"The merge is done: main is {commit} on GitHub. Only this checkout is not up to date.")
    if not on_main():
        raise Stop("main is not checked out any more")
    git("merge", "--quiet", "--ff-only", commit)
    say(f"Merged: main is {commit}.")


def main() -> int:
    done = ["Nothing was signed."]
    try:
        if len(sys.argv) != 3 or not re.fullmatch(r"[1-9][0-9]{0,8}", sys.argv[1]) or not re.fullmatch(r"[0-9a-f]{40}", sys.argv[2]):
            raise Stop("usage: task merge PR=<number> HEAD=<the 40 characters of the hash of the commit that you reviewed>", 2)
        if not sys.stdin.isatty():
            raise Stop("the question needs a terminal, and this is not one", 2)
        merge(int(sys.argv[1]), sys.argv[2], done)
    except Stop as stop:
        why = str(stop)
        say(f"{why}{'' if why.endswith(chr(10)) else '. '}{done[-1]}")
        return stop.code
    except KeyboardInterrupt:
        say(f"\nstopped. {done[-1]}")
        return 130
    return 0


if __name__ == "__main__":
    sys.exit(main())
