# `hardened-k8s-baseline`: implementation plan

> **Frozen on 2026-12-17.** The GitHub issues and milestones are the source of truth from now on: this file is kept as the record of how the plan was built, and is not updated.

Written on 2026-12-16, regrouped and translated on 2026-12-17, then revised the same day after three independent reviews. The architecture decisions are kept in my private notes: this file does not reopen them, it turns them into work.

**How it was used**: each stage became a milestone and each `S`, `C` or `P` entry an issue, with its text as the issue body; each row of [Later](#later) became an issue labelled `later`.

**Conventions**
- Every issue ends with a **verifiable done criterion** (a command, a test, an observable result), never "it's done".
- Entries marked **Decision** produce a short ADR in `docs/adr/` (context, options, choice, consequences). They double as material for the article.
- Suggested labels: `infra`, `ansible`, `cluster`, `ci`, `security`, `docs`, `decision`.
- Effort is given in days, only to compare and order the work.
- Nothing paid: free tiers and free alternatives only.

## Private phase (until P3)

The repo stays private until P3. On GitHub Free, a private repo has **no environments** (so no required reviewers, no environment secrets), **no rulesets or branch protection**, and Harden-Runner's free tier does not cover it. The configuration is still written in its final form from day one, so going public only flips switches:

| What | Private phase | From P3 (public) |
|---|---|---|
| Checks, k3d tests, image builds | GitHub-hosted runners in the private repo (2,000 free minutes a month; ~600 estimated) | Same, unlimited minutes |
| Terraform `plan` | **From my machine** with `task plan`. The `plan` workflow is committed but disabled, and GitHub holds **no secret at all**: a branch can rewrite any workflow file, so a condition in the workflow would not keep repository secrets from Renovate or an agent (S7). | Workflow enabled, `infra-plan` environment with my approval |
| Merge to `main` | `task merge` on my machine, from a clean checkout of `main`: checks green on the exact commit, one signed squash commit (S4) | Same, pushed through the ruleset bypass |
| Terraform `apply` | **From my machine** with `task apply`, the same commands as the workflow, tokens fetched from the password manager. The `apply` workflow is committed but disabled. | Workflow enabled for `vps-config` (firewall only) and `cloudflare`, `infra-apply` environment with my approval. The rebuild always stays on my machine (S2). |
| Monthly recovery test | `task recovery-test` from my machine, workflow disabled | Scheduled workflow enabled |
| Rulesets on `main`, private vulnerability reporting, approval for fork pull requests, Harden-Runner | Not available | Switched on |

Optional: `act` runs the workflow files locally in Docker, to try a workflow change before pushing it. It has no OIDC token (so no keyless signing) and ignores environments, so it does not replace the steps above.

## Target layout

Personal values (domain, account IDs, emails, sizes) live **only** in the instance files, so the reusable base could serve someone else, for example a client.

```
hardened-k8s-baseline/
├── terraform/                # instance: my OVH and Cloudflare deployment
│   ├── root.hcl              # Terragrunt: R2 backend, provider versions
│   ├── vps-order/            # orders the VPS (from my machine only, state in the local-only bucket)
│   ├── tunnel/               # named tunnel (from my machine only, state in the local-only bucket)
│   ├── vps-rebuild/          # rebuild through the API with the bootstrap secrets (from my machine only, local-only bucket)
│   ├── vps-config/           # OVH network firewall (CI from P3)
│   ├── cloudflare/           # DNS, tunnel routes, WAF, Access (CI from P3)
│   └── recovery-test/        # Public Cloud instance for the monthly recovery test
├── ansible/
│   ├── roles/                # base: os hardening, cloudflared, k3s, gvisor, ansible_pull
│   ├── inventory/            # instance: my values
│   ├── collections/          # vendored from requirements.yml, so the node only runs signed commits
│   ├── site.yml
│   └── requirements.yml      # devsec.hardening and other collections, pinned
├── bootstrap/                # dropped into /var/lib/rancher/k3s/server/manifests: Argo CD (vendored chart) and the root app
├── manifests/
│   ├── base/                 # base: platform components (Kustomize), standard Kubernetes only (no k3s or Traefik resources)
│   └── overlays/             # instance: prod, recovery-test
├── policies/                 # base: Kyverno policies and their tests (kyverno test)
├── .github/workflows/
├── docs/
│   ├── adr/
│   └── runbooks/             # recovery, incident, break-glass, token rotation, re-anchor, signing key loss
├── .mise.toml                # pinned tool versions
├── Taskfile.yml              # the same commands locally and in CI
├── README.md
├── THREAT_MODEL.md
├── SECURITY.md
└── CONTRIBUTING.md
```

## Overview

| Stage | Outcome | Issues | Effort |
|---|---|---|---|
| 1. Server | A server with no open port, rebuilt from Git and watched | S1 to S7 | 7.5 d |
| 2. Cluster | A signed app running on a hardened cluster | C1 to C5 | 4.25 d |
| 3. Proof and release | A public repo with its evidence | P1 to P3 | 2.75 d |
| **Total** | | **15 issues** | **~14.5 d** |

The architecture decisions estimated 5.5 d; the breakdown and two security and quality reviews brought it to about 15 d. The first independent review of 2026-12-17 then:
- **removed** work: a first-boot script exists in the OVH API (S2 shrinks), built-in Pod Security Admission replaces Kyverno's copy of "restricted", no system-upgrade-controller, Argo CD without UI or Dex, no OIDC for `kubectl` in v1, backups and periodic node-side kube-bench moved to [Later](#later);
- **fixed** contradictions: one owner for the Argo CD install, one source of truth for the k3s version, signed merges compatible with the ruleset, a recovery test that holds no production key;
- **added** a gVisor sandbox for internet-facing pods, kubelet reservations, audit-log rotation, and the base/instance split.

A second independent review the same day found:
- **two checks that did not hold**: pull request jobs could read the bootstrap secrets (cluster `age` key, tunnel token) from the Terraform state, and S4 needed a server that only the S5 rebuild could deliver. Now the secrets are `ephemeral` and the tunnel has its own local-only stack (S2), and the first rebuild moves into S4;
- **gaps**: rollback to an older signed commit, Helm charts and Galaxy collections outside the signature checks, nftables blocking pod traffic, Falco blind inside gVisor, a KVM break-glass with no password to type, a Turnstile check that a WAF rule cannot do, no metrics;
- **cuts**: the kube-bench gate in k3d (its nodes are containers), kube-score, the Scorecard workflow.

A third independent review the same day found:
- **fixes that did not hold**: a rebuild applied from CI after P3 would have needed the bootstrap secrets in GitHub (the rebuild now has its own local-only stack); the bypass on a single ruleset also skipped the signature rule; a condition on the pull request author cannot protect repository secrets, since a branch can rewrite the workflow (no secret in GitHub before P3); Falco's gVisor engine is deprecated since Falco 0.43; OVH rescue mode is documented over SSH only;
- **gaps**: `task merge` ran the pull request's own code just before signing; agents run as my user, where Claude Code's deny rules are not a security boundary; S3 to S6 needed DNS and Access pieces only added in S7; the Argo CD trust anchor; the log agent's PSA exemption; re-anchoring after a history rewrite;
- **additions for the proof**: a kind job showing the base runs on standard Kubernetes, a short demo video, the threat-to-control table at the top of the README; Checkov on manifests cut.

The reviews' own estimates for someone new to Kubernetes were 20 to 35 days. Kept here as an opinion: effort is only used to order the work.

## Critical path

```
S1 → S2 → S4 → S5 → S6 → C1 → C2 ──┬→ C3 → P1 → P2 → P3
               └→ S7 ──────────────┘
```

S3 runs alongside S2. C4 branches off C2 and feeds P1. C5 branches off C3 and stays off the critical path.

---

## Stage 1: a server with no open port, rebuilt from Git

### S1 Preparation: accounts, tokens, keys, repo skeleton and base CI

**Goal**: gather every access before the first line of code, each one scoped to the minimum, none in Git, and a repo that rejects obvious mistakes from the first commit.

**Tasks**
- [ ] Private repo `hardened-k8s-baseline`, my public contact address (not my personal one) in the repo's local git config, verified on GitHub.
- [ ] Actions settings: SHA pinning **enforced** (not just practised), allow-list of actions, `GITHUB_TOKEN` read-only by default, Actions not allowed to create or approve pull requests.
- [ ] **Third-party accounts are roots of the platform**: OVH (rescue mode reads the whole disk, KVM console), Cloudflare (DNS, tunnel, Access, R2), GitHub, the log backend, and OVH again as the domain registrar. On each one: a passkey (Windows Hello, phone or password manager, all free) where supported, otherwise TOTP; audit-log alerts where offered. Registrar lock on the domain. No paid hardware key (decided on 2026-12-17).
- [ ] **Keys out of reach of the agents running on my PC** (a prompt injection in any project could read plain files, and an agent runs with my user's rights):
  - **Agents working on this repo run in a separate WSL user (or a devcontainer)** with no password manager session, no `gpg-agent` socket, no kubeconfig and no write token. Claude Code's deny rules only bind its own file tools, and its docs say its Bash sandbox is not a security boundary, so they cannot be the barrier.
  - GPG signing key protected by a strong passphrase, published on GitHub. **Only `task merge` signs** (S4): agents commit unsigned on their branches. `gpg-agent` cache set to **0**, so every signature asks for the passphrase. GPG rather than SSH signing: Argo CD only verifies GPG.
  - OVH `vps-order` token and all write tokens fetched from the password manager only when needed, never in a file.
- [ ] OVH tokens, each with an explicit **route allow-list** (the API also offers snapshot download and console URLs, which none of them gets):
  - `vps-order`: broad rights, kept on my machine only;
  - `vps-rebuild`: the rebuild route of this VPS only, kept on my machine only (it can reinstall the server with any code);
  - `vps-config` **plan**: `GET` on the firewall of the VPS's IP;
  - `vps-config` **apply**: write on that firewall only. Consequence written in the threat model: the token CI holds from P3 can change the firewall, not reinstall or read the server.
- [ ] Cloudflare tokens: one read-only (plan), one with write access (apply), both scoped to the zone.
- [ ] Two R2 buckets for Terraform state (R2 tokens can be scoped to one bucket):
  - `state` for `vps-config` and `cloudflare`, with two keys: read-only (plan) and read-write (apply);
  - `state-local` for the stacks applied only from my machine (`vps-order`, `tunnel`, `vps-rebuild`), whose key never leaves the password manager.
- [ ] `age` keys for secrets in Git (see C1):
  - the cluster's key, delivered at bootstrap (S2);
  - my personal key for editing, kept in the password manager and fetched only when editing (`SOPS_AGE_KEY_CMD`, SOPS 3.10 or later), never stored in a file;
  - a **separate recovery-test key**, the only one GitHub will ever hold (P1).
  - Plus a key to encrypt Terraform plans (S7).
- [ ] **No secret in GitHub before P3**: any branch can rewrite a workflow file, and Renovate can edit workflows, so a repository secret is readable by anything that can push a branch. `plan` and `apply` run from my machine until P3, when the tokens go into environments that need my approval.
- [ ] Layout above, `.gitignore` (state, plans, `.terraform/`, keys). Rule written in the README: personal values only in instance files.
- [ ] Tool versions pinned with `mise` (Terraform, Terragrunt, kubectl, Helm, Kyverno CLI, Ansible…), the same locally, in CI and in agent sessions.
- [ ] `Taskfile` with the commands CI runs (`task lint`, `task test`, `task plan`, `task apply`…), so local and CI never drift, plus `task merge` (S4) and `task check-state` (S2).
- [ ] `pre-commit`: gitleaks, `terraform fmt`, `terragrunt hcl fmt`, `ansible-lint`, `yamllint`, actionlint, shellcheck.
- [ ] Pull request workflow: `pre-commit run --all-files` (the same hooks, enforced), gitleaks, zizmor, Renovate config validator. `permissions: contents: read` by default, actions pinned by SHA, never `pull_request_target`.
- [ ] Renovate: actions (SHA), images (digest), Terraform providers, Ansible collections, the k3s version. `minimumReleaseAge` of 3 to 7 days, so a hijacked release is usually caught before it is adopted. No automerge on this repo. Pull requests **grouped** (actions, images, providers, collections) and opened **once a week**: each one ends in a signed local merge, so ungrouped updates (10 to 30 a month) would eat the maintenance time.
- [ ] Pull request and issue templates.

**Done when**
- every token and key is stored in the password manager with its scope written down, and the repo has no Actions secret;
- a test pull request containing a fake secret is blocked by the local hook, then by CI and by `task merge` when the hook is bypassed with `--no-verify`;
- an action referenced by tag instead of SHA is refused;
- every account in the list has a passkey or TOTP, and no key or broad token sits in a plain file on my PC;
- from the agents' WSL user, the password manager, the GPG key and the kubeconfig cannot be reached.

**Effort**: 1.5 d

### S2 Decision: bootstrap through the rebuild API, secrets kept out of the state

**Goal**: settle how the server goes from "fresh OS" to "Ansible runs" with no inbound port, and how its secrets get there without landing in a state that CI can read. The OVH rebuild API (`POST /vps/{serviceName}/rebuild`, in beta) accepts `publicSshKey` and `postInstallScript` ("Bash script run once on first boot after reinstall"), checked on 2026-12-17.

**Already settled by the reviews**:
- the API is called from a `terraform_data` resource in a **`vps-rebuild` stack applied only from my machine** (state in `state-local`, token limited to the rebuild route). Provider 3.0.0-rc.1 (2026-12-15) exposes the same options on `ovh_vps` (`installation.post_installation_script`, `installation.ssh_key`), but changing the script does not reinstall the server, and destroying the resource terminates the VPS: a `-replace` would cancel the server instead of rebuilding it;
- the rebuild never runs in CI, even after P3: it needs the bootstrap secrets, and GitHub holding them would break "CI holds no key". A rebuild is `task rebuild` from my machine.

**Questions to settle**
- [ ] **Bootstrap secrets** (the `ansible-pull` deploy key while the repo is private, the tunnel token, the cluster's `age` key; the trusted GPG public key is not a secret) are passed as Terraform **`ephemeral` variables** (Terraform 1.10 or later, allowed in provisioner blocks), used only in the API call, so they never reach the state or a plan file. They come from the password manager at `task rebuild`.
- [ ] The script also passes the **current `main` commit** as the starting point of the ancestry check (S4), and **deletes itself and its traces** (the copy OVH leaves on disk, logs) once the secrets are in place.
- [ ] `task check-state`: pulls every state CI can read and runs gitleaks on it, plus a search for `AGE-SECRET-KEY` and private key headers. Run after each `apply`, and in the `plan` workflow from P3 (S7).
- [ ] **Tunnel**: its token is written to the state of whichever stack creates it. So the tunnel lives in a `tunnel` stack applied only from my machine, with its state in the `state-local` bucket (S1) that no CI key reads. The `cloudflare` stack only receives the tunnel ID, which is not a secret.
- [ ] What still reaches a state CI can read: identifiers (IP, service name, the Access email), no secret. Accepted and written in the threat model.
- [ ] **Break-glass if Ansible fails on first boot**: with `doNotSendPassword`, the KVM console has no password to type. Use OVH **rescue mode** instead: it boots a rescue system and emails temporary SSH credentials, and the server's disk is mounted and repaired from there. OVH documents rescue access over SSH only, so the procedure opens port 22 in the OVH firewall **for my IP only** during the repair (`task break-glass`, from my machine with the firewall write token), then closes it. Write the procedure down; it is tried in S5, once the firewall exists.

**Done when**: ADR `0001-bootstrap` is merged, with the secret delivery and the break-glass procedure.

**Depends on**: S1
**Effort**: 0.5 d

### S3 VPS, tunnel and SSH through Access

The tunnel and the Access pieces come in this stage: without them, a server with no open port can only be reached through rescue mode.

**Tasks**
- [ ] R2 backend in `root.hcl`, with `use_lockfile`: R2 supports the conditional writes it relies on (`If-None-Match: *`); test it once.
- [ ] `vps-order` stack (state in `state-local`): `ovh_vps` VPS-2, no commitment, `do_not_send_password = true`, `prevent_destroy`, provider version pinned. Service name and IP as `sensitive` outputs.
- [ ] `tunnel` stack (state in `state-local`, applied from my machine only): the named tunnel, whose token stays out of any state CI reads (S2).
- [ ] `cloudflare` stack, the parts the next stages need to reach the server: the **SSH and Kubernetes API hostnames** (proxied DNS records), the matching **tunnel ingress rules** (tunnel ID as an input, from the `tunnel` stack), and an **Access application for each**, with a policy whose email comes from a **variable**, never in clear in the repo. Without them, S4 has no SSH and S6 no `kubectl`.
- [ ] On my machine: `cloudflared access ssh` in `~/.ssh/config`, and `cloudflared access tcp` for the API.

**Done when**
- `vps-order` and `tunnel` applied from my machine after reading the plan, and the OVH service list shows **a single** VPS (risk #1118);
- the SSH and API hostnames answer with the Access page (the server is not connected yet).

**Depends on**: S1
**Effort**: 1 d

### S4 Ansible: OS hardening, cloudflared, `ansible-pull` with signed commits

**Tasks**
- [ ] **First rebuild** with the S2 script (`vps-rebuild` stack, `task rebuild`, versioned script, secrets as `ephemeral` variables): it installs `cloudflared` and runs Ansible once. Without it, the server from S3 has no key, no password and no tunnel, so nothing in this stage could be tested. The OVH firewall and the proof of a rebuild with no manual step stay in S5.
- [ ] Collections **vendored** into `ansible/collections/` from a pinned `requirements.yml`: what runs on the node then comes from a signed commit, like the rest. Renovate bumps `requirements.yml`, and a task vendors the new version.
- [ ] `devsec.hardening`: `os_hardening` and `ssh_hardening` roles (key only). `os_hardening` disables IP forwarding by default, which breaks pod networking: `sysctl_overwrite` with `net.ipv4.ip_forward: 1`. snapd removed: `os_hardening` blocks the squashfs filesystem it needs.
- [ ] nftables: deny all inbound, consistent with the OVH firewall, in a **dedicated `inet` table** (IPv4 and IPv6). A drop in any table is final, so the same table must accept the cluster's own traffic: interfaces `cni0` and `flannel.1`, the pod network `10.42.0.0/16` and the service network `10.43.0.0/16` (k3s defaults). Never `flush ruleset`: it would wipe the rules k3s writes on every run.
- [ ] Automatic security updates, with a **reboot policy**: kernel patches only take effect after a reboot. **Decision**: automatic reboot in a fixed low-traffic window (simplest on one node) or kured. The short downtime is accepted and written in the README.
- [ ] `cloudflared` as a systemd service **on the host**, forced to `http2` (the OVH firewall drops QUIC). On the host rather than in the cluster, so SSH access survives a broken cluster.
- [ ] `ansible-pull` systemd timer (frequency to set, for example hourly) with `--verify-commit`, and the trusted GPG public key delivered at bootstrap (S2). `--verify-commit` only checks the checked-out commit, so a wrapper fetches, refuses a new commit that does not descend from the last applied one (`git merge-base --is-ancestor`, starting point passed by the S2 script), then runs `ansible-pull -C <that verified commit>`, so a push between the check and the run changes nothing. An older signed commit force-pushed to `main` (an older k3s, a removed rule) is not applied.
- [ ] **Decision: how signed commits reach `main`.** Recommendation: the server trusts **my key only**, not GitHub's `web-flow` key. `task merge` is the only way into `main`, and it never runs code from the branch it merges:
  1. it works from a **clean checkout of `main`**, with `main`'s `Taskfile` and scripts;
  2. it reads the pull request's check results through the GitHub API, and runs gitleaks on the diff;
  3. it creates **one signed squash commit** (the passphrase prompt) and pushes it to the pull request's branch;
  4. it waits until CI is green on **that exact commit**;
  5. it fast-forwards `main` to it, and GitHub marks the pull request as merged.

  This makes it the real merge gate: GitHub cannot block a merge done locally. Agents and Renovate commit on their branches without my key; only the squash needs it, since `ansible-pull` and Argo CD check the latest commit. From P3, the pull request ruleset lets me bypass it for that push; the signature ruleset has no bypass, and the squash is signed anyway. Consequence for the threat model: a stolen GitHub session can push, but the server refuses anything not signed by my key, so taking over the GitHub account is not enough to take over the server.
- [ ] Heartbeat after each successful run to a free dead man's switch service, which emails me when a run is missing. This is the server's first monitoring, from day one: it catches both a dead server and a broken pull.
- [ ] `ansible-lint` green in CI.

**Done when**
- `ansible-playbook --check --diff` shows no change after a first run, and `ssh` through Access works;
- a manual change on the server is reverted on the next run;
- a commit not signed by my key (unsigned, or merged in the GitHub web UI) makes `ansible-pull` **fail** without applying anything;
- forcing `main` back to an older signed commit makes the run fail without applying anything;
- a branch whose `Taskfile` was changed to run a command is merged by `task merge` without that command ever running;
- stopping the timer triggers an email.

**Depends on**: S2, S3
**Effort**: 1.75 d

### S5 OVH network firewall and rebuild with no manual step

**Tasks**
- [ ] `ovh_ip_firewall`: it is stateless and limited to 20 rules per IP. Deny all inbound except TCP "established", plus replies to DNS (UDP source port 53) and NTP (UDP source port 123), or DNS over TLS so TCP covers it.
- [ ] **IPv6**: OVH documents its network firewall for IPv4 only. **Decision**: disable IPv6 on the public interface (nothing needs it: GitHub does not answer over IPv6 anyway), or keep it with the `inet` nftables table (S4) as its only barrier.
- [ ] IP and service name as `sensitive` variables, absent from outputs.
- [ ] `task break-glass` (S2): opens port 22 for my IP only, then closes it.

**Done when**
- `task rebuild` (a `-replace` of the rebuild resource) rebuilds the machine up to `ssh` through Access with no manual step;
- the rescue procedure (S2) has worked once on this server, and port 22 is closed again afterwards;
- a scan from outside (`nmap -Pn` on every TCP port, plus common UDP ports) finds **no open port**, over IPv4 and IPv6;
- DNS resolution and time sync work on the server.

**Depends on**: S4
**Effort**: 0.5 d

### S6 Hardened k3s

**Tasks**
- [ ] Pinned binary, checksum verified against the release's `sha256sum-amd64.txt` (no `curl | bash`). The version lives in the Ansible inventory, bumped by Renovate and tested in k3d first (C4). **No system-upgrade-controller**: with `ansible-pull` it would make two sources of truth for the k3s version.
- [ ] Options from the k3s CIS hardening guide: `protect-kernel-defaults`, `secrets-encryption`, API audit log **with rotation** (`audit-log-maxage`, `audit-log-maxbackup`, `audit-log-maxsize`).
  - `protect-kernel-defaults` makes the kubelet exit unless the kernel settings match: `vm.overcommit_memory=1`, `vm.panic_on_oom=0`, `kernel.panic=10`, `kernel.panic_on_oops=1`, set by Ansible (`sysctl_overwrite`) beforehand.
  - `secrets-encryption` keeps its key on the same disk: it protects copies of the datastore, not a compromised node. Said as such in the README.
- [ ] **Pod Security Admission** (built in), configured through `admission-control-config-file`: **"restricted" by default for the whole cluster**, so a namespace created without labels is not left open, with named exemptions (`kube-system`, Falco's namespace, the log agent's namespace, which needs `hostPath` to read the journal, pod logs and the audit log), each justified. Fail-closed by nature, no extra RAM. Kyverno only adds what PSA does not cover (C2).
- [ ] Kubelet: `kube-reserved`, `system-reserved` and eviction thresholds, so memory pressure evicts pods before the kernel kills k3s or `cloudflared`; image garbage collection thresholds for the 75 GB disk; PID limit (`pod-max-pids`) against fork bombs.
- [ ] **gVisor** (`runsc`) installed by Ansible and exposed as a `gvisor` RuntimeClass, for internet-facing pods (C2). It runs without nested virtualization. Falco does not see inside gVisor sandboxes, and its gVisor engine is deprecated since Falco 0.43: gVisor is the barrier, and Falco watches for escapes from the host side (C5).
- [ ] `servicelb` disabled (no LoadBalancer: everything comes in through the tunnel). **Decision**: keep Traefik (bundled, light) as the ingress behind `cloudflared`.
- [ ] Datastore: default SQLite. The cluster is rebuilt from Git; a second node could still join later.
- [ ] `kubectl` from my machine through Cloudflare Access (the API hostname and Access application from S3, never exposed in clear).
- [ ] The k3s admin certificate grants full rights for a year and can only be revoked by rotating the cluster CA: kept offline in the password manager as break-glass, not in `~/.kube`. Daily access through a **short-lived, non-admin client certificate** (Kubernetes CSR API with `expirationSeconds`, for example 30 days) bound to an RBAC role.
- [ ] Same options written to a file shared with the k3d CI (C4).

**Done when**
- `kubectl get nodes` answers from my machine through Access with the daily certificate, the admin certificate absent;
- a root pod is refused by PSA alone in a new namespace created without labels;
- a test pod runs under the `gvisor` RuntimeClass;
- kube-bench (k3s profile) runs on the node and its report is archived.

**Depends on**: S5
**Effort**: 1 d

### S7 Infrastructure as GitOps: Terragrunt, plan and apply workflows, full Cloudflare stack

**Tasks**
- [ ] Shared `root.hcl` (R2 backend, versions), dependencies between stacks (`vps-config` reads `vps-order`). `vps-order`, `tunnel` and `vps-rebuild` excluded from any CI run.
- [ ] Static checks on every pull request: `terraform validate`, tflint, Checkov on Terraform. No secret needed.
- [ ] `task plan` locally for every infrastructure change, before `task merge`, with a **summary** (resources and actions from a filtered `terraform show -json`).
- [ ] `plan` workflow written in its final form but **disabled** until P3: touched stacks only, `infra-plan` environment **with my approval**, read-only tokens, a read-only R2 key on the `state` bucket, `-lock=false`, `task check-state`, and the same summary as a pull request comment, never the full plan (logs are public). The approval is what protects the tokens: a branch can rewrite the workflow file, but not release an environment's secrets without me.
- [ ] `apply` workflow written in its final form (saved plan, `age`-encrypted artifact with one-day retention, `concurrency` of one `apply` per stack, `infra-apply` environment) but **disabled** until P3. Until then, `task apply` runs the same commands from my machine.
- [ ] Full `cloudflare` stack: tunnel routes to Traefik for the apps, WAF rules (the SSH and API pieces already came in S3).
- [ ] Zone hardening: DNSSEC (DS record at OVH, the registrar, through Terraform if the provider allows it), CAA records, minimum TLS 1.2, HSTS, Always Use HTTPS, one rate-limiting rule (free tier).
- [ ] Access: short sessions and a strong second factor required through the identity provider.

**Done when**
- `terragrunt run --all plan` (without `vps-order`) shows no change;
- `task plan` on a change to a WAF rule shows the expected summary, with no IP or account ID in it;
- `task check-state` finds no secret in any state CI will read;
- `task apply` applies exactly the reviewed plan, and no `apply` happens any other way;
- an external TLS and DNS check (for example SSL Labs and a DNSSEC validator) confirms the zone settings.

**Depends on**: S5
**Effort**: 1.25 d

---

## Stage 2: a signed app running on a hardened cluster

### C1 Argo CD Core and secrets in Git

**Tasks**
- [ ] **Argo CD Core** (the official install without API server, UI or Dex): driven with `argocd --core` and `kubectl` through Access, using the RBAC of my daily certificate. Less RAM, nothing to expose, no built-in `admin` account.
- [ ] **One owner for the install**: Ansible drops an Argo CD `HelmChart` (pinned version) and the root Application into the k3s manifests directory; the k3s helm-controller owns the Argo CD install. Argo CD manages only Applications and AppProjects (app of apps), **not itself**, so the two never fight over the same release.
- [ ] **Trust anchor shipped with the install**: the root Application's AppProject, with `sourceIntegrity` and the trusted key, is dropped by Ansible next to the HelmChart, never synced by Argo CD itself, and never the `default` project. Otherwise a change in Git could switch the signature check off before it is checked.
- [ ] **Charts outside the signature checks**: commit signatures cover Git, not a chart pulled from an HTTP Helm repository, whose content can change behind the same version. Argo CD's chart is vendored into Git (the HelmChart's `chartContent`), and every platform chart Argo CD deploys (Kyverno, Falco, the log agent…) is either vendored or pulled from an OCI registry **pinned by digest**.
- [ ] Argo CD kept lean for a single node: ApplicationSet controller disabled, single replicas, memory limits on each component.
- [ ] AppProject restricted: source repos limited to mine, allowed destination namespaces, allow-list of cluster-wide resources. Without it, whoever controls one Application can deploy anything anywhere.
- [ ] Commit signature verification with **`sourceIntegrity`** (`gpg` mode `head`, my key only): the older `signatureKeys` field is deprecated since Argo CD 3.5. GPG only. Limits to note: it covers Git sources, not Helm charts pulled from a registry (hence the vendoring above); and no mode prevents a rollback: `strict` checks that every ancestor is signed, not that the commit is recent, so an older signed commit force-pushed to `main` would be synced. Accepted risk in the threat model; the ancestry check protects the node (S4), and from P3 the signature ruleset blocks force pushes for everyone (P3).
- [ ] Read access to the repo while it is private (deploy key, a bootstrap secret from S2).
- [ ] **Decision: secrets in Git.** Argo CD warns against decrypting secrets while generating manifests: the result sits in plain text in its Redis cache. So no decryption plugin in the repo-server. Options: SOPS with `age`, decrypted by a **dedicated controller** that turns encrypted resources into Secrets (Argo CD only ever sees ciphertext); or Sealed Secrets with its key backed up. Recommendation: SOPS with a dedicated controller, since the `age` keys already exist (S1) and also serve Ansible and Terraform.
- [ ] Written rotation procedure: if the cluster key leaks, the public history becomes readable, so **every** secret is rotated.

**Done when**
- after a rebuild, Argo CD reinstalls and syncs on its own, and a commit not signed by my key is refused at sync;
- a test secret encrypted in Git is decrypted in the cluster after a full rebuild, and never appears in clear in Argo CD's cache;
- an Application pointing to another repo or to a forbidden namespace is refused;
- a signed commit that edits the root AppProject in Git changes nothing in the cluster.

**Depends on**: S6
**Effort**: 1 d

### C2 Kyverno, NetworkPolicies, quotas and the gVisor rule

**Tasks**
- [ ] Kyverno on top of PSA, for what PSA does not cover: read-only root filesystem, liveness and readiness probes required.
- [ ] Signed images: `verifyImages` scoped to my registry (`ghcr.io/<account>/*`), keyless cosign signature, GitHub Actions OIDC issuer and build workflow identity.
- [ ] Third-party images: **digest pinning required for all images outside `kube-system`** (no `latest`, no bare tag). k3s's own images there use tags set by the k3s version, which Renovate and the checksum of the binary already pin. Signatures verified for projects that publish them, to check image by image (Argo CD, Kyverno, Falco…). This partly closes the open point on the scope of image signatures in my architecture decisions.
- [ ] **Internet-facing namespaces must use the `gvisor` RuntimeClass** (Kyverno rule on a namespace label). The node also holds the cluster's `age` key, the tunnel token and the deploy key: a container escape from the public challenge must hit gVisor first.
- [ ] **Decision**: what happens when Kyverno is down. With PSA enforcing the pod rules, the question only covers image checks and the extra rules. Recommendation: fail-closed, with system namespaces excluded so recovery still works.
- [ ] Documented, named exceptions (Falco, the log agent): one `PolicyException` per namespace, each justified, matching the PSA exemptions (S6).
- [ ] Kyverno kept lean for a single node: admission controller as is, background scans and policy reports limited, single replicas, memory limits on each controller.
- [ ] `kyverno test` suites in `policies/`, run on every pull request.
- [ ] Default deny-all in every application namespace, then explicit openings (DNS, ingress from Traefik).
- [ ] ResourceQuota and LimitRange in every application namespace, so a compromised app cannot starve the node.
- [ ] Minimal RBAC, `automountServiceAccountToken: false` by default.

**Done when**
- `kyverno test` passes in CI; on the cluster, an unsigned image from my registry, an image referenced by tag only, and a pod without `gvisor` in an internet-facing namespace are refused;
- from a test pod, unauthorized traffic to another namespace and to the internet fails;
- with Kyverno stopped, an application pod is refused while system components still start;
- a pod exceeding its namespace quota is refused.

**Depends on**: C1
**Effort**: 1 d

### C3 Image pipeline and first app

**Tasks**
- [ ] Workflow: build, blocking Trivy scan, keyless cosign signature through OIDC, push to GHCR, image referenced by digest. Note: keyless signing writes the repo and workflow identity to the public Rekor log, so the repo name becomes public before P3. Accepted.
- [ ] SBOM (CycloneDX, generated by Trivy) and build provenance (SLSA), both attested with cosign next to the signature. Verifying them in Kyverno comes [later](#later).
- [ ] While the repo is private, the GHCR package is private too: pull secret in the cluster.
- [ ] **Decision**: first app is either the site copy (nginx serving the Astro build) on `k8s.<domain>` with `noindex`, or a minimal app. The site copy validates rootless pods, signing, NetworkPolicies, gVisor and the tunnel, and serves as the smoke test (P1).

**Done when**: the app answers on its subdomain under gVisor; the same image, modified and unsigned, is refused by Kyverno; `cosign verify-attestation` finds the SBOM and the provenance.

**Depends on**: C2, S7
**Effort**: 0.75 d

### C4 k3d and kind CI, and updates

**Tasks**
- [ ] k3d installed at a fixed version with checksum verification, `rancher/k3s` image pinned by digest, same options as S6 (`--k3s-arg`).
- [ ] **Render the manifests as Argo CD does** (`helm template` and `kustomize build` with the same values), then check the rendered output, not the templates: kubeconform (schemas, CRDs included) and `kyverno apply` of my own policies against my own manifests. kube-score and Checkov on manifests dropped: PSA and Kyverno already enforce what they would report (Checkov stays on Terraform, S7).
- [ ] Deploy `manifests/` and `policies/` on pull requests that touch them, and nightly on `main`.
- [ ] **Portability job on kind** (standard Kubernetes): deploy `manifests/base` and `policies/` and run the same policy tests. It proves the part that carries over to a client's EKS, GKE or AKS, and keeps `base` free of k3s and Traefik resources (standard Ingress).
- [ ] No kube-bench here: k3d nodes are containers, so a score there says little about the host. kube-bench runs on the node (S6) and for the before/after report (P1).
- [ ] No secret in these jobs.
- [ ] k3s upgrades: Renovate bumps the version in the Ansible inventory, the k3d job tests it, `ansible-pull` applies it after merge.

**Done when**
- a pull request that breaks a NetworkPolicy or a Kyverno policy fails in CI before reaching the VPS;
- a chart value that would produce a root container fails on the rendered output;
- a Renovate pull request bumping k3s passes CI, then is applied on the VPS after merge;
- the kind job deploys `base` and passes the policy tests.

**Depends on**: C2
**Effort**: 0.75 d

### C5 Detection, alerts and memory budget: Trivy in CI, Falco, logs, monitoring

**Tasks**
- [ ] **Vulnerability scanning in CI rather than in the cluster** (decided on 2026-12-17, for memory): every image is pinned by digest in Git, so a nightly job scans exactly what is deployed with Trivy, on a GitHub runner instead of the node. It fails and emails on a new critical or high vulnerability. Configuration scanning is already covered by PSA, Kyverno and the checks on the rendered manifests (C4).
  - Fallback if in-cluster scanning is wanted later: Trivy Operator limited to one scan job at a time and to my own namespaces.
- [ ] Falco with `modern_ebpf` for the host and ordinary pods. **Not inside gVisor**: Falco's gVisor engine is deprecated since 0.43 (removable from 0.44, little used, incomplete events). gVisor is the barrier, and Falco watches for escapes from the host side with rules on the `runsc` processes (unexpected children, files or network). The blind spot inside the sandbox is written in the threat model.
- [ ] Free external uptime monitoring of the first app (C3), email alert.
- [ ] Argo CD sync failures and Falco alerts by email, like the `ansible-pull` heartbeat (S4).
- [ ] **Logs shipped off the node**: k3s audit log, Falco events, SSH and system journal, Traefik access logs. Someone who gets in cannot erase them. Shipping token **write-only**. The agent needs `hostPath` to read them, hence its PSA exemption (S6). **Decision**: agent and backend, for example Grafana Alloy to the free Grafana Cloud tier (EU region: 10,000 metric series, 50 GB of logs, retention fixed at 14 days, so retention is not a choice there).
- [ ] **Metrics**: node and pod metrics (kubelet and cAdvisor) scraped by the same agent and sent to the same free backend, within its limit on active series. A Kubernetes reviewer expects them, and they measure the memory budget below.
- [ ] Traefik access logs contain visitors' IP addresses, which are personal data: short retention (the 14 days above), and the backend added to the legal notice as a processor.
- [ ] **Memory budget** (8 GB node). Estimates before measuring: platform 2.5 to 4.5 GB (all three reviews landed in this range), with `attack-my-rag` 3.5 to 5 GB. On top: the kubelet reservations and eviction thresholds take 0.7 to 1.2 GB off what pods can use, `ansible-pull` peaks at 200 to 400 MB for a few minutes each run, and gVisor adds 30 to 100 MB per sandboxed pod. The RAG's database runs in its own namespace, outside gVisor. What is left caps **one agent session at about 2 GB**.
  - Measure each component's peak usage (from the metrics above, plus the host), log agent included, and set memory limits from it.
  - Threshold: if the platform alone goes over **4 GB**, slim it before adding apps.
  - Still too tight: move to the next OVH VPS tier, a one-line change in `vps-order` (a cost to decide then).

**Done when**
- a deliberate Falco alert (a shell in a container) arrives by email, and a test rule on `runsc` fires from the host;
- stopping the app and breaking a sync each trigger an email;
- an SSH login and a Falco event appear in the external backend within minutes, and are still there after the local logs are deleted;
- an image with a known critical vulnerability, deployed on purpose, makes the nightly scan fail;
- the measured memory per component is written in the README, and the platform stays under the 4 GB threshold (or the slimming is done).

**Depends on**: C3
**Effort**: 0.75 d

---

## Stage 3: a public repo with its evidence

### P1 kube-bench report and monthly recovery test

**Tasks**
- [ ] kube-bench "before": k3s with default options on a throwaway instance (one run of the `recovery-test` stack below). "After": the VPS with the S6 options. Not in k3d, whose nodes are containers. Table of remaining gaps, each justified or accepted.
- [ ] `recovery-test` stack: d2-8 instance with cloud-init, token scoped to the Public Cloud project, security group with no inbound rule.
- [ ] **Isolation from production**, or the test damages it or breaks "CI holds no key":
  - the `recovery-test` overlay uses **test-only secrets**, encrypted to the separate recovery-test `age` key (S1): GitHub never holds the production key, and the README says so;
  - not the production tunnel token: Cloudflare would spread real traffic onto the test instance;
  - an environment variable (`recovery-test`) in Ansible and the Argo CD overlay for these differences.
- [ ] **Decision**: how the runner gets the smoke test result without an inbound port. Recommendation: the instance writes the result to R2 (dedicated prefix), the runner reads it.
- [ ] Private phase: run with `task recovery-test` from my machine. From P3: scheduled workflow, triggered only by `schedule` and `workflow_dispatch`, **never** by a pull request, with its secrets (Public Cloud token, recovery-test `age` key) in a `recovery-test` environment limited to `main`, so a branch cannot reach them.
- [ ] Destroy with `if: always()`, plus a cleanup job that deletes any instance older than a few hours.
- [ ] Duration measured and compared with the quarter of an hour estimated in the architecture decisions.
- [ ] Scheduled external port scan (`nmap` from a runner, IP as a secret in the same `main`-only environment and masked in logs) that fails if any port answers, so "no open port" stays true after release day. Run from my machine until P3.

**Done when**
- the kube-bench report is in `docs/` and cited in the README;
- a run rebuilds the cluster with test secrets, passes the smoke test, destroys the instance, and production saw nothing;
- a port opened on purpose makes the scheduled scan fail.

**Depends on**: C3, C4
**Effort**: 1 d

### P2 Documentation

**Tasks**
- [ ] README: architecture, the "who triggers what" table, the line "CI can trigger everything, but it holds no key to the server or the cluster", accepted limits (single node, OVH and Cloudflare tokens without OIDC, gaps in the OVH provider, Hetzner stock shortage), how to reuse the base with another instance.
- [ ] README table linking **each control to the threat it stops** (PSA, Kyverno, gVisor, Falco, signatures, nftables…), **at the top of the README**, so the stack reads as answers to threats rather than a list of tools.
- [ ] **Demo video of about 3 minutes**, linked from the README: an unsigned commit refused by the node, an unsigned image refused by Kyverno, a Falco alert arriving, and the measured recovery time. Reviewers watch that; they rarely read 15 issues.
- [ ] Architecture diagram (the pull model is hard to explain in words alone).
- [ ] `THREAT_MODEL.md`:
  - the **roots of trust**: OVH, Cloudflare, GitHub, the registrar, the log backend, my PC and its password manager (without a hardware key, malware on an unlocked PC could still steal the keys, an accepted risk);
  - **agents on my PC**: they run in a separate WSL user without keys (S1); what one could still do there (push a branch, open a pull request), and why that cannot reach the server;
  - **co-tenancy**: the public challenge shares the node with the cluster's keys; gVisor is the barrier, Falco does not see inside it and only watches `runsc` from the host (C5), and what an escape would still reach;
  - the OVH token CI holds from P3 can change the firewall, not reinstall or read the server (S1);
  - GitHub account takeover is not enough to take over the server (only my signing key is trusted), but is enough to stall updates; a rollback of Argo CD to an older signed commit is blocked by the signature ruleset from P3, and accepted before (C1);
  - **one signing key is the whole chain of trust**: a second maintainer means adding their key to the node's keyring and to Argo CD;
  - what the state CI can read still holds: identifiers, no secret (S2);
  - what is covered and what is not, and what is **deliberately left out** with the reason: service mesh and mTLS (single node, few services), disk encryption (a passphrase at every boot breaks automatic rebuilds), multi-node high availability, Molecule (the monthly recovery test runs the real playbook on a real VM).
- [ ] Runbooks in `docs/runbooks/`: recovery, incident response (Falco fires for real: contain, rotate, rebuild), break-glass through rescue mode (S2), token rotation, **re-anchoring** the ancestry check after a history rewrite (a rebuild with the new `main` commit as starting point, S2 and S4), and **loss of the signing key** (new key on GitHub, in the node's keyring through a rebuild, and in the Argo CD trust anchor).
- [ ] Rotation schedule for the OVH and Cloudflare tokens, which cannot use OIDC.
- [ ] `SECURITY.md`: private reporting through GitHub Security Advisories.
- [ ] `CONTRIBUTING.md` stating the stance: issues welcome, pull requests on a case-by-case basis.
- [ ] MIT or Apache-2.0 license.

**Done when**: someone who does not know the project understands the architecture and its limits from the README, and could follow the recovery runbook alone.

**Depends on**: P1
**Effort**: 1 d

### P3 Go public and switch on the GitHub protections

A separate gate on purpose: none of these checks is skipped to finish the docs faster.

**Tasks**
- [ ] **Outside review first**: run my audit kit against the repo (if it is ready by then; it dogfoods the kit), then a fresh-eyes review by a peer or an independent agent. Each finding fixed, or written up in `THREAT_MODEL.md`.
- [ ] `gitleaks git .` on the whole history: empty. Otherwise revoke, then rewrite, then re-anchor the node (runbook, P2).
- [ ] Search the whole history for: the VPS IP, the OVH service name (`vps-….vps.ovh.net`), OVH and Cloudflare account IDs, my personal email.
- [ ] Reread the latest workflow logs and pull request comments: nothing sensitive (they become public with the repo).
- [ ] Make the repo public, then switch on what the private phase could not have:
  - **two rulesets on `main`**, because a bypass applies to a whole ruleset:
    - one requires a pull request and the checks, with a **bypass for me only**, so the signed local merges of S4 can be pushed;
    - one requires signed commits and blocks force pushes and deletion, with **no bypass at all**, so neither I nor a stolen session of my account can skip it;
  - environments `infra-plan` and `infra-apply`, **both with my approval** (`infra-apply` limited to `main`), and `recovery-test` limited to `main`; the tokens go there, never into repository secrets;
  - `plan`, `apply` and recovery-test workflows enabled;
  - Harden-Runner in blocking mode on jobs that hold secrets (outbound calls limited to the OVH, Cloudflare and R2 APIs);
  - push protection checked, private vulnerability reporting enabled, approval required before workflows run for external contributors.
- [ ] GHCR package made public, pull secret and deploy keys removed (no longer needed).
- [ ] Tag the `v1.0` release.
- [ ] CV and LinkedIn updated (my rule: only once delivered).

**Done when**
- the review findings are closed and the repo is public;
- a pull request's `plan` waits for my approval; a merge triggers the plan, waits for my approval, then applies exactly the reviewed plan;
- a workflow changed on a branch cannot read any token without my approval;
- a commit pushed without signature, and a force push, are refused even from my own account; a commit merged in the web UI is refused by the server;
- a test step calling an unlisted domain from a job with secrets is blocked by Harden-Runner;
- a fresh clone contains nothing from the search list above.

**Depends on**: P2
**Effort**: 0.75 d

---

## Later

Judged not worth it for v1 on 2026-12-17. Each becomes an issue when its trigger arrives.

| Item | Why not now | Trigger |
|---|---|---|
| **RAG egress and Turnstile** | Settled on 2026-12-17: Anthropic publishes the IP ranges of its API (`160.79.104.0/23`, `153.61.224.0/22`, `2607:6bc0::/48`, "won't change without notice"), so a plain `ipBlock` NetworkPolicy is enough, with no proxy and no Cilium. Server-side Turnstile verification would need egress to Cloudflare, which covers most of the web: verify the token **at the edge** instead, with a Worker on the RAG's route that calls Siteverify (free tier). A WAF rule cannot check a Turnstile token (second review, 2026-12-17); the alternative is Turnstile pre-clearance plus a challenge rule on the RAG's path. | `attack-my-rag` |
| **Backups** (formerly C6) | Nothing to back up yet: the cluster is rebuilt from Git, and the RAG's database can be rebuilt from the site. When needed: PostgreSQL operator (for example CloudNativePG with Barman Cloud) to its own R2 bucket, restore tested; protection against deletion from the node through an **R2 bucket lock** (R2 has no "write but not delete" token); client-side encryption if private data ever lands there; restore added to the recovery test. | First data that Git cannot rebuild |
| **OIDC for `kubectl`** | The short-lived non-admin certificate (S6) is enough for one person. Later: kubelogin with Cloudflare Access as OIDC issuer (confirmed as an OIDC provider; the public client and loopback redirect are unverified) or a standalone Dex. | A second person, or a client reuse |
| **Argo CD UI and Dex** | Argo CD Core with the CLI is enough for one person, with less RAM. | A need to show the UI, or a second person |
| **kube-bench as a periodic job on the node** | The node only drifts if someone changes it by hand, which `ansible-pull` reverts; the S6 report and the P1 before/after cover v1. | Signs of drift |
| **OpenSSF Scorecard** | A solo maintainer with bypass rights scores low on branch protection and code review, shown in public. | A second maintainer |
| **Reusable base as a package** | Reuse means forking today. Later: version the Ansible roles as a collection and `manifests/base` as a remote Kustomize base; the recovery-test instance already proves the split. | A client reuse |
| **Kyverno verifies the SBOM and provenance attestations** | Generating them (C3) is cheap; enforcing them is more work for little extra in v1. | After v1 |
| **Argo CD diff preview in pull requests** | Nice to have, moderate effort. | After v1 |
| **Dependency review** | An infra repo has almost no package dependencies to review. | An app with dependencies in this repo |
| **Markdown lint and link check** | Polish. | After v1 |
| **Agent sessions on this node** | A ResourceQuota caps them at **one at a time, about 2 GB** (C5), under gVisor, as that project's design already says. Two constraints from this platform, both already answered in that design: CI holds no cluster key, so sessions need a **pull-based launcher** (an in-cluster controller polling GitHub); and their allow-list is by domain, which `ipBlock` NetworkPolicies cannot express, so the NetworkPolicy only lets the session reach its **egress proxy**, which filters the domains. | The agent sessions project |
| **Embeddings for the RAG** | A small embedding model running on CPU in the cluster would take 0.5 to 1.5 GB. Compute embeddings through an API, or in CI when the site deploys. | `attack-my-rag` |
| **Multiple nodes or environments** | SQLite does not block a second node joining. `cloudflared` on the host and the single Traefik would need rework, and so would the single signing key for more maintainers; environments beyond the recovery-test overlay would follow the base/instance split. | A real need |
