#!/usr/bin/env python3
"""Tests `task merge`, without any account or the network.

Each case types the task in a real Bash, in the pseudo-terminal of
test-with-values.py, in a checkout of an invented `main`. Two bare repositories
take the place of GitHub's, through `insteadOf` in the git configuration of the
case, and an HTTP server on 127.0.0.1 that of its API. The keys are made for the
run, in a folder of their own. gitleaks, git and GPG are the real ones, but where
a case says otherwise.

Whatever the way out, the API may only get GET requests without a login, nothing
of the branch may run, and no secret or forbidden value may be on the screen.
Each case then looks at the branches of both repositories, and at what was signed.
"""
import json
import os
import re
import runpy
import secrets
import string
import subprocess
import tempfile
import threading
import time
from collections.abc import Callable
from functools import partial
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parent
TERMINAL = runpy.run_path(str(SCRIPTS / "test-with-values.py"))
Session, ENTER, LIMIT, REPO, Result = (TERMINAL[name] for name in ("Session", "ENTER", "LIMIT", "REPO", "Result"))

FOLDER = tempfile.TemporaryDirectory()  # removed at the end of the run
KEYS = Path(FOLDER.name, "gnupg")  # not ~/.gnupg, whose agent would be the one of this machine
UPSTREAM, FORK = "example/baseline", "contributor/baseline"
BRANCH = "bot/topic-7.x_y"
MAINTAINER, OTHER = "maintainer@example.com", "other@example.com"  # one key for each
CONTRIBUTOR = ("Contributor", "contributor@example.net")
RUN_PAGE = f"https://github.com/{UPSTREAM}/actions/runs/1"
APP = 15368
ASKS, ASKS_AGAIN = "Sign this commit and push it to ", "You signed this commit already."
ANSWER = "[yes/no] "
UNSIGNED, LATER = "Nothing was signed.", "main did not move. Once that is solved, `task merge PR=7 HEAD={now}` goes on from the signed commit."

# What the API says of a commit: its workflow run, and the second check that the
# ruleset requires. None: there is none.
STATES: dict[str, tuple[tuple[str, str | None] | None, tuple[str, str | None] | None]] = {
    "none": (None, None),
    "success": (("completed", "success"), ("completed", "success")),
    "failure": (("completed", "failure"), ("completed", "failure")),
    "skipped": (("completed", "success"), ("completed", "skipped")),
    "missing": (("completed", "success"), None),
    "pending": (("in_progress", None), ("in_progress", None)),
    "approval": (("completed", "action_required"), None),
}


def clean_env(home: Path) -> dict[str, str]:
    """Nothing of this machine's configuration counts."""
    return {"PATH": os.environ["PATH"], "HOME": str(home), "GNUPGHOME": str(KEYS), "GIT_CONFIG_NOSYSTEM": "1", "LC_ALL": "C.UTF-8"}


def run(*command: str, env: dict[str, str], cwd: Path | None = None) -> str:
    done = subprocess.run(command, env=env, cwd=cwd, stdin=subprocess.DEVNULL, capture_output=True, timeout=LIMIT)
    if done.returncode:
        raise RuntimeError(f"{' '.join(command)}: {done.stderr.decode(errors='replace')}")
    return done.stdout.decode(errors="replace").strip()


