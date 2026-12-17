# Threat model

**Status:** first entries, written with S1 (#1). P2 (#14) completes this file: architecture, co-tenancy, the threat-to-control table and what is deliberately left out.

This file names accounts, tokens and keys by role and scope only. It never holds a value, an account ID, an IP or an email.

## Roots of trust

Each of these accounts can take over or destroy the platform on its own:

| Account | What it controls |
|---|---|
| OVH | The VPS: rescue mode reads the whole disk, and the KVM console |
| Cloudflare | DNS, the tunnel, Access and the R2 buckets holding the Terraform state |
| GitHub | The repository, its workflows and, from P3 (#15), the environments holding CI tokens |
| The log backend | The server and cluster logs |
| OVH, as the domain registrar | The domain, and so every hostname and certificate |

Controls on every account:

- a passkey (Windows Hello, phone or password manager) where supported, otherwise TOTP;
- audit-log alerts where the account offers them;
- a registrar lock on the domain.

**Accepted risk: no hardware key** (decided on 2026-12-17, nothing paid). The keys live in a password manager on the maintainer's PC, so malware running on that PC while it is unlocked could still steal them.

## Tokens and keys

Every token and key is stored in the password manager with its scope written down, and fetched only when needed, never kept in a plain file. GitHub holds none of them before P3 (#15).

| Name | Scope | Where it lives | Used from |
|---|---|---|---|
| OVH `vps-order` | Broad rights: orders the VPS | Password manager | Maintainer's machine only |
| OVH `vps-rebuild` | The rebuild route of this VPS only; it can reinstall the server with any code | Password manager | Maintainer's machine only (`task rebuild`), never CI, even after P3 |
| OVH `vps-config` plan | `GET` on the firewall of the VPS's IP | Password manager; the `infra-plan` environment from P3 | Maintainer's machine; the `plan` workflow from P3 |
| OVH `vps-config` apply | Write on that firewall only | Password manager; the `infra-apply` environment from P3 | Maintainer's machine; the `apply` workflow from P3 |
| Cloudflare plan | Read-only, scoped to the zone | Password manager; the `infra-plan` environment from P3 | Maintainer's machine; the `plan` workflow from P3 |
| Cloudflare apply | Write access, scoped to the zone | Password manager; the `infra-apply` environment from P3 | Maintainer's machine; the `apply` workflow from P3 |
| R2 `state` read-only | Reads the `state` bucket (`vps-config`, `cloudflare` stacks) | Password manager; the `infra-plan` environment from P3 | `task plan`; the `plan` workflow from P3 |
| R2 `state` read-write | Reads and writes the `state` bucket | Password manager; the `infra-apply` environment from P3 | `task apply`; the `apply` workflow from P3 |
| R2 `state-local` | The `state-local` bucket (`vps-order`, `tunnel`, `vps-rebuild` stacks) | Password manager only: it never leaves it | Maintainer's machine only |
| age cluster key | Decrypts the cluster's secrets in Git (C1, #8) | Password manager; delivered to the server at bootstrap through an `ephemeral` variable (S2, #2) | The server |
| age personal key | Edits the secrets in Git | Password manager, fetched only while editing through `SOPS_AGE_KEY_CMD` (SOPS 3.10 or later), never in a file | Maintainer's machine |
| age recovery-test key | Decrypts the test-only secrets of the `recovery-test` overlay, never production's | Password manager; the `recovery-test` environment, limited to `main`, from P3 | `task recovery-test`; the scheduled recovery test from P3 (P1, #13) |
| age plan-encryption key | Encrypts the saved Terraform plan the `apply` workflow keeps as an artifact (S7, #7) | Password manager; its CI placement is settled in S7 (#7) | The `apply` workflow from P3 |
| GPG signing key | Signs the commits on `main`, the only key the node and Argo CD trust | Password manager and the maintainer's keyring, protected by a strong passphrase; public key published on GitHub; `gpg-agent` cache set to 0, so every signature asks for the passphrase | `task merge` (#4) only |

## Consequences

- **The firewall token CI holds from P3.** The `vps-config` apply token that the `apply` workflow gets from P3 (#15) can change the OVH firewall. It cannot reinstall the server or read its disk: the rebuild token never leaves the maintainer's machine.
- **No secret in GitHub before P3.** Any branch can rewrite a workflow file, and Renovate can edit workflows, so a repository secret is readable by anything that can push a branch. A condition in the workflow cannot prevent that. Until P3, `plan` and `apply` run from the maintainer's machine, and the repository has no Actions secret. From P3, the tokens go into environments that need the maintainer's approval.
- **Agents run in a separate WSL user.** That user has no password manager session, no `gpg-agent` socket, no kubeconfig and no write token. Claude Code's deny rules bind only its own file tools, and its documentation says its Bash sandbox is not a security boundary, so neither can stop a prompt-injected agent running as the maintainer's user. Agents commit unsigned on their branches; only `task merge` (#4) signs and writes `main`.
