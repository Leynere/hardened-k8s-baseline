# ADR 0003: Debian 13, and Ansible collections pinned by their hash

- **Status**: accepted on 2026-12-31
- **Decides**: a part of #4
- **Changes**: the frozen plan, where the collections are copied into `ansible/collections/`
- **Tested**: the playbook in a Debian 13 container, with Debian's `ansible-core` 2.19.11. Nothing on a server yet

## Context

What runs on the server has to come from a signed commit. The plan copied the collections into the repository for that. It is 4,352 files: gitleaks reports 121 findings on them, and `.gitignore` drops 35.

## Decision

1. **The server runs Debian 13, with its own `ansible-core` package (2.19).** Nothing is installed from PyPI on the server.
2. **The hashes are committed, not the collections.** `ansible/requirements.yml` pins the versions, and `ansible/requirements.sha256` the SHA-256 of each archive. `task collections` downloads the archives, compares the two lists, then installs offline with `--no-deps`. When one hash is wrong, missing or left over, it installs nothing.

## Why

- A signed commit still decides what runs: an archive that changed on Galaxy no longer has the hash of the commit.
- Debian updates its own Ansible with the rest of the system. `devsec.hardening` 11.0.0 names Debian 13 among the systems of its `os_hardening` role.
- With `--no-deps`, a collection that nobody pinned is never installed. `devsec.hardening` also asks for `community.mysql`, for its `mysql_hardening` role, and `community.general` for `community.library_inventory_filtering_v1`, for its `opennebula` inventory plugin. Neither is used here.

## Consequences

- Galaxy has to answer when the collections are installed. When it does not, the ones already there stay.
- After a version bump by Renovate, `task update-collections` writes the new hashes in the same pull request. Until then, the install is refused.
- A hash says that an archive is the one that was downloaded that day, not that it is harmless. The 7 days that Renovate waits, and the review, are for that.
- The maintainer's tools have a newer Ansible than the server. `task test-ansible` runs the playbook with Debian's, and fails when a collection needs a newer one: that collection then stays on its older version. `community.general` 14 already needs 2.19.