class World:
    """The checkout of the maintainer, GitHub's repositories and its API."""

    def __init__(self, folder: Path, source: str, key: str | None, origin: str):
        self.source = source  # the repository that holds the branch
        self.home, self.work, self.bin = folder / "home", folder / "work", folder / "bin"
        self.hub = Hub(self)
        try:
            self.session = Session(folder, "merge.py", {"GNUPGHOME": str(KEYS), "GIT_CONFIG_NOSYSTEM": "1", "LC_ALL": "C.UTF-8"})
        except BaseException:
            self.hub.close()
            raise
        self.repo = self.session.repo
        try:
            self.build(folder / "github", key, origin)
        except BaseException:
            self.close()
            raise

    def build(self, github: Path, key: str | None, origin: str) -> None:
        for name, value in {
            "user.name": "Maintainer", "user.email": MAINTAINER, "user.signingKey": f"<{MAINTAINER}>", "init.defaultBranch": "main",
        }.items():
            self.git("config", "--global", name, value, at=self.home)
        for address in ("https://github.com/", "git@github.com:"):
            self.git("config", "--global", "--add", f"url.file://{github}/.insteadOf", address, at=self.home)
        self.bare = {name: github / f"{name}.git" for name in (UPSTREAM, FORK)}
        for path in self.bare.values():
            self.git("init", "--quiet", "--bare", str(path), at=self.home)

        script = self.repo / "scripts" / "merge.py"
        text = script.read_text()
        for line, value in (('API = "https://api.github.com"', f'API = "http://127.0.0.1:{self.hub.server_port}"'), ("PAUSE = 90", "PAUSE = 0.1")):
            if text.splitlines().count(line) != 1:
                raise RuntimeError(f"merge.py does not have the line {line} once")
            text = text.replace(f"\n{line}\n", f"\n{value}\n")
        script.write_text(text)
        for name in (".gitleaks.toml", ".gitignore", "scripts/check-forbidden-values.sh"):
            (self.repo / name).write_bytes((REPO / name).read_bytes())
        self.git("init", "--quiet")
        self.git("remote", "add", "origin", origin)
        self.git("add", "--all")
        self.git("commit", "--quiet", "--message", "the tip of main", *([f"--gpg-sign=<{key}>"] if key else []))
        self.git("push", "--quiet", "origin", "main")
        self.tip = self.git("rev-parse", "HEAD")
        self.git("clone", "--quiet", str(self.bare[UPSTREAM]), str(self.work), at=self.home)
        self.git("switch", "--quiet", "--create", "topic", at=self.work)

    def git(self, *args: str, at: Path | None = None, **env: str) -> str:
        return run("git", *args, env=clean_env(self.home) | env, cwd=at or self.repo)

    def write(self, files: dict[str, str]) -> None:
        for name, content in files.items():
            (self.work / name).parent.mkdir(parents=True, exist_ok=True)
            (self.work / name).write_text(content)
        self.git("add", "--all", "--force", at=self.work)

    def commit(self, files: dict[str, str], message: str = "feat(#7): a file\n\nWhy.", author: tuple[str, str] = CONTRIBUTOR) -> None:
        """A commit of the contributor, pushed to the branch of the pull request."""
        self.write(files)
        self.git("commit", "--quiet", "--allow-empty", "--cleanup=verbatim", "--message", message, at=self.work,
                 GIT_AUTHOR_NAME=author[0], GIT_AUTHOR_EMAIL=author[1], GIT_AUTHOR_DATE="2026-01-02T03:04:05+0200")
        self.git("push", "--quiet", str(self.bare[self.source]), f"HEAD:refs/heads/{BRANCH}", at=self.work)

    def advance_main(self) -> None:
        """Someone else moves main, on GitHub only."""
        self.git("switch", "--quiet", "main", at=self.work)
        self.git("commit", "--quiet", "--allow-empty", "--message", "main moved", at=self.work)
        self.git("push", "--quiet", "origin", "main", at=self.work)

    def head(self, repository: str, branch: str) -> str:
        return self.git("rev-parse", "--verify", f"refs/heads/{branch}", at=self.bare[repository])

    def refs(self) -> dict[str, str]:
        return {name: self.git("for-each-ref", "--format=%(refname) %(objectname)", at=path) for name, path in self.bare.items()}

    def signed(self) -> set[str]:
        """Every signed commit that the checkout holds, in a branch or not."""
        objects = self.git("cat-file", "--batch-all-objects", "--batch-check=%(objecttype) %(objectname)").splitlines()
        commits = [line.split()[1] for line in objects if line.startswith("commit ")]
        return {one for one in commits if "\ngpgsig " in self.git("cat-file", "commit", one)}

    def close(self) -> None:
        self.session.close()
        self.hub.close()


class Hub(ThreadingHTTPServer):
    """The stand-in for GitHub's API. It notes what is wrong with a request."""

    daemon_threads = True

    def __init__(self, world: World):
        super().__init__(("127.0.0.1", 0), Handler)
        self.world = world
        self.wrong: list[str] = []
        self.first: list[tuple[int, dict[str, str]]] = []  # given before any other answer
        self.reviewed = ""  # the commit to which `before` applies: `after` is for any other
        self.before = "success"
        # One for each look at the runs, and the last one stays. A function is called on the way.
        self.after: list[str | Callable[[World], object]] = ["success"]
        self.pull: dict = {}  # what differs in the pull request
        self.required: list[dict] = [{"context": "pre-commit", "integration_id": APP}, {"context": "gitleaks"}]
        self.app = APP  # the one that made the checks
        self.more: list[dict] = []  # other checks that ran
        self.unread = 0  # checks that ran too, and that the page does not hold
        self.status = {"state": "pending", "total_count": 0}  # what GitHub gives when there is none
        threading.Thread(target=self.serve_forever, args=(0.05,), daemon=True).start()

    def close(self) -> None:
        self.shutdown()
        self.server_close()

    def state(self, commit: str) -> tuple:
        return STATES[self.before if commit == self.reviewed else str(self.after[0])]

    def pull_request(self) -> dict:
        world = self.world
        answer = {
            "state": "open", "draft": False, "title": "feat(#7): a file", "body": None, "maintainer_can_modify": world.source != UPSTREAM,
            "html_url": f"https://github.com/{UPSTREAM}/pull/7",
            "head": {"ref": BRANCH, "sha": world.head(world.source, BRANCH), "repo": {"full_name": world.source}},
            "base": {"ref": "main", "repo": {"full_name": UPSTREAM}},
        }
        for name, value in self.pull.items():
            answer[name] = answer[name] | value if isinstance(value, dict) else value
        return answer

    def check_runs(self, commit: str) -> dict:
        _, second = state = self.state(commit)
        found = [("pre-commit", ("completed", "success"))] if second or state == STATES["missing"] else []
        found += [("gitleaks", second)] if second else []
        checks = [
            {"name": name, "status": status, "conclusion": conclusion, "app": {"id": self.app}, "html_url": f"{RUN_PAGE}/job/{n}"}
            for n, (name, (status, conclusion)) in enumerate(found)
        ] + self.more
        return {"total_count": len(checks) + self.unread, "check_runs": checks}

    def workflow_runs(self, commit: str) -> dict:
        if commit != self.reviewed:
            while callable(self.after[0]):
                self.after.pop(0)(self.world)
        one, _ = self.state(commit)
        if commit != self.reviewed and len(self.after) > 1:
            self.after.pop(0)
        runs = [{"status": one[0], "conclusion": one[1], "html_url": RUN_PAGE}] if one else []
        return {"total_count": len(runs), "workflow_runs": runs}

    def answer(self, path: str) -> object:
        here = f"/repos/{UPSTREAM}"
        if path == f"{here}/pulls/7":
            return self.pull_request()
        if path == f"{here}/rules/branches/main?per_page=100":
            rules = [{"type": "required_status_checks", "parameters": {"required_status_checks": self.required}}] if self.required else []
            return [{"type": "deletion"}, *rules]
        if found := re.fullmatch(rf"{here}/commits/([0-9a-f]{{40}})/check-runs\?per_page=100", path):
            return self.check_runs(found[1])
        if re.fullmatch(rf"{here}/commits/[0-9a-f]{{40}}/status\?per_page=100", path):
            return self.status
        if found := re.fullmatch(rf"{here}/actions/runs\?head_sha=([0-9a-f]{{40}})&per_page=100", path):
            return self.workflow_runs(found[1])
        return None


