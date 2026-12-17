## Summary

<!-- What changes and why, in a few lines. -->

## Issue

<!-- `Closes #<n>` when this pull request finishes the issue, `Part of #<n>` otherwise. -->

## Checks

<!-- Paste the end of the `task ci` output, or say which check was skipped and why. -->

## Checklist

- [ ] Personal values (domain, emails, sizes) live only in instance files: `terraform/`, `ansible/inventory/`, `manifests/overlays/`; the VPS IP, the OVH service name and account IDs appear nowhere, not even there.
- [ ] No secret, key, state, plan or kubeconfig is committed.
- [ ] Every action in `.github/workflows/` is pinned by a full commit SHA.
- [ ] For an infrastructure change: the `task plan` summary is pasted under Checks (from #7).
- [ ] Merged only through `task merge` (from #4), never from the GitHub interface.
