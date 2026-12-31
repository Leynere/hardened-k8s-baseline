# Evidence

What was tried for real, and what was seen, so that someone else can check a claim of this project or try it again.

| Claim | Its evidence | Where |
|---|---|---|
| A change passes the checks | `task ci` and CI, on the exact commit | The pull request, under "Checks" |
| A bug is fixed | A check that failed before the fix, and passes after | The pull request, under "Checks" |
| The server or the cluster does what an issue asks | The issue's "Done when", run step by step | A page here, linked from the issue |
| A control stops its threat | The attack, tried, and its refusal | A page here, linked from the threat-to-control table (#14) |
| The cluster can be rebuilt | A recovery test, with its duration (#13) | A page here |

The pages:

- [2026-12-30: the agent sandbox's proxy refuses a push, a tag, a workflow re-run and a merge on this repository](2026-12-30-bot-refusals.md)
- [2026-12-31: the tunnel and Access are applied for real, both names ask for a login, and the state is locked](2026-12-31-tunnel-and-access.md)

## Rules

1. **One page for each run**, named `<yyyy-mm-dd>-<subject>.md`. It is not rewritten later: a new run gets a new page, and the old one a line that links to it.
2. **Failures stay**, once rule 6 lets them be published, and so does what was not checked.
3. **A refusal needs its control**: a signed image is admitted where the unsigned one is refused, and a port opened on purpose makes the scan fail. Otherwise a broken check looks like a protection.
4. **Say where it was seen from**: outside, the server, the cluster or CI. A closed port is shown by a scan from outside, not by the server's own rules.
5. **Never attack production to get evidence** when the recovery-test instance or k3d can show the same thing. Say which one it was.
6. **Short extracts, never a whole log.** A control that failed is published only once it is fixed, with both runs, or once the gap is accepted and written down, as in the kube-bench report (#13). Until then, only the maintainer is told.

## What stays out

This repository is public, and these pages come from a real server. On top of the [README's rules](../../README.md#rules):

- no IP address, private ones included, no host name, domain, OVH service name or account ID: use `203.0.113.10`, `example.com` or `<node>`;
- no token, key, kubeconfig, Terraform state or plan, and no email address;
- in the output of `kubectl`, `nmap`, Terraform or Falco, only the lines that prove a row, since these print addresses and names on almost every line.

The `forbidden-values` hook and gitleaks do not know every one of them, and neither reads an image: read the page before you commit it.

## Images

Text first. A screenshot is for what text cannot show, such as a dashboard. An alert that arrives by email (#12) is quoted as text, without its sender, its recipient and its host.

- Three for a page at most, in `docs/evidence/images/`, each named after its page.
- Cropped to the part that counts. What must stay private is cut out or covered with a solid block, never blurred, and the file's metadata is removed.
- A sentence under each one says what it shows, and the page still makes sense without it.
- The maintainer looks at each one before it is pushed, since it stays in the history. An agent adds none: it says which one is missing.

No video here: the demo video of #14 presents the project, these pages prove it.

## Template

```markdown
# <What the run shows, in one sentence>

- **Claim**: <the issue, or the line of the threat model>
- **Date**: <yyyy-mm-dd>
- **Commit**: <hash on main, or the pull request and its head commit>
- **Versions**: <OS, k3s, and what else matters>
- **Run on**: <production, recovery-test or k3d>

## How to do it again

<The commands, with placeholders, or the task and its options>

## Results

| # | Check | Expected | Seen | Seen from | Result |
|---|---|---|---|---|---|
| 1 | <what was tried> | <what must happen> | <what happened> | <outside, server, cluster, CI> | pass, fail or not run |
| 1c | <control of 1> | | | | |

## Extracts

<The few lines that prove a row, with its number>

## Not checked

<What this run does not show, and why>
```