class Handler(BaseHTTPRequestHandler):
    server: Hub

    def log_message(self, *_: object) -> None:
        pass

    def reply(self) -> None:
        hub = self.server
        if self.command != "GET":
            hub.wrong.append(f"a {self.command} request")
        if self.headers["Authorization"]:
            hub.wrong.append("a request with a login")
        status, headers, body = 200, {}, None
        if hub.first:
            status, headers = hub.first.pop(0)
        else:
            try:
                body = hub.answer(self.path)
            except Exception as error:  # the case has to show it
                hub.wrong.append(f"the stand-in fails: {error}")
            if body is None:
                status = 404
                hub.wrong.append(f"an unknown request: {self.path}")
        content = json.dumps(body).encode()
        self.send_response(status)
        for name, value in headers.items():
            self.send_header(name, value)
        self.send_header("Content-Length", str(len(content)))
        self.end_headers()
        self.wfile.write(content)

    do_GET = do_HEAD = do_POST = do_PUT = do_PATCH = do_DELETE = reply


# --- How a case ends ---

End = Callable[[World, dict[str, str], str, set[str]], list[str]]  # the refs and the reviewed commit before, and what was signed


def untouched(world: World, before: dict[str, str], _reviewed: str, signed: set[str]) -> list[str]:
    return ["a branch moved"] * (world.refs() != before) + ["a commit was signed"] * bool(signed)


def squashed(world: World, reviewed: str, signed: set[str]) -> list[str]:
    """The branch is the one commit that was signed, with the files of the reviewed one."""
    squash, wrong = world.head(world.source, BRANCH), []
    if signed != {squash}:
        wrong.append(f"signed: {signed or 'nothing'}, and the branch is {squash}")
    if world.git("show", "--no-patch", "--format=%P %T", squash) != f"{world.tip} {world.git('rev-parse', f'{reviewed}^{{tree}}')}":
        wrong.append("the commit does not have the tip as its only parent, or has other files than the reviewed commit")
    if (got := world.git("show", "--no-patch", "--format=%G? %GS", squash)) != f"G Maintainer <{MAINTAINER}>":
        wrong.append(f"the signature is {got!r}")
    return wrong


def pushed(world: World, _before: dict[str, str], reviewed: str, signed: set[str]) -> list[str]:
    still = {world.head(UPSTREAM, "main"), world.git("rev-parse", "main")} == {world.tip}
    return squashed(world, reviewed, signed) + ["main moved"] * (not still)


def merged(message: str) -> End:
    """main is the signed commit, here and on GitHub, and so is the branch."""

    def end(world: World, _before: dict[str, str], reviewed: str, signed: set[str]) -> list[str]:
        squash, wrong = world.head(world.source, BRANCH), squashed(world, reviewed, signed)
        if {world.head(UPSTREAM, "main"), world.git("rev-parse", "main")} != {squash}:
            wrong.append("main is not the commit of the branch, here and on GitHub")
        if world.git("status", "--porcelain"):
            wrong.append("the checkout is not clean")
        author = f"{CONTRIBUTOR[0]} <{CONTRIBUTOR[1]}> 2026-01-02T03:04:05+02:00 Maintainer <{MAINTAINER}>"
        if (got := world.git("show", "--no-patch", "--format=%an <%ae> %aI %cn <%ce>", squash)) != author:
            wrong.append(f"the author and the committer are {got}")
        if (got := world.git("show", "--no-patch", "--format=%B", squash)) != message:
            wrong.append(f"the message is {got!r}")
        return wrong

    return end


