# Threat model

**Status:** first entries, written with S1 (#1). P2 (#14) completes this file: architecture, co-tenancy, the threat-to-control table and what is deliberately left out.

This file names accounts, tokens and keys by role and scope only. It never holds a value, an account ID, an IP or an email.

## Roots of trust

Each of these accounts can take over or destroy the platform on its own:

| Account | What it controls |
|---|---|
| OVH | The VPS: rescue mode reads the whole disk, and the KVM console |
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

Every token and key is stored in the password manager with its scope written down, and fetched only when needed, never kept in a plain file. GitHub never holds one as a repository secret. Those CI needs go into environments that need the maintainer's approval, from S7 (#7) and P1 (#13).

| Name | Scope | Where it lives | Used from |
|---|---|---|---|
| OVH `vps-order` | Broad rights: orders the VPS | Password manager | Maintainer's machine only |
| OVH `vps-rebuild` | The rebuild route of this VPS only; it can reinstall the server with any code | Password manager | Maintainer's machine only (`task rebuild`), never CI |
| OVH `vps-config` plan | `GET` on the firewall of the VPS's IP | Password manager; the `infra-plan` environment (maintainer's approval) from S7 (#7) | Maintainer's machine; the `plan` workflow from S7 (#7) |
| OVH `vps-config` apply | Write on that firewall only | Password manager; the `infra-apply` environment (maintainer's approval) from S7 (#7) | Maintainer's machine; the `apply` workflow from S7 (#7) |
| Cloudflare plan | Read-only, scoped to the zone | Password manager; the `infra-plan` environment (maintainer's approval) from S7 (#7) | Maintainer's machine; the `plan` workflow from S7 (#7) |
| Cloudflare apply | Write access, scoped to the zone | Password manager; the `infra-apply` environment (maintainer's approval) from S7 (#7) | Maintainer's machine; the `apply` workflow from S7 (#7) |
| R2 `state` read-only | Reads the `state` bucket (`vps-config`, `cloudflare` stacks) | Password manager; the `infra-plan` environment (maintainer's approval) from S7 (#7) | `task plan`; the `plan` workflow from S7 (#7) |
| R2 `state` read-write | Reads and writes the `state` bucket | Password manager; the `infra-apply` environment (maintainer's approval) from S7 (#7) | `task apply`; the `apply` workflow from S7 (#7) |
| R2 `state-local` | The `state-local` bucket (`vps-order`, `tunnel`, `vps-rebuild` stacks) | Password manager only: it never leaves it | Maintainer's machine only |
| age cluster key | Decrypts the cluster's secrets in Git (C1, #8) | Password manager; delivered to the server at bootstrap through an `ephemeral` variable (S2, #2) | The server |
| age personal key | Edits the secrets in Git | Password manager, fetched only while editing through `SOPS_AGE_KEY_CMD` (SOPS 3.10 or later), never in a file | Maintainer's machine |
| age recovery-test key | Decrypts the test-only secrets of the `recovery-test` overlay, never production's | Password manager; the `recovery-test` environment, limited to `main`, from P1 (#13) | `task recovery-test`; the scheduled recovery test (P1, #13) |
| age plan-encryption key | Encrypts the saved Terraform plan the `apply` workflow keeps as an artifact (S7, #7) | Password manager; its CI placement is settled in S7 (#7) | The `apply` workflow from S7 (#7) |
| GPG signing key | Signs the commits on `main`, the only key the node and Argo CD trust | Password manager and the maintainer's keyring, protected by a strong passphrase; public key published on GitHub; `gpg-agent` cache set to 0, so every signature asks for the passphrase | `task merge` (#4) only |

## Consequences

- **The firewall token CI holds from S7 (#7).** The `vps-config` apply token that the `apply` workflow gets from S7 (#7) can change the OVH firewall. It cannot reinstall the server or read its disk: the rebuild token never leaves the maintainer's machine.
- **No repository secret, ever.** Any branch can rewrite a workflow file, and Renovate can edit workflows, so a repository secret is readable by anything that can push a branch. A condition in the workflow cannot prevent that. The repository never has an Actions secret: the tokens CI needs go only into environments that need the maintainer's approval, created with the workflows that use them (`infra-plan` and `infra-apply` from S7, #7; `recovery-test` from P1, #13). A branch can rewrite the workflow file, but it cannot release an environment's secrets without that approval. Until those workflows exist, `plan` and `apply` run from the maintainer's machine.
- **The repository is public from S1.** Everything pushed is public at once: commits, workflow logs, pull request comments and issues. The VPS IP, the OVH service name and the account IDs are never committed, not even in instance files. Two guards enforce this:
  - the `forbidden-values` pre-commit hook refuses a commit whose file names or contents hold a value listed in the maintainer's git-ignored `.forbidden-values` file, without printing it. It runs locally only, because CI cannot know the values without holding them;
  - the `ovh-vps-service-name` gitleaks rule in `.gitleaks.toml` refuses an OVH service name, locally and in CI.

  Their limits: a commit made with `--no-verify` skips the hook until `task merge` (#4) gates the merge, an IP or an account ID has no pattern gitleaks can know, and neither guard reads commit messages, branch names, pull request text or issues. Review stays the last check.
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
