# hardened-k8s-baseline

A hardened Kubernetes baseline on a single-node k3s cluster, managed end to end from Git: no open inbound port, OS and cluster pulled from signed commits, and CI that can trigger everything but holds no key to the server or the cluster.

**Work in progress.** The work is tracked in the issues and milestones; [`docs/plan.md`](docs/plan.md) is the frozen plan they were created from. Where an issue changed after the plan was frozen, such as #1 making the repository public early, the issue wins.

## Rules

1. **Personal values only in instance files, and some never at all.** The domain, emails and sizes live only in `terraform/`, `ansible/inventory/` and `manifests/overlays/`. They never appear in `ansible/roles/`, `manifests/base/` or `policies/`, so the reusable base can serve another deployment. The Access email comes from a variable, never in clear in the repository. The VPS IP, the OVH service name (`vps-….vps.ovh.net`) and the OVH and Cloudflare account IDs are never committed, not even in instance files: they come from the Terraform state or the password manager.
2. **No secret, key, state, plan or kubeconfig in Git.** [`.gitignore`](.gitignore) keeps them out of the working tree, and gitleaks checks every commit locally (pre-commit hook) and the whole history in CI. It runs with [`.gitleaks.toml`](.gitleaks.toml), which keeps gitleaks' default rules and adds one for OVH service names.
3. **No repository secret, ever.** Any branch can rewrite a workflow file, and Renovate can edit workflows, so a repository secret is readable by anything that can push a branch. Tokens go only into environments that need the maintainer's approval, created with the workflows that use them (S7, #7; P1, #13). Until those workflows exist, `plan` and `apply` run from the maintainer's machine.
4. **Only `task merge` (#4) signs and writes `main`.** Agents commit unsigned on their branches.
5. **Public from the start.** Everything is public as soon as it is pushed: commits, workflow logs, pull request comments and issues. The `forbidden-values` pre-commit hook and the gitleaks rule guard rule 1; see [`THREAT_MODEL.md`](THREAT_MODEL.md#consequences) for their limits.

See [`THREAT_MODEL.md`](THREAT_MODEL.md) for the tokens and keys behind these rules.

## Layout

The target layout, from [`docs/plan.md`](docs/plan.md#target-layout), changed by [ADR 0001](docs/adr/0001-bootstrap.md): the server is rebuilt by a script (`task rebuild`, #4), not by a Terraform stack. Each directory arrives with the issue that implements it.

```
hardened-k8s-baseline/
├── terraform/                # instance: my OVH and Cloudflare deployment
│   ├── root.hcl              # Terragrunt: R2 backend, provider versions
│   ├── vps-order/            # orders the VPS (from my machine only, state in the local-only bucket)
│   ├── tunnel/               # named tunnel and its routes (from my machine only, state in the local-only bucket)
│   ├── vps-config/           # OVH network firewall (CI from S7, #7)
│   ├── cloudflare/           # DNS, WAF, Access (CI from S7, #7)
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
│   ├── evidence/             # what was tried for real, one page for each run
│   └── runbooks/             # recovery, incident, break-glass, token rotation, re-anchor, signing key loss
├── .mise.toml                # pinned tool versions
├── Taskfile.yml              # the same commands locally and in CI
├── README.md
├── THREAT_MODEL.md
├── SECURITY.md
└── CONTRIBUTING.md
```

Also at the root: `AGENTS.md` (instructions for coding agents; `CLAUDE.md` points to it), `.gitleaks.toml`, `.pre-commit-config.yaml`, `renovate.json5`, and `scripts/` for the hook scripts and their tests.

## Getting started

1. Install [mise](https://mise.jdx.dev/).
2. Activate mise in your shell, so that `task` and the tools the git hooks call are on your `PATH`: add `eval "$(mise activate bash)"` (or `zsh`, `fish`) to your shell's rc file, or put mise's shims directory on your `PATH` for non-interactive shells and git clients. Without it, prefix the commands below with `mise exec --`, for example `mise exec -- task setup`, and the git hooks fail with `command not found`.
3. In the clone, run `mise trust`, since an activated mise refuses a `.mise.toml` that is not trusted, then `mise install` to install the tool versions pinned in [`.mise.toml`](.mise.toml).
4. Run `task setup` to install the tools and the git hooks.
5. Maintainer only: create `.forbidden-values` at the repository root, one value per line (a line starting with `#` is a comment; nothing may follow a value, and the hook refuses every commit while a line holds a `#` or whitespace after a value): the VPS IP, the OVH service name, the account IDs and the personal email. Save it as plain UTF-8 text (a BOM and CRLF endings are fine): in Windows PowerShell 5.1, `>` and `Out-File` write UTF-16, which the hook refuses, so use `Set-Content -Encoding UTF8`. Git ignores it, and the `forbidden-values` hook refuses a commit whose file names or contents hold one of them, without printing the value. Create it in the main checkout only: in a linked worktree (`git worktree add`), the hook reads the main checkout's list.
6. Run `task ci` to run every pull request check locally. The Renovate check may print `WARN: RE2 not usable` and a stack trace: it has still passed if it ends with `Config validated successfully`.
7. Run `task --list` to see the other tasks. `test`, `plan`, `apply`, `merge` and `check-state` fail until the issue named in their description implements them.

## Updates

Renovate opens grouped pull requests once a week (GitHub Actions, container images, Terraform providers, Ansible collections, tools), only for releases at least 7 days old, and never automerges them. Security fixes are the exception: when GitHub vulnerability alerts report an advisory for a pinned dependency, Renovate's `vulnerabilityAlerts` defaults open its pull request at once, on its own, whatever the release's age, so the 7-day delay does not guard it: check that release by hand before merging. The k3s version gets its own pull request, since a bump is a cluster upgrade. The configuration is in [`renovate.json5`](renovate.json5).

After merging a tools pull request, run `task setup` again. When the ansible-core pin in `.mise.toml` changed, it also reinstalls ansible-lint, because mise does not reinstall a tool when only its options change.