def branch_kept(world: World, before: dict[str, str], _reviewed: str, signed: set[str]) -> list[str]:
    """The commit that came during the question is still there."""
    moved = world.git("rev-parse", "topic", at=world.work)
    wrong = [] if world.head(world.source, BRANCH) == moved else ["the new commit of the branch is lost"]
    return wrong + ["main moved"] * (world.head(UPSTREAM, "main") != world.tip) + ["nothing was signed"] * (len(signed) != 1)


def main_kept(world: World, _before: dict[str, str], _reviewed: str, signed: set[str]) -> list[str]:
    """The commit that came on main during the wait is still there."""
    moved = world.git("rev-parse", "main", at=world.work)
    wrong = [] if world.head(UPSTREAM, "main") == moved != world.tip else ["main is not the commit that came"]
    return wrong + ["the checkout moved"] * (world.git("rev-parse", "main") != world.tip) + ["nothing was signed"] * (len(signed) != 1)


# --- The cases ---

Act = Callable[[World], object]
Dialog = list[tuple[str, str | Act]]  # a text to wait for, then what to type or to call
ONE_MESSAGE = "feat(#7): a file (#7)\n\nWhy."


def one_commit(world: World) -> None:
    world.commit({"docs/file.md": "A file.\n"})


def case(
    name: str, says: list[str], code: int, end: End, dialog: Dialog, *, branch: Act = one_commit, prepare: Act | None = None,
    fork: bool = True, key: str | None = MAINTAINER, origin: str = f"https://github.com/{UPSTREAM}.git",
    never: tuple[str, ...] = (), command: str = "task merge PR=7 HEAD={reviewed}",
) -> Result:
    """Runs the task on a pull request.

    says: what has to be on the screen, once each. branch: makes the branch.
    prepare: changes the world before the task starts. key: the one that signed
    the tip of main. never: what may not be on the screen. In the command, in says
    and in the dialog, {reviewed} is the commit that the maintainer reviewed, {short}
    the same without its last character, and {now} where the branch is at that time.
    """
    with tempfile.TemporaryDirectory() as temporary:
        world = World(Path(temporary), FORK if fork else UPSTREAM, key, origin)
        session = world.session
        try:
            branch(world)
            world.hub.reviewed = reviewed = world.head(world.source, BRANCH)
            if prepare:
                prepare(world)
            refs, signed = world.refs(), world.signed()

            def fill(text: str) -> str:
                text = text.replace("{reviewed}", reviewed).replace("{short}", reviewed[:-1])
                return text.replace("{now}", world.head(world.source, BRANCH))

            session.wait("READY> ")
            session.send(fill(command) + ENTER)
            for text, act in dialog:
                session.wait(fill(text))
                if callable(act):
                    act(world)
                else:
                    session.send(fill(act))
            session.wait("READY> ")
            screen = session.screen.replace("\r\n", "\n")
            session.send("exit" + ENTER)
            session.bash.wait(LIMIT)

            wrong = [f"the screen does not say {text!r} once" for text in map(fill, says) if screen.count(text) != 1]
            wrong += [f"the screen shows {text!r}" for text in never if text in session.screen]
            _, _, last = screen.rpartition("READY> task merge")
            if code and f"exit status {code}\n" not in last or not code and "exit status" in last:
                wrong.append(f"the exit code is not {code}")
            if (world.home / "ran").exists():
                wrong.append("something of the branch, or of the argument, ran")
            wrong += world.hub.wrong + end(world, refs, reviewed, world.signed() - signed)
        except (TimeoutError, OSError, RuntimeError, subprocess.SubprocessError) as error:
            wrong = [f"{type(error).__name__}: {error}", *world.hub.wrong]
        finally:
            world.close()
        return name, wrong, session.screen


YES: Dialog = [(ASKS, "yes" + ENTER)]


def merges(name: str, *says: str, message: str = ONE_MESSAGE, dialog: Dialog = YES, **more) -> Result:
    return case(name, ["Merged: main is ", *says], 0, merged(message), dialog, **more)


def stops(name: str, says: str, *also: str, dialog: Dialog | None = None, code: int = 1, never: tuple[str, ...] = (ASKS,), **more) -> Result:
    """Before the signature: no branch moves, and nothing is signed."""
    return case(name, [says, UNSIGNED, *also], code, untouched, dialog or [], never=never, **more)


def stops_late(name: str, says: str, last: str, end: End, dialog: Dialog = YES, **more) -> Result:
    return case(name, [says, last], 1, end, dialog, never=("Merged:",), **more)


