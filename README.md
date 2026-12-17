# hardened-k8s-baseline

A hardened Kubernetes baseline on a single-node k3s cluster, managed end to end from Git: no open inbound port, OS and cluster pulled from signed commits, and CI that can trigger everything but holds no key to the server or the cluster.

**Work in progress.** The work is tracked in the issues and milestones; [`docs/plan.md`](docs/plan.md) is the frozen plan they were created from.

## Rules

1. **Personal values only in instance files.** The domain, account IDs, emails, IPs and sizes live only in `terraform/`, `ansible/inventory/` and `manifests/overlays/`. They never appear in `ansible/roles/`, `manifests/base/` or `policies/`, so the reusable base can serve another deployment. The Access email comes from a variable, never in clear in the repository.
2. **No secret, key, state, plan or kubeconfig in Git.** [`.gitignore`](.gitignore) keeps them out of the working tree, and gitleaks checks every commit locally (pre-commit hook) and the whole history in CI.
3. **No secret in GitHub before P3 (#15).** Any branch can rewrite a workflow file, so a repository secret is readable by anything that can push a branch. `plan` and `apply` run from the maintainer's machine until then.
4. **Only `task merge` (#4) signs and writes `main`.** Agents commit unsigned on their branches.

See [`THREAT_MODEL.md`](THREAT_MODEL.md) for the tokens and keys behind these rules.

## Layout

The target layout, from [`docs/plan.md`](docs/plan.md#target-layout). Each directory arrives with the issue that implements it.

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

## Getting started

1. Install [mise](https://mise.jdx.dev/).
2. Activate mise in your shell, so that `task` and the tools the git hooks call are on your `PATH`: add `eval "$(mise activate bash)"` (or `zsh`, `fish`) to your shell's rc file, or put mise's shims directory on your `PATH` for non-interactive shells and git clients. Without it, prefix the commands below with `mise exec --`, for example `mise exec -- task setup`, and the git hooks fail with `command not found`.
3. Run `mise install` to install the tool versions pinned in [`.mise.toml`](.mise.toml).
4. Run `task setup` to install the tools and the git hooks.
5. Run `task ci` to run every pull request check locally.
6. Run `task --list` to see the other tasks. `test`, `plan`, `apply`, `merge` and `check-state` fail until the issue named in their description implements them.

## Updates

Renovate opens grouped pull requests once a week (GitHub Actions, container images, Terraform providers, Ansible collections, tools), only for releases at least 7 days old, and never automerges them. The k3s version gets its own pull request, since a bump is a cluster upgrade. The configuration is in [`renovate.json5`](renovate.json5).

After merging a tools pull request, run `task setup` again. When the ansible-core pin in `.mise.toml` changed, it also reinstalls ansible-lint, because mise does not reinstall a tool when only its options change.
