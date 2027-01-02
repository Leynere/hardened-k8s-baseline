# hardened-k8s-baseline

A hardened Kubernetes baseline on a single-node k3s cluster, managed end to end from Git: no open inbound port, OS and cluster pulled from signed commits, and CI that can trigger everything but holds no key to the server or the cluster.

**Work in progress.** The work is tracked in the issues and milestones; [`docs/plan.md`](docs/plan.md) is the frozen plan they were created from. Where an issue changed after the plan was frozen, such as #1 making the repository public early, the issue wins.

## Rules

1. **Personal values only in instance files, and some never at all.** The domain, emails and sizes live only in `terraform/`, `ansible/inventory/` and `manifests/overlays/`. They never appear in `ansible/roles/`, `manifests/base/` or `policies/`, so the reusable base can serve another deployment. The Access email and the host names of SSH and of the Kubernetes API come from variables, never in clear in the repository. The VPS IP, the OVH service name (`vps-….vps.ovh.net`) and the OVH and Cloudflare account IDs are never committed, not even in instance files: they come from the password manager.
2. **No secret, key, state, plan or kubeconfig in Git.** [`.gitignore`](.gitignore) keeps them out of the working tree, and gitleaks checks every commit locally (pre-commit hook) and the whole history in CI. It runs with [`.gitleaks.toml`](.gitleaks.toml), which keeps gitleaks' default rules and adds one for OVH service names.
3. **No repository secret, ever.** Any branch can rewrite a workflow file, and Renovate can edit workflows, so a repository secret is readable by anything that can push a branch. Tokens go only into environments that need the maintainer's approval, created with the workflows that use them (S7, #7; P1, #13). Until those workflows exist, `plan` and `apply` run from the maintainer's machine.
4. **Only [`task merge`](#merge) signs and writes `main`.** Agents commit unsigned on their branches.
5. **Public from the start.** Everything is public as soon as it is pushed: commits, workflow logs, pull request comments and issues. The `forbidden-values` pre-commit hook and the gitleaks rule guard rule 1; see [`THREAT_MODEL.md`](THREAT_MODEL.md#consequences) for their limits.

See [`THREAT_MODEL.md`](THREAT_MODEL.md) for the tokens and keys behind these rules.

## Layout

The target layout, from [`docs/plan.md`](docs/plan.md#target-layout), changed by [ADR 0001](docs/adr/0001-bootstrap.md): the server is rebuilt by a script (`task rebuild`, #4), not by a Terraform stack, by [ADR 0002](docs/adr/0002-order-by-hand.md): it is ordered by hand, and by [ADR 0003](docs/adr/0003-debian-and-collections.md): the Ansible collections are not copied into the repository, only their hashes. Each directory arrives with the issue that implements it.

```
hardened-k8s-baseline/
├── terraform/                # instance: my OVH and Cloudflare deployment
│   ├── root.hcl              # Terragrunt: R2 backend
│   ├── tunnel/               # named tunnel and its routes (from my machine only, state in the local-only bucket)
│   ├── vps-config/           # OVH network firewall (CI from S7, #7)
│   ├── cloudflare/           # DNS, WAF, Access (CI from S7, #7)
│   └── recovery-test/        # Public Cloud instance for the monthly recovery test
├── ansible/
│   ├── roles/                # base: firewall, updates, cloudflared, k3s, gvisor, ansible_pull
│   ├── inventory/            # instance: my values
│   ├── collections/          # installed by task collections, never committed
│   ├── test/                 # the Debian 13 server of task test-ansible, and its tests
│   ├── site.yml
│   ├── requirements.yml      # devsec.hardening and other collections, pinned
│   └── requirements.sha256   # the SHA-256 of each collection's archive
├── bootstrap/                # dropped into /var/lib/rancher/k3s/server/manifests: Argo CD (vendored chart) and the root app
├── manifests/
│   ├── base/                 # base: platform components (Kustomize), standard Kubernetes only (no k3s or Traefik resources)
│   └── overlays/             # instance: prod, recovery-test
├── policies/                 # base: Kyverno policies and their tests (kyverno test)
├── .github/workflows/
├── docs/
│   ├── adr/
│   ├── evidence/             # what was tried for real, one page for each run
│   └── runbooks/             # recovery, incident, break-glass, token rotation, re-anchor, signing key loss
├── .mise.toml                # pinned tool versions
├── Taskfile.yml              # the same commands locally and in CI
├── README.md
├── THREAT_MODEL.md
├── SECURITY.md
└── CONTRIBUTING.md
```

Also at the root: `AGENTS.md` (instructions for coding agents; `CLAUDE.md` points to it), `ansible.cfg`, `.ansible-lint`, `.gitleaks.toml`, `.pre-commit-config.yaml`, `.shellcheckrc`, `renovate.json5`, and `scripts/` for the scripts that the hooks and the tasks call, and their tests.

## Getting started

1. Install [mise](https://mise.jdx.dev/).
2. Activate mise in your shell, so that `task` and the tools the git hooks call are on your `PATH`: add `eval "$(mise activate bash)"` (or `zsh`, `fish`) to your shell's rc file, or put mise's shims directory on your `PATH` for non-interactive shells and git clients. Without it, prefix the commands below with `mise exec --`, for example `mise exec -- task setup`, and the git hooks fail with `command not found`.
3. In the clone, run `mise trust`, since an activated mise refuses a `.mise.toml` that is not trusted, then `mise install` to install the tool versions pinned in [`.mise.toml`](.mise.toml).
4. Run `task setup` to install the tools and the git hooks.
5. Maintainer only: create `.forbidden-values` at the repository root, one value per line (a line starting with `#` is a comment; nothing may follow a value, and the hook refuses every commit while a line holds a `#` or whitespace after a value): the VPS IP, the OVH service name, the account IDs, the personal email and the two host names of [Plan and apply](#plan-and-apply). Save it as plain UTF-8 text (a BOM and CRLF endings are fine): in Windows PowerShell 5.1, `>` and `Out-File` write UTF-16, which the hook refuses, so use `Set-Content -Encoding UTF8`. Git ignores it, and the `forbidden-values` hook refuses a commit whose file names or contents hold one of them, without printing the value. Create it in the main checkout only: in a linked worktree (`git worktree add`), the hook reads the main checkout's list.
6. Run `task ci` to run every pull request check locally. It needs Docker and the network, for `task test-ansible`. The Renovate check may print `WARN: RE2 not usable` and a stack trace: it has still passed if it ends with `Config validated successfully`.
7. Run `task --list` to see the other tasks. `test` fails until the issues named in its description implement it.

## Merge

From the maintainer's machine only, on Linux, in a terminal, with `main` checked out:

```
task merge PR=<number> HEAD=<commit>
```

`HEAD` is the last commit that you reviewed, as its full hash of 40 characters. **Note it when you review, not when you merge**: whoever can push to the branch can add a commit in between, and its checks can be green too. The command refuses a short hash or the name of a branch.

**Run it only with `main` checked out, never with the branch of a pull request.** `task` reads the `Taskfile.yml` of the folder where it starts, so the branch would choose what runs, and no script can prevent that.

1. It starts from a clean `main`, the same as on GitHub, whose tip the maintainer's key signed.
2. It checks that the pull request is still at `HEAD`, then all that is listed below. `HEAD` is the commit whose checks it reads, and whose files it signs.
3. It shows one squash commit, with its author and its message, and warns when a text would close an issue. It signs only after the answer `yes`, then pushes that commit to the pull request's branch, in the fork when there is one.
4. It waits for green checks on that exact commit. When they wait for an approval, it says so and waits: approve them on GitHub.
5. It fast-forwards `main` to that commit, on GitHub and in the checkout.

It only reads GitHub's API, without a login, so it never approves anything. It looks at the checks every 90 seconds, because GitHub takes 60 requests an hour without a login. Nothing of the branch is run or checked out before the merge.

**What it replaces:** the signed commit takes the place of all the commits of the pull request's branch. The push is refused when the branch is not at `HEAD` any more.

It stops before it signs, and pushes nothing, when:

- `main` is not checked out, not clean, or not the same as on GitHub, or its tip is not signed by the maintainer's key: GitHub's own key does not count;
- the pull request is closed, a draft, or not for `main`, or it changes nothing;
- it comes from a fork that is deleted, or where "Allow edits by maintainers" is off;
- the name of its branch holds a character outside `A-Z a-z 0-9 . _ / -`;
- `HEAD` is missing, is not a full hash, or is not the head of the pull request: its branch moved after the review;
- its branch does not descend from the tip of `main`;
- a check that the ruleset of `main` requires is missing, or any check is not a success: one that is skipped, still runs or waits for an approval stops it too;
- gitleaks finds a secret or fails, or a file, a file name, the message, or the name or the email of the author or the committer holds a value of `.forbidden-values`. Without that list, it says so and goes on;
- it adds or changes a submodule;
- its title, a message or an author holds a character that a terminal does not show.

**After a stop during the wait**, this command did not move `main`. When a check failed for a reason outside the change, run its job again on GitHub, then run the command that it printed: its `HEAD` is the commit that is already signed, so it goes on from there, without a new signature. When `main` moved, update the branch and start again.

It needs:

- `user.signingKey` in the git configuration, which gives exactly one secret GPG key;
- a git login that can push to `main` and to the fork's branch. It reaches the fork with the protocol of `origin`, HTTPS or SSH.

`task test-merge` tests it on local repositories, with keys made for the test and a stand-in for GitHub's API, without any account.

### The first merge

A commit merged on GitHub's website is signed by GitHub's key, so `task merge` refuses to build on it. Until the first merge, the tip of `main` is one of those: sign one commit on top of it by hand, **once**. Your signature covers all that is below it too, since the server checks the latest commit only. So look at what is there first, in the checkout of `main`, clean and up to date:

```
git fetch origin main
git rev-parse refs/remotes/origin/main
```

It printed `f43c7b95ee3522b7a871d35e346fa2d1919085da` when this was written (#60). That only says which commit was the tip, not that someone checked it. **Before you sign, compare every commit under the tip with its pull request**: the same change as the commit that you reviewed, and no commit without a pull request (#4). If it prints another commit, go through [the next section](#a-tip-that-your-key-did-not-sign) too.

The commands below do by hand what `task merge` does, and check nothing of the list above: look at the checks of the reviewed commit and at its whole diff. Two values are full hashes, never a name that can move: `<tip>`, which you just checked, and `<reviewed commit>`.

```
git fetch origin refs/pull/<number>/head
git rev-parse FETCH_HEAD
git merge-base --is-ancestor <tip> <reviewed commit> && echo "descends from the tip"
```

Go on only if the second command printed the reviewed commit, and the third one its line. For a fork, "Allow edits by maintainers" also has to be on, and the name of the branch may only hold `A-Z a-z 0-9 . _ / -`. This one signs, and prints the new commit:

```
git commit-tree -S -p <tip> -F <message file> '<reviewed commit>^{tree}'
```

Check its signature, then put it in the place of the branch's commits. `<repository>` is `origin`, or the address of the fork:

```
git verify-commit <commit>
git push --force-with-lease=refs/heads/<branch>:<reviewed commit> <repository> <commit>:refs/heads/<branch>
```

Wait until the checks are green on `<commit>`: for a fork, approve their run first if it waits. Then move `main` to it:

```
git push origin <commit>:refs/heads/main
git merge --ff-only <commit>
```

If the last push is refused because `main` moved, have the branch updated, review its new head, and start again from the first command.

### A tip that your key did not sign

After the first merge, only `task merge` writes `main`. When it stops because your key did not sign the tip, **treat that tip as an intrusion until you know what it is**, and sign nothing on top of it.

1. Find the last commit that you vouched for. Before the first merge, it is the last one that you compared with its pull request. Later, it is the first line whose second field is exactly `G`, and the third one the whole fingerprint of your key. `git verify-commit <commit>` has to agree:

   ```
   git fetch origin main
   git log --format='%H %G? %GP' refs/remotes/origin/main
   ```

2. List every commit since that one, then read all that they change. Trust only the command above for a signature: a commit can write anything in its message or its author, a good signature included. The names are long on purpose: a tag can be called `origin/main`, and git would take it first.

   ```
   git log --no-show-signature --format=fuller <last commit>..refs/remotes/origin/main
   git diff <last commit> refs/remotes/origin/main
   ```

3. Sign only if you know each commit and remember merging it yourself. Your name on GitHub proves nothing: a stolen session merges under it too. Then use the commands of the first merge, with the full hash of the tip that you reviewed.
4. If you do not know one of them, sign nothing. End your GitHub sessions, revoke your tokens, and check the rulesets. The next commit that you sign has to take the unknown change out: before you push it, `git diff <last commit> <commit>` shows only what you know.

## Plan and apply

From the maintainer's machine only, on Linux, in a terminal, with the `python3` of the system.

| Command | What it does |
|---|---|
| `task plan STACK=cloudflare` | Shows what would change. It takes no lock, so the read-only key of the `state` bucket is enough |
| `task apply STACK=cloudflare` | Shows the same, asks, then changes it for real |
| `task tf STACK=tunnel -- output` | Runs any other Terraform command on the stack |
| `task check-state` | Looks for a secret in each state of the `state` bucket, the ones that CI can read. The read-only key of that bucket is enough |

1. The task lists the values that the stack needs. Keep them in the password manager as notes: one for `tunnel`, and two for `cloudflare`, with the read-only token and key for `plan`, and the others for `apply`. A note has one `NAME=value` on each line, in any order, with no quotes and no empty line between them.
2. Wait for `Paste them`, paste the note, then press Enter twice. Nothing is shown. Ctrl+C stops.
3. When something is wrong, the task says which line, never what it holds, and nothing is run.

| Value | Stack |
|---|---|
| `CLOUDFLARE_API_TOKEN` | Both, with a token for each: only the one of `tunnel` has a right on the tunnel |
| `AWS_ENDPOINT_URL_S3` | Both: `https://<account ID>.r2.cloudflarestorage.com`, or the address of the bucket's jurisdiction |
| `AWS_ACCESS_KEY_ID`, `AWS_SECRET_ACCESS_KEY` | Both: the R2 key of the stack's bucket, `state-local` for `tunnel` and `state` for `cloudflare` |
| `TF_VAR_ssh_hostname`, `TF_VAR_api_hostname` | Both, the same in each: the full names of SSH and of the Kubernetes API, in small letters. The task refuses a name in `example.com`, and the same name given twice |
| `TF_VAR_account_id` | `tunnel` |
| `TF_VAR_zone_id`, `TF_VAR_access_email` | `cloudflare` |
| `TF_VAR_tunnel_id` | `cloudflare`: `task tf STACK=tunnel -- output -raw tunnel_id` shows it once `tunnel` is applied |

The prompt gives the values to the environment of Terraform, and puts them nowhere else: not in a file, an argument, the screen or the shell's history. What is left of a paste is thrown away until nothing has come for a second, or for up to ten when the terminal says that the paste is not over, so it reaches neither the shell nor Terraform's question. What you paste before or after the prompt is shown, as in any terminal.

**Run `task check-state` after each `apply`.** It asks for `AWS_ENDPOINT_URL_S3`, `AWS_ACCESS_KEY_ID` and `AWS_SECRET_ACCESS_KEY` in the same prompt, and refuses any other line: keep them in a note of their own, with the read-only key of `state`. It keeps the states in memory only, and prints a name and a count for each one, never a match. It fails when it finds something, and when it could not check a state or found none. On a finding, replace that secret, since it has to count as leaked, then take it out of the state.

**One exception, when `apply` cannot save its state.** Terraform then writes it to `errored.tfstate`, in the folder of the stack's `.terragrunt-cache` where it runs. Git ignores that file, but it holds IDs, the host names, for `cloudflare` the Access email, and for `tunnel` the server's public address once it is connected. Do not run `apply` again, and do not delete `.terragrunt-cache`: it is the only record of what was just changed. Instead:

1. `task tf STACK=<stack> -- state push errored.tfstate`, as is: Terraform finds the file. If it says that the state is locked, and no other `apply` is running, run `task tf STACK=<stack> -- force-unlock <ID>` first, with the ID that it shows.
2. `task plan STACK=<stack>` shows no change.
3. `find terraform -name errored.tfstate -delete`.

**Never paste the output of `plan`, `apply` or `tf` in public**: it shows IDs, the host names and the Access email, and a plan of `tunnel` can show the server's public address once the server is connected. Do not save a plan (`-out`) either: the file holds the values.

Apply `tunnel` first, then `cloudflare`, to change a host name too. `task test-terraform` tests the stacks and the prompt without any account, and `task test-check-state` tests the check of the states on an invented bucket, without any account either.

## Ansible

The server runs Debian 13, with Debian's own `ansible-core`. [ADR 0003](docs/adr/0003-debian-and-collections.md) says why, and why the hashes of the collections are committed instead of the collections.

| Command | What it does |
|---|---|
| `task collections` | Downloads the collections of `ansible/requirements.yml`, checks their SHA-256, then installs them in `ansible/collections/` |
| `task update-collections` | Writes the SHA-256 of each archive in `ansible/requirements.sha256`, after a change of the versions |
| `task update-cloudflared` | Writes the SHA-256 of `cloudflared` in [`version.env`](ansible/roles/cloudflared/files/version.env), after a change of its version |
| `task test-collections` | Tests that install on invented collections, without the network |
| `task test-ansible` | Sets up a Debian 13 container with `ansible/site.yml`: a run that fails on purpose, then without the `age` key, then with it, first without a token for the tunnel. Restarts it once without the key and once with it, tests it, and gives [the hourly run](#the-hourly-run) signed and unsigned commits. Needs Docker and the network |

`task collections` installs nothing when a hash is wrong, missing or left over, and what was installed before stays.

`ansible/site.yml` does this, in this order:

| Part | What it sets | What differs from the role's defaults, and why |
|---|---|---|
| `firewall` | Drops every new connection from outside, to the server and to the pods, over IPv4 and IPv6. The server's own connections and those of the pods work. It does not answer to ping | |
| `os_hardening` of `devsec.hardening` | The settings of the kernel, of the accounts and of the audit logs | IP forwarding stays on: the pods need it. No password expires: the role's 60 days could shut the maintainer out. The role leaves ufw alone: the firewall is nftables |
| `ssh_hardening` of `devsec.hardening` | SSH takes a key only, and refuses root | SSH offers its ed25519 host key only, and keeps the one it has: `task rebuild` (#4) records it, and requires it afterwards |
| `updates` | The clock in UTC, and [the daily updates](#updates), which wait for the `age` key and the token of the tunnel | |
| `ansible_pull` | [The hourly run](#the-hourly-run), which applies the signed commits of `main` once the `age` key is there. It installs `git`, `gpg`, `curl` and `ca-certificates`, from Debian | |
| `cloudflared` | The pinned version of `cloudflared`, as a service that starts with the server. It is the last one, since its restart can cut the session of Ansible | |

The default account keeps its `sudo` without a password ([ADR 0001](docs/adr/0001-bootstrap.md)).

**The firewall's rules are in one file**, [`ansible/roles/firewall/files/firewall.nft`](ansible/roles/firewall/files/firewall.nft). The first-boot script (#52) loads the same one, before Ansible runs. It replaces its own table only, `inet firewall`, since k3s keeps its rules in others. So never run `nft flush ruleset`, and never start Debian's `nftables.service`, which does the same: the playbook masks it, and its own `firewall.service` loads the rules at boot. When the rules do not load at boot, the server stays closed: nothing that listens starts, neither SSH nor `cloudflared` nor k3s, and the way back is [the break-glass](docs/adr/0001-bootstrap.md#break-glass).

**Until the `age` key is on the server, the rebuild is not finished.** `task rebuild` (#53) writes that key last, after the new token of the tunnel ([ADR 0001](docs/adr/0001-bootstrap.md#what-task-rebuild-does)). Before that, a restart could shut the server out, so the playbook never starts or restarts `cloudflared`, stops Debian's daily updates, and schedules no reboot. The first run that finds the key and the token turns the updates and the reboot on, and restarts `cloudflared` if its files changed in the meantime.

**With the key but no token**, when `/etc/cloudflared/token` is missing or blank, a restart would shut the server out too. The playbook applies the hardening, holds the updates and the reboot, even if an earlier run turned them on, then fails without a restart of `cloudflared`. It does not stop an update that already runs, nor cancel a reboot that is already scheduled: `sudo shutdown -c` cancels it.

**`cloudflared` is the only way in to the server.** It never updates itself: only a signed commit changes its version. It runs as a user that exists only while the service does, with no capability, and gets a copy of the token from systemd. Once the `age` key is there, the playbook restarts it only when it is stopped, or runs with another binary or service file than the ones in place. **That cuts every connection that it carries, SSH included.** systemd does the restart, so it ends even when the session that asked for it is cut.

Other parts of the repository use the same files:

| File | What it is | Shared with |
|---|---|---|
| [`version.env`](ansible/roles/cloudflared/files/version.env) | The version of `cloudflared` and the SHA-256 of its Linux amd64 binary, in lines that a shell script can source | The first-boot script (#52) |
| [`cloudflared.service`](ansible/roles/cloudflared/files/cloudflared.service) | The service, with no variable | The first-boot script (#52) |
| `/etc/cloudflared/token`, on the server | The tunnel's token, which only root reads. Ansible never writes it | The first-boot script (#52) and `task rebuild` (#53) write it |
| `age_key_file`, in [`ansible/site.yml`](ansible/site.yml) | The path of the `age` key on the server | `task rebuild` (#53) writes the key there, and `ansible-pull.path` waits for it |
| `/etc/ansible-pull/signing-key.asc`, on the server | The maintainer's public key, as `gpg --armor --export` writes it | The first-boot script (#52) writes it |
| `/etc/ansible-pull/signing-key.fingerprint`, on the server | The full fingerprint of that primary key, alone in the file: 40 hex digits, in capitals and without spaces | The first-boot script (#52) writes it |
| `/var/lib/ansible-pull/commit`, on the server | The last commit applied, alone in the file: its full hash, 40 hex digits in small letters | The first-boot script (#52) writes the starting point, then each run that succeeds replaces it |
| `/var/lib/ansible-pull/started`, on the server | The last commit that passed the checks, in the same format, even when its run failed | Each run writes it, before it applies the commit. It is not there before the first run |
| `/etc/ansible-pull/heartbeat-url`, on the server | The secret `https://` address of the dead man's switch, alone in the file | The maintainer or `task rebuild` (#53) writes it |

The playbook makes `/etc/ansible-pull` and `/var/lib/ansible-pull`, which only root opens, but never writes these five files.

`task test-ansible` checks that:

- root in the server cannot change the kernel of the machine that runs the test;
- a wrong `updates_reboot_time` is refused before the first change;
- when the playbook fails after the hardening of SSH, the SSH server that runs refuses root already;
- once the playbook has succeeded, running it again changes nothing, without the `age` key and with it;
- without the `age` key, after a restart too, no daily update runs, no reboot is scheduled, and a new version of `cloudflared` is installed without a restart. The first run with the key and the token turns the updates on, and does that restart once;
- with the key, a new version or another service file gives one restart of `cloudflared`, and no change gives none. That restart ends even when the SSH session that asked for it is killed;
- with the key but a token that is missing or blank, the playbook fails, and the same `cloudflared` still runs. The firewall and the settings of SSH are put back, and the updates and the reboot, which were on, are held;
- a wrong hash of `cloudflared` makes the run fail, and the same process still runs;
- `cloudflared` runs without root or any capability, and its user cannot read the token on the disk. The token is in no log, no output of Ansible, and no command line or environment of a process;
- the pinned hash is the one of the real release, and that binary starts with the rights of the service, with an invented token and no network. The tests of the restarts use a stand-in;
- `task update-cloudflared` writes that hash, and changes nothing when the download fails;
- after a restart, no TCP port answers from another network namespace, nor does the UDP port of the test, while a stand-in for a pod gets out. Without the firewall, the same ports answer;
- the default account logs in with its key and uses `sudo`, even with an expired password, and root and passwords are refused;
- an update that also changes a file of the server is installed, and the server's file is kept;
- a reboot that an update asks for is scheduled for 04:00 UTC;
- a collection that needs a newer Ansible than Debian's is refused;
- the hourly run applies nothing, and calls no dead man's switch, when the key, its fingerprint or the starting point is missing, when the fingerprint is a short key ID, or when the commit is unsigned, signed by another key, even one that is in the key file, signed by an expired or a revoked key, older than the last one applied or started, or from another history;
- a push between the check and the run changes nothing: only the checked commit is applied and recorded;
- a playbook that fails is not recorded as applied and gives no call. After it, an older signed commit is refused, even the last one applied, and a signed fix is applied;
- a success gives one call. Without the address, or when the call fails or gets a redirect, the run still succeeds and says so, and the address is in no output, command line or environment of a process;
- without the `age` key, after a restart too, the timer never starts. It starts when the key appears, without Ansible, and after a restart. Two runs are one hour apart;
- this repository's own playbook, in a signed commit of a local repository, runs through the installed service and changes nothing.

The server of the test runs in a user namespace, as with a rootless Docker: root there, and so a package or a collection, has no right on the machine that runs the test. It writes the settings of the kernel on a copy, but for those of the network, which are its own. Seven things are only seen on the server: auditd, which cannot start in a container, a real reboot, a connection of `cloudflared` to Cloudflare, SSH through Access, a run that the timer starts at its real hour, a fetch from GitHub by that run, and the email of the dead man's switch.

### The hourly run

Once the `age` key is there, the server applies the last commit of `main` by itself, every hour, at half past. [`ansible-pull-signed`](ansible/roles/ansible_pull/files/ansible-pull-signed.sh) does it, in this order:

1. It fetches `main` once. From there on it uses that exact commit only, whatever is pushed in the meantime. A download over 50 MB is refused.
2. It refuses the commit unless the maintainer's key signed it, found by its full fingerprint. GitHub's own key is refused, so a merge made on GitHub's website is not applied until the tip of `main` is signed by the maintainer. A key that is expired, or revoked in the server's copy, is refused too.
3. It refuses the commit unless it descends from the last one applied, and from the last one started, or is the same: nobody can bring an older signed commit back, even while a newer one fails. To undo a commit that fails, sign a new one on top of it. Then it records the commit as started.
4. It runs `ansible/site.yml` from that commit, even when nothing is new: this puts back what was changed by hand.
5. After a success only, it records the commit as applied, then calls the dead man's switch.

A refusal applies nothing, leaves nothing of the commit on the disk, and the next hour tries again. Only the last commit is checked: a signature on it also covers the commits below it. A run that is cut short, as by a power cut, does not stop the next one: each run starts from a new copy of the repository.

| On the server | What it does |
|---|---|
| `sudo systemctl start ansible-pull.service` | Runs it now, and waits for the end |
| `sudo journalctl -u ansible-pull.service` | Shows the runs, with the reason of a refusal |
| `sudo systemctl stop ansible-pull.path ansible-pull.timer` | Pauses it, until the next restart of the server or the next run of the playbook. Stop both together: `ansible-pull.path` starts the timer again when it is stopped alone. A run in progress goes on, and its last task of the role `ansible_pull` starts `ansible-pull.path` again, which ends the pause. So, after this command, run `systemctl is-active ansible-pull.service`: if it prints `activating`, a run is in progress. Wait until it no longer does, then stop both again |
| `sudo systemctl start ansible-pull.path` | Ends the pause |

**The dead man's switch** is a service outside the server that sends an email when the calls stop. Any one that takes a GET on a secret HTTPS address works, when it answers with a 2xx status: a redirect is not followed, and counts as a failed call. Set its period to one hour, and its grace time to more than a run takes. Without `/etc/ansible-pull/heartbeat-url`, the runs go on, and nobody is told when they stop.

**After a rewrite of the history of `main`, or with a new signing key**, every run is refused until a rebuild gives the server its new starting point or key: the playbook never changes them.

## Updates

**On the server**, nothing is updated by itself without [the `age` key and the token of the tunnel](#ansible). With both, Debian's updates are installed every day: its security archive, and the point releases of Debian 13. When one asks for a restart, the server restarts at the next 04:00 UTC and **is down for a moment**, with everything that it serves. The hour is `updates_reboot_time`, in `ansible/inventory/`, in UTC and in quotes.

When an update also changes a file in `/etc` that was changed on the server, such as one that the hardening wrote, the update is installed and **the server's file is kept**. Debian's new version of the file is next to it, in `<file>.dpkg-dist`, or in `sshd_config.ucf-dist` for the one of the SSH server.

Not every update asks for a restart. After an update of a library or of systemd, a service that already runs can keep the old code until the next restart of the server. This is accepted: no package, such as `needrestart`, is added to look for these services.

`cloudflared` is not in these updates: it changes only with a signed commit.

**In this repository**, Renovate opens grouped pull requests once a week (GitHub Actions, container images, Terraform providers, Ansible collections, tools), only for releases at least 7 days old, and never automerges them. Security fixes are the exception: when GitHub vulnerability alerts report an advisory for a pinned dependency, Renovate's `vulnerabilityAlerts` defaults open its pull request at once, on its own, whatever the release's age, so the 7-day delay does not guard it: check that release by hand before merging. The k3s version gets its own pull request, since a bump is a cluster upgrade, and so does the version of `cloudflared`, since it also needs a new hash. The configuration is in [`renovate.json5`](renovate.json5).

On a pull request of Ansible collections, run `task update-collections` on its branch and commit `ansible/requirements.sha256`: Renovate changes the versions, not the hashes. Until then, `task test-ansible` fails.

On the pull request of `cloudflared`, do the same with `task update-cloudflared` and `ansible/roles/cloudflared/files/version.env`. `task test-ansible` fails until then too.

After merging a tools pull request, run `task setup` again. When the ansible-core pin in `.mise.toml` changed, it also reinstalls ansible-lint, because mise does not reinstall a tool when only its options change.