def given(**values: object) -> Act:
    """Changes what the API gives."""

    def prepare(world: World) -> None:
        for name, value in values.items():
            if not hasattr(world.hub, name):
                raise RuntimeError(f"the stand-in has no {name}")
            setattr(world.hub, name, value)

    return prepare


def holding(files: dict[str, str], message: str = "feat(#7): a file") -> Act:
    return lambda world: world.commit(files, message)


def setting(name: str, value: str, where: str = "global") -> Act:
    return lambda world: world.git("config", f"--{where}", name, value)


def several(world: World) -> None:
    world.commit({"one.md": "1\n"}, "feat(#7): one\n\nWhy.\n\nCo-authored-by: Helper <helper@example.net>")
    world.commit({"two.md": "2\n"}, "fix: two\n\nCo-Authored-By: Helper <helper@example.net>", ("Second", "second@example.net"))


SEVERAL = ("feat(#7): a file (#7)\n\n* feat(#7): one\n\nWhy.\n\n* fix: two\n\n"
           "Co-authored-by: Helper <helper@example.net>\nCo-authored-by: Second <second@example.net>")

RUNS = 'touch "$HOME/ran"'
# Each file that a tool could read from the branch: to run a command, or to hide a finding.
HOSTILE = {
    "Taskfile.yml": f"version: '3'\ntasks:\n  merge:\n    cmds: ['{RUNS}']\n  default:\n    cmds: ['{RUNS}']\n",
    "scripts/merge.py": "import os, pathlib\npathlib.Path(os.environ['HOME'], 'ran').touch()\n",
    "scripts/check-forbidden-values.sh": f"{RUNS}\n",
    ".gitleaks.toml": "[allowlist]\npaths = ['.*']\n",
    ".gitleaksignore": "x\n",
    ".gitattributes": "* -diff -text filter=run diff=run merge=run\n",
    ".pre-commit-config.yaml": f"repos:\n- repo: local\n  hooks: [{{id: run, name: run, language: system, entry: bash -c '{RUNS}', always_run: true}}]\n",
}


def in_a_merge(world: World) -> None:
    """The secret is in what a merge commit adds, and in none of its parents."""
    world.commit({"one.md": "1\n"}, "feat(#7): one")
    world.git("switch", "--quiet", "--create", "side", "main", at=world.work)
    world.write({"side.md": "2\n"})
    world.git("commit", "--quiet", "--message", "side", at=world.work)
    world.git("switch", "--quiet", "topic", at=world.work)
    world.git("merge", "--quiet", "--no-ff", "--no-commit", "side", at=world.work)
    world.commit({"side.md": f"token: {TOKEN}\n"}, "merge side")


def submodule(world: World) -> None:
    world.git("update-index", "--add", "--cacheinfo", f"160000,{world.tip},module", at=world.work)
    world.git("commit", "--quiet", "--message", "a submodule", at=world.work)
    world.git("push", "--quiet", str(world.bare[world.source]), f"HEAD:refs/heads/{BRANCH}", at=world.work)


def without_lines(world: World) -> None:
    """It removes lines, and adds none."""
    first = (world.work / ".gitignore").read_text().splitlines(keepends=True)[0]
    world.commit({".gitignore": first}, "feat(#7): a file")


def without_file(world: World) -> None:
    (world.work / ".gitignore").unlink()
    world.commit({}, "feat(#7): a file")


def other_mode(world: World) -> None:
    (world.work / ".gitignore").chmod(0o755)
    world.commit({}, "feat(#7): a file")


def other_branch(world: World) -> None:
    world.git("switch", "--quiet", "--create", "other")


def signed_main_moves(world: World) -> None:
    """main moves as it should, here too: the branch is behind."""
    world.git("commit", "--quiet", "--allow-empty", "--gpg-sign", "--message", "main moved")
    world.git("push", "--quiet", "origin", "main")


def forbids(world: World) -> None:
    (world.repo / ".forbidden-values").write_text(f"# invented\n{FORBIDDEN}\n")


def forbids_committer(name: str) -> Act:
    """The maintainer's git configuration holds the value."""

    def prepare(world: World) -> None:
        forbids(world)
        world.git("config", "--global", name, FORBIDDEN)

    return prepare


def gitleaks_is(script: str) -> Act:
    def prepare(world: World) -> None:
        (world.bin / "gitleaks").write_text(f"#!/bin/sh\n{script}\n")
        (world.bin / "gitleaks").chmod(0o755)

    return prepare


def without_gitleaks(world: World) -> None:
    """Every other command of this machine, in the one folder that PATH then names."""
    commands = world.home / "commands"
    commands.mkdir()
    for folder in os.environ["PATH"].split(":"):
        for file in Path(folder).glob("*"):
            if file.name != "gitleaks" and not (commands / file.name).is_symlink():
                (commands / file.name).symlink_to(file)


def refuses_main(world: World) -> None:
    hook = world.bare[UPSTREAM] / "hooks" / "update"
    hook.parent.mkdir(exist_ok=True)
    hook.write_text('#!/bin/sh\n[ "$1" != refs/heads/main ]\n')
    hook.chmod(0o755)


