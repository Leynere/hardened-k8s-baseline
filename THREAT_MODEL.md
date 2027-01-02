# Threat model

**Status:** first entries, written with S1 (#1). P2 (#14) completes this file: architecture, co-tenancy, the threat-to-control table and what is deliberately left out.

This file names accounts, tokens and keys by role and scope only. It never holds a value, an account ID, an IP or an email.

## Roots of trust

Each of these accounts can take over or destroy the platform on its own:

| Account | What it controls |
|---|---|
| OVH | The VPS: rescue mode reads the whole disk, the KVM console, and the automated backup copies the disk |
| Cloudflare | DNS, the tunnel, Access and the R2 buckets holding the Terraform state |
| GitHub | The repository, its workflows and the approval-gated environments that hold CI tokens (from S7, #7) |
| The log backend | The server and cluster logs |
| OVH, as the domain registrar | The domain, and so every hostname and certificate |

Controls on every account:

- a passkey (Windows Hello, phone or password manager) where supported, otherwise TOTP;
- audit-log alerts where the account offers them;
- a registrar lock on the domain.

**Accepted risk: no hardware key** (decided on 2026-12-17, nothing paid). The keys live in a password manager on the maintainer's PC, so malware running on that PC while it is unlocked could still steal them.

## Tokens and keys

Every token and key is stored in the password manager with its scope written down, and fetched only when needed, never kept in a plain file. Three exceptions are in files on the server, which needs them to run: the `age` cluster key and the heartbeat address, which are in the password manager too, and the tunnel's token, which is not. GitHub never holds one as a repository secret. Those CI needs go into environments that need the maintainer's approval, from S7 (#7) and P1 (#13).

| Name | Scope | Where it lives | Used from |
|---|---|---|---|
| OVH rebuild | A service account whose policy covers this VPS only: `rebuild`, and reading its state, its tasks and its images. It can reinstall the server with any code. Its credentials do not expire | Password manager | Maintainer's machine only (`task rebuild`), never CI |
| OVH `vps-config` plan | `GET` on the firewall of the VPS's IP | Password manager; the `infra-plan` environment (maintainer's approval) from S7 (#7) | Maintainer's machine; the `plan` workflow from S7 (#7) |
| OVH `vps-config` apply | Write on that firewall only | Password manager; the `infra-apply` environment (maintainer's approval) from S7 (#7) | Maintainer's machine; the `apply` workflow from S7 (#7) |
| Cloudflare tunnel | `Cloudflare Tunnel Write`, and `DNS Read` on the zone: the tunnel, its routes, its token and its connections. It can connect any machine in the server's place | Password manager | Maintainer's machine only (the `tunnel` stack, `task rebuild`), never CI |
| Cloudflare plan | Read-only, scoped to the zone, with no right on the tunnel | Password manager; the `infra-plan` environment (maintainer's approval) from S7 (#7) | Maintainer's machine; the `plan` workflow from S7 (#7) |
| Cloudflare apply | Write access, scoped to the zone, with no right on the tunnel | Password manager; the `infra-apply` environment (maintainer's approval) from S7 (#7) | Maintainer's machine; the `apply` workflow from S7 (#7) |
| R2 `state` read-only | Reads the `state` bucket (`vps-config`, `cloudflare` stacks) | Password manager; the `infra-plan` environment (maintainer's approval) from S7 (#7) | `task plan` and `task check-state`; the `plan` workflow from S7 (#7) |
| R2 `state` read-write | Reads and writes the `state` bucket | Password manager; the `infra-apply` environment (maintainer's approval) from S7 (#7) | `task apply`; the `apply` workflow from S7 (#7) |
| R2 `state-local` | The `state-local` bucket (`tunnel` stack) | Password manager only: it never leaves it | Maintainer's machine only |
| Tunnel token | Connects a machine as the server's end of the tunnel | The server, in a file that only root reads: systemd gives `cloudflared` a copy while it runs. The script given to OVH holds an earlier one, replaced as soon as the server is identified ([ADR 0001](docs/adr/0001-bootstrap.md)) | The server |
| Heartbeat address | Tells the dead man's switch that a run of `ansible-pull` succeeded. Whoever holds it can hide that the runs stopped, and has no right on the server | Password manager; the server, in a file that only root reads | The server, after each run that succeeds |
| age cluster key | Decrypts the cluster's secrets in Git (C1, #8) | Password manager; the server, in a file that only root reads, sent over SSH by `task rebuild` (#4) once the server is identified, never in the script given to OVH ([ADR 0001](docs/adr/0001-bootstrap.md)) | The server |
| age personal key | Edits the secrets in Git | Password manager, fetched only while editing through `SOPS_AGE_KEY_CMD` (SOPS 3.10 or later), never in a file | Maintainer's machine |
| age recovery-test key | Decrypts the test-only secrets of the `recovery-test` overlay, never production's | Password manager; the `recovery-test` environment, limited to `main`, from P1 (#13) | `task recovery-test`; the scheduled recovery test (P1, #13) |
| age plan-encryption key | Encrypts the saved Terraform plan the `apply` workflow keeps as an artifact (S7, #7) | Password manager; its CI placement is settled in S7 (#7) | The `apply` workflow from S7 (#7) |
| GPG signing key | Signs the commits on `main`, the only key the node and Argo CD trust | Password manager and the maintainer's keyring, protected by a strong passphrase; public key published on GitHub; `gpg-agent` cache set to 0, so every signature asks for the passphrase | `task merge` (#4) only |

## Consequences

- **The firewall token CI holds from S7 (#7).** The `vps-config` apply token that the `apply` workflow gets from S7 (#7) can change the OVH firewall. It cannot reinstall the server or read its disk: the credentials for that never leave the maintainer's machine.
- **No API token can order or cancel the VPS.** The maintainer orders it by hand, on OVH's website ([ADR 0002](docs/adr/0002-order-by-hand.md)).
- **CI has no right on the tunnel.** The right to manage a tunnel also reads its token, and that token connects a machine in the server's place. So the tunnel and its routes are applied from the maintainer's machine only. From S7 (#7), CI changes the DNS and the Access rules, after the maintainer's approval: a harmful change there could open the SSH page to anyone. What holds then is SSH itself: a key only, no password, and a host key that the maintainer's machine knows.
- **What CI's Terraform states hold, accepted.** The states of `vps-config` and `cloudflare` hold the server's address, OVH's service name, the Access email, the host names of SSH and of the Kubernetes API, and the IDs of the zone and of the tunnel. They are not secrets, but they never go public: the bucket is private, and what CI prints of a plan has to leave them out (S7, #7). No secret belongs there: `task check-state` (#3) looks for one after each `apply` and in the `plan` workflow, which covers mistakes only.
- **The automated backup, accepted.** The VPS cannot be ordered without it ([OVH's catalogue](https://eu.api.ovh.com/1.0/order/catalog/public/vps?ovhSubsidiary=FR), read on 2026-12-30). It copies the server's disk, the `age` cluster key and the tunnel's token included. It shows OVH nothing that it cannot already read. But [OVH's guide](https://docs.ovhcloud.com/en/guides/bare-metal-cloud/virtual-private-servers/using-automated-backups-on-a-vps) does not say what becomes of a backup when the server is reinstalled, so this file assumes that it stays. A rebuild that finishes replaces the token ([ADR 0001](docs/adr/0001-bootstrap.md) says what to do when one does not). It does not replace the `age` key: if that key may have leaked, it takes a new key and a change of every secret that the old one opened, since the public history keeps them.
- **No repository secret, ever.** Any branch can rewrite a workflow file, and Renovate can edit workflows, so a repository secret is readable by anything that can push a branch. A condition in the workflow cannot prevent that. The repository never has an Actions secret: the tokens CI needs go only into environments that need the maintainer's approval, created with the workflows that use them (`infra-plan` and `infra-apply` from S7, #7; `recovery-test` from P1, #13). A branch can rewrite the workflow file, but it cannot release an environment's secrets without that approval. Until those workflows exist, `plan` and `apply` run from the maintainer's machine.
- **The repository is public from S1.** Everything pushed is public at once: commits, workflow logs, pull request comments and issues. The VPS IP, the OVH service name and the account IDs are never committed, not even in instance files. Two guards enforce this:
  - the `forbidden-values` pre-commit hook refuses a commit whose file names or contents hold a value listed in the maintainer's git-ignored `.forbidden-values` file, without printing it. It runs locally only, because CI cannot know the values without holding them;
  - the `ovh-vps-service-name` gitleaks rule in `.gitleaks.toml` refuses an OVH service name, locally and in CI.

  Their limits: a commit made with `--no-verify` skips the hook. `task merge` runs the same list on what it signs, the message, the author and the committer included, but a branch that was pushed is public by then. An IP or an account ID has no pattern gitleaks can know. Neither guard reads a commit's message, author or committer before `task merge`, and the list still reads no branch name, pull request text or issue. Review stays the last check.
- **Agents get this repository's issues in an agent sandbox VM (#31), not as the maintainer's user.** The sandbox is [keyless-agent-vm](https://github.com/Leynere/keyless-agent-vm). Its [threat model](https://github.com/Leynere/keyless-agent-vm/blob/main/THREAT_MODEL.md) says what it covers and what it does not. An agent reads text that others wrote, so this file assumes that it can be taken over at any time, and counts only on what is outside the VM. Not covered: an AI session that the maintainer runs under their own user, which has that user's rights: Claude Code's deny rules bind only its own file tools, and its documentation says its Bash sandbox is not a security boundary.
  - **What the VM does not hold:** a password manager session, a `gpg-agent` socket, a kubeconfig, or a key or token of any account. Agents use GitHub as a bot account, whose token a proxy outside the VM adds to the requests it allows.
  - **What an agent can still do:** read public sites, push to the bot's fork, which is public at once, open a pull request here and comment on it. Through any of these, it can also leak what it has read.
  - **What it cannot do here:** the bot has no role on this repository, so GitHub refuses it a push of a branch or a tag, the start of a workflow, a merge and a change of the settings. The workflows of its pull requests wait for the maintainer's approval.
  - **Why this does not reach the server:** the node (from #4) and Argo CD (from #8) apply a commit only when the maintainer's GPG key signed it, which no sandbox has. What remains: a harmful change that the maintainer reviews, misses and signs; and a flaw in the VM's hypervisor or in the proxy, which run on the maintainer's machine, where that key is.
  - **Why it gets no infrastructure identity, not even a read-only one:** reading OVH, Cloudflare, the Terraform state or the cluster's nodes shows the values that this repository never holds, and an agent's push is public before any review. The `forbidden-values` hook does nothing in the VM, where its list must stay absent. The sandbox's proxy can search what leaves for a list of its own, but it misses a value that is disguised on purpose.
- **Three rulesets guard `main` and the release tags.**
  - *Pull request*, on `main`: the checks pass and one approval is given, which a new push cancels, and the last push is approved by someone other than its author. So an app or a collaborator with write access cannot merge its own change alone. This matters because the node and Argo CD check the latest commit only: a change merged with GitHub's signature would reach the server under the maintainer's next signed squash. The maintainer bypasses it, because `task merge` (#4) pushes to `main`.
  - *Signed commits*, on `main`: every commit is signed, with no force push and no deletion. Nobody bypasses it.
  - *`v*` tags*: only the maintainer creates, moves or deletes one.

  Their limit: an admin credential, such as the maintainer's browser session or `gh` token, can edit or delete a ruleset. So none ever enters a sandbox. A stolen one can put a commit on `main`, but the node and Argo CD refuse it, and the merge procedure of #4 stops when the tip of `main` is not signed by the maintainer's key, so that no squash is built on it. It can also move `main` back to an older signed commit: the node refuses that too (#4), Argo CD does not (accepted risk, #8).
