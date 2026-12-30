# ADR 0002: the server is ordered by hand

- **Status**: accepted on 2026-12-30
- **Decides**: a part of #3
- **Changes**: [ADR 0001](0001-bootstrap.md), where `state-local` keeps a `vps-order` stack
- **Tested**: the OVH provider 2.27.0, against a stand-in for OVH's API. No order was placed

## Context

The plan had a Terraform stack, `vps-order`, to order the server. It would run once. It needs a token with broad rights: it can order, pay and cancel.

## Decision

The maintainer orders the server once, on OVH's website: a VPS-2, paid by the month, with no commitment. No Terraform stack orders it, and `vps-order` is dropped, with its token.

It is ordered when the first rebuild is ready to run (#4). Until that rebuild, the server runs OVH's image, which answers SSH on its public address. Nothing of this repository is on it.

The service name and the address go to the password manager. The stacks that need them get them as inputs.

## Why

**A failed order can be placed twice.** The provider saves the server in the state only after OVH has delivered it. When something fails once the order is placed and before the server is delivered, the state stays empty, and the next `apply` orders another server:

| What the stand-in answered | State | Next `apply` |
|---|---|---|
| The payment call fails (504) | empty | a second order |
| The order stays `notPaid` | empty | a second order |

`prevent_destroy` does not help: nothing is destroyed. One Ctrl+C can lead to the same place: Terragrunt passes it on a second time after 15 seconds, and Terraform then stops at once.

**A placed order can be cancelled.** When the provider's reinstallation fails during the delivery ([issue 1651](https://github.com/ovh/terraform-provider-ovh/issues/1651)), the next plan replaces the server: it cancels the one just paid for, and orders another. `prevent_destroy` stops that one.

Safeguards could cover each case. But they would protect a step that runs once, and the token that can order, pay and cancel would still exist.

## Consequences

- The order is not in Git. What runs on the server still is: `task rebuild` installs it from a signed commit.
- No API token can order or cancel the VPS.
- `state-local` holds the `tunnel` stack only.
- Another VPS size is ordered by hand too (#12).
- The recovery test's machine is another product, with a token of its own that can create one. #13 decides it.