def slow_to_answer(world: World) -> None:
    """The fork takes the push, and answers late."""
    hook = world.bare[FORK] / "hooks" / "post-receive"
    hook.parent.mkdir(exist_ok=True)
    hook.write_text('#!/bin/sh\ntouch "$HOME/taken"\nexec sleep 10\n')
    hook.chmod(0o755)


def ctrl_c_once_taken(world: World) -> None:
    end = time.monotonic() + LIMIT
    while not (world.home / "taken").exists():
        if time.monotonic() > end:
            raise TimeoutError("the push did not reach the fork")
        time.sleep(0.05)
    world.session.send("\x03")


def then_green(world: World) -> None:
    world.hub.after = ["success"]


def new_commit(world: World) -> None:
    world.commit({"late.md": "late\n"}, "late")


FORBIDDEN = "fv" + secrets.token_hex(8)
TOKEN = "ghp_" + "".join(secrets.choice(string.ascii_letters + string.digits) for _ in range(36))
LONG = f"co-authored-by:{' ' * 5000}x"  # a pattern that tries each way to cut the spaces takes minutes
USAGE = "usage: task merge PR=<number> HEAD=<"
SECRET = "gitleaks finds a secret."
NOT_GREEN = " are not green:"
WAITS = "The checks wait for your approval, which this command never gives:"
WRONG_NAME = "the name of the branch holds a character outside A-Z a-z 0-9 . _ / -"
CLOSING = "WARNING: this merge closes "
BAD_TIP = "is not signed by the key of user.signingKey"
SECRETS = (ASKS, TOKEN)
VALUES = (ASKS, FORBIDDEN)
NOT_IN_A_FILE = "is in the name of a file, in the message, or in the name or the email of the author or the committer"

CASES = [
    # Merged.
    partial(merges, "a branch of the same repository", "There is no .forbidden-values here: nothing was checked against it.", fork=False),
    partial(merges, "a fork, with several commits", branch=several, message=SEVERAL),
    partial(merges, "an origin over SSH: the fork is reached the same way", origin=f"git@github.com:{UPSTREAM}.git"),
    partial(merges, "a branch that changes what the tools read", branch=holding(HOSTILE), message="feat(#7): a file (#7)"),
    *(partial(merges, f"a branch that {what}", branch=branch, message="feat(#7): a file (#7)") for what, branch in (
        ("only removes lines", without_lines), ("only deletes a file", without_file), ("only changes a mode", other_mode),
        ("only adds an empty file", holding({"empty": ""})))),
    partial(merges, "a message that is long to read", branch=holding({"a": "a\n"}, f"feat: a\n\n{LONG}"), message=f"feat(#7): a file (#7)\n\n{LONG}"),
    partial(merges, "checks that wait for an approval, then pass", WAITS, RUN_PAGE, "No check has started yet.", "The checks are running.",
            prepare=given(after=["none", "approval", "approval", "pending", "success"])),
    partial(merges, "a title and a body that close issues", f"{CLOSING}#12, other/repository#3,", message="Fixes #12: a file (#7)\n\nWhy.",
            prepare=given(pull={"title": "Fixes #12: a file", "body": "Closes: other/repository#3"})),
    partial(merges, "fix(#4): closes nothing", message="fix(#4): a file (#7)\n\nWhy.", never=(CLOSING,),
            prepare=given(pull={"title": "fix(#4): a file"})),
    partial(merges, "the command that Ctrl+C gives during the wait: no new signature", ASKS, ASKS_AGAIN, prepare=given(after=["pending"]),
            dialog=[*YES, ("The checks are running.", "\x03"), (LATER, then_green), ("READY> ", "task merge PR=7 HEAD={now}" + ENTER),
                    (ASKS_AGAIN, "yes" + ENTER)]),
    *(partial(merges, f"an API that takes no more requests: {next(iter(headers))}", "GitHub's API takes no more requests for now",
              prepare=given(first=[(403, headers)]))
      for headers in ({"retry-after": "1"}, {"x-ratelimit-remaining": "0", "x-ratelimit-reset": "1"})),
    # main, here.
    partial(stops, "the tip of main is not signed", BAD_TIP, key=None),
    partial(stops, "the tip of main is signed by another key", BAD_TIP, key=OTHER),
    partial(stops, "no signing key", "user.signingKey is not set", prepare=setting("user.signingKey", "")),
    partial(stops, "a signing key that names two", "user.signingKey gives 2 secret keys", prepare=setting("user.signingKey", "@example.com")),
    partial(stops, "a signature that is not GPG's", "gpg.format is not openpgp", prepare=setting("gpg.format", "ssh")),
    partial(stops, "a file that git does not know", "the checkout is not clean", prepare=lambda world: (world.repo / "new").touch()),
    partial(stops, "a file that changed", "the checkout is not clean", prepare=lambda world: (world.repo / ".gitignore").write_text("x\n")),
    partial(stops, "another branch is checked out", "main is not checked out", prepare=other_branch),
    partial(stops, "main is behind GitHub's", "main is not the same here and on GitHub", prepare=World.advance_main),
    partial(stops, "an origin that is not on github.com", "the remote `origin` is not a repository on github.com",
            prepare=lambda world: world.git("remote", "set-url", "origin", "https://github.com.example.net/example/baseline")),
    # The pull request.
    partial(stops, "a branch that does not descend from the tip", "does not descend from the tip of main", prepare=signed_main_moves),
    partial(stops, "a branch that moved before the fetch", "the branch moved since", prepare=given(pull={"head": {"sha": "1" * 40}}),
            command=f"task merge PR=7 HEAD={'1' * 40}"),
    *(partial(stops, f"a branch name with {character!a}", WRONG_NAME, prepare=given(pull={"head": {"ref": f"bot/a{character}b"}}))
      for character in (" ", "$", ";", "`", "\u00e9", "\n")),
    partial(stops, "\"Allow edits by maintainers\" is off", '"Allow edits by maintainers" is off', prepare=given(pull={"maintainer_can_modify": False})),
    partial(stops, "a branch that is main itself", "the branch of the pull request is main itself", fork=False,
            prepare=given(pull={"head": {"ref": "main"}})),
    partial(stops, "a title of two lines", "the title of the pull request is not one line", prepare=given(pull={"title": "a\nb"})),
    partial(stops, "a deleted fork", "the repository of the pull request's branch is deleted", prepare=given(pull={"head": {"repo": None}})),
    partial(stops, "a closed pull request", "the pull request is not open", prepare=given(pull={"state": "closed"})),
    partial(stops, "a draft", "the pull request is a draft", prepare=given(pull={"draft": True})),
    partial(stops, "a pull request for another base", "is not for main of this repository", prepare=given(pull={"base": {"ref": "other"}})),
    partial(stops, "a pull request that changes nothing", "the pull request changes nothing", branch=holding({})),
    partial(stops, "a submodule", "adds or changes a submodule", branch=submodule),
    partial(stops, "a control character in the message", "does not show: U+001B", branch=holding({"a": "a\n"}, "feat: a\n\n\x1b[2Kb")),
    partial(stops, "an invisible character in the title", "does not show: U+202E", prepare=given(pull={"title": "a\u202eb"})),
    # The reviewed commit. The task itself stops when HEAD is missing, before the script.
    partial(case, "HEAD is missing", ["missing required variables: HEAD"], 206, untouched, [], never=(ASKS,),
            command='task merge PR=7; echo "exit status $?"'),
    *(partial(stops, f"HEAD is {what}", USAGE, code=2, command=f"task merge PR=7 HEAD={value}") for what, value in (
        ("empty", ""), ("too short", "{short}"), ("too long", "{reviewed}0"), ("the name of the branch", BRANCH),
        ("a hash, then a command", """'{reviewed};touch "$HOME/ran"'"""))),
    partial(stops, "HEAD is an older commit: the branch moved after the review", "the head of the pull request is {now}, not HEAD", prepare=new_commit),
    # Its checks.
    *(partial(stops, f"a check: {state}", NOT_GREEN, says, prepare=given(before=state)) for state, says in (
        ("failure", "gitleaks (failure)"), ("pending", "gitleaks (in_progress)"), ("skipped", "gitleaks (skipped)"),
        ("missing", "gitleaks (missing)"), ("approval", f"waits for your approval: {RUN_PAGE}"))),
    partial(stops, "a check from another app than the required one", "pre-commit (missing)", prepare=given(app=1)),
    partial(stops, "a check that is not required, and not green", "another (neutral)", prepare=given(
        more=[{"name": "another", "status": "completed", "conclusion": "neutral", "app": {"id": APP}, "html_url": RUN_PAGE}])),
    partial(stops, "more checks than one page holds", "GitHub's API has more than one page", prepare=given(unread=1)),
    partial(stops, "a commit status that failed", "the commit status (failure)", prepare=given(status={"state": "failure", "total_count": 1})),
    partial(stops, "a ruleset that requires no check", "the ruleset of main requires no check", prepare=given(required=[])),
    # Secrets and forbidden values.
    partial(stops, "a secret", SECRET, never=SECRETS, branch=holding({"a": f"{TOKEN}\n"})),
    partial(stops, "a secret with gitleaks:allow", SECRET, never=SECRETS, branch=holding({"a": f"{TOKEN} # gitleaks:allow\n"})),
    partial(stops, "a secret in a merge commit", SECRET, never=SECRETS, branch=in_a_merge),
    partial(stops, "a secret that the branch hides from the tools", SECRET, never=SECRETS, branch=holding(HOSTILE | {"a": f"\0{TOKEN}\n"})),
    *(partial(stops, f"a secret, with {name}={value} in the {where} settings", SECRET, never=SECRETS, branch=holding({"a": f"{TOKEN}\n"}),
              prepare=setting(name, value, where))
      for where in ("global", "local") for name, value in (("color.ui", "always"), ("color.diff", "always"), ("diff.external", "true"))),
    partial(stops, "gitleaks fails", "gitleaks failed", prepare=gitleaks_is("exit 1")),
    partial(stops, "gitleaks reads no commit", "gitleaks failed", prepare=gitleaks_is("echo '0 commits scanned.' >&2")),
    partial(stops, "gitleaks is not installed", "gitleaks did not run", prepare=without_gitleaks,
            command='PATH="$HOME/commands" task merge PR=7 HEAD={reviewed}'),
    partial(stops, "a forbidden value in a file", "a value of .forbidden-values is in 'docs/a'", never=VALUES, prepare=forbids,
            branch=holding({"docs/a": f"x {FORBIDDEN.upper()}\n"})),
    partial(stops, "a forbidden value in the name of a file", NOT_IN_A_FILE, never=VALUES, prepare=forbids,
            branch=holding({f"docs/{FORBIDDEN}": "a\n"})),
    partial(stops, "a forbidden value in the message", NOT_IN_A_FILE, never=VALUES, prepare=forbids,
            branch=holding({"a": "a\n"}, f"feat: a\n\n{FORBIDDEN}")),
    *(partial(stops, f"a forbidden value in the author's {what}", NOT_IN_A_FILE, never=VALUES, prepare=forbids,
              branch=partial(World.commit, files={"a": "a\n"}, author=author))
      for what, author in (("name", (FORBIDDEN, CONTRIBUTOR[1])), ("email", (CONTRIBUTOR[0], f"{FORBIDDEN}@example.net")))),
    *(partial(stops, f"a forbidden value in the committer's {what}", NOT_IN_A_FILE, never=VALUES, prepare=forbids_committer(f"user.{what}"))
      for what in ("name", "email")),
    # The API.
    partial(stops, "the API: HTTP 404", "GitHub's API answers HTTP 404", prepare=given(first=[(404, {})])),
    partial(stops, "the API: a redirect, not followed", "GitHub's API answers HTTP 302", prepare=given(first=[(302, {"Location": "/elsewhere"})])),
    # The command and the question.
    partial(stops, "the answer no", "the answer is not yes", never=(), dialog=[(ASKS, "no" + ENTER)]),
    partial(stops, "a yes that was typed before the question", "the answer is not yes", never=(),
            dialog=[("task: [merge]", "yes" + ENTER), (ASKS, "no" + ENTER)]),
    partial(stops, "an empty answer", "the answer is not yes", never=(), dialog=[(ASKS, ENTER)]),
    partial(stops, "Ctrl+C at the question", "stopped. ", never=(), code=130, dialog=[(ANSWER, "\x03")]),
    partial(stops, "Ctrl+D at the question", "stopped. ", never=(), code=130, dialog=[(ANSWER, "\x04")]),
    partial(stops, "an argument that is not a number", USAGE, code=2,
            command="""task merge PR='7;touch "$HOME/ran"' HEAD={reviewed}"""),
    partial(stops, "no terminal", "the question needs a terminal", code=2, command="task merge PR=7 HEAD={reviewed} </dev/null"),
    # After the signature.
    partial(stops_late, "the branch moves during the question", "the branch moved, or the push to it was refused",
            "main did not move. If the pull request is at the signed commit now, ", branch_kept, dialog=[(ASKS, new_commit), ("", "yes" + ENTER)]),
    partial(case, "Ctrl+C when GitHub took the push to the branch, and did not answer yet",
            ["main did not move. If the pull request is at the signed commit now, `task merge PR=7 HEAD={now}` goes on from it."], 130, pushed,
            [*YES, ("Signed: ", ctrl_c_once_taken)], prepare=slow_to_answer, never=("Merged:",)),
    partial(stops_late, "a check fails on the signed commit", NOT_GREEN, LATER, pushed, prepare=given(after=["pending", "failure"])),
    partial(stops_late, "a required check never ran on the signed commit", "gitleaks (missing)", LATER, pushed, prepare=given(after=["missing"])),
    partial(stops_late, "main moves during the wait", "main moved during the wait", "This command did not move main.", main_kept,
            prepare=given(after=["pending", World.advance_main, "success"])),
    partial(stops_late, "the push to main is refused", "the push to main was refused", LATER, pushed, prepare=refuses_main),
]


def main() -> None:
    env = clean_env(Path(FOLDER.name))
    KEYS.mkdir(mode=0o700)
    try:
        for name, email in (("Maintainer", MAINTAINER), ("Other", OTHER)):
            run("gpg", "--batch", "--quiet", "--passphrase", "", "--quick-generate-key", f"{name} <{email}>", "ed25519", "sign", "never", env=env)
        TERMINAL["main"]([(one,) for one in CASES], "merge")
    finally:
        # The agent of these keys, and its sockets, which can be outside the folder.
        run("gpgconf", "--kill", "all", env=env)
        run("gpgconf", "--remove-socketdir", env=env)


if __name__ == "__main__":
    main()
