# The tunnel and Access are applied for real, both names ask for a login, and the state is locked

- **Claim**: #3, "`tunnel` and `cloudflare` applied from my machine after reading the plan", "the SSH and API hostnames answer with the Access page", "the tunnel's token is in no state" (for the state of `tunnel` only), and "the lock is tried once on R2"
- **Date**: 2026-12-31
- **Commit**: 7b27d21ec94dd4fce3e867cc548660aa12fff532 on `main`
- **Versions**: Ubuntu 26.04 in WSL, Terraform 1.17.3, Terragrunt 1.2.4, Cloudflare provider 5.30.0
- **Run on**: none of the three: the project's real Cloudflare account, before any server exists

## How to do it again

From the maintainer's machine, with the values that the [README](../../README.md#plan-and-apply) lists. The maintainer ran each command and reported the lines below.

```bash
task plan STACK=tunnel         # 1
task apply STACK=tunnel        # 2
task plan STACK=cloudflare     # 3, with the read-only tokens
task apply STACK=cloudflare    # 4
```

5: open `https://<SSH name>` and `https://<API name>` in a browser, and log in with the address that Access lets in.

6: both `plan` commands again.

7: counts, in the state, what looks like a token or a tunnel secret, and prints no value. `private` is left out because providers may keep encoded data there.

```bash
task tf STACK=tunnel -- state pull | awk '/"cloudflare_zero_trust_tunnel_cloudflared"/{a++} /eyJ/&&!/"private"/{b++} /"tunnel_secret": *"/{c++} END{print "tunnel read:",a+0,"/ token:",b+0,"/ secret:",c+0}'
```

8: in the bucket `state-local`, add a file `tunnel/terraform.tfstate.tflock` that holds `test`, then run `task apply STACK=tunnel`. For 8c, delete that file, and only that one, then run the same command.

## Results

| # | Check | Expected | Seen | Seen from | Result |
|---|---|---|---|---|---|
| 1 | Plan of `tunnel` | the tunnel and its routes | 2 to add | maintainer's machine | pass |
| 2 | Apply of `tunnel` | the same | 2 added | maintainer's machine | pass |
| 3 | Plan of `cloudflare` | an Access application and a DNS record for each name, and one email let in | 4 to add; the names and the only email are the right ones | maintainer's machine | pass |
| 4 | Apply of `cloudflare` | the same | 4 added | maintainer's machine | pass |
| 5 | Open each name and log in | the Access login, then an error, since no server is connected | the login, then Cloudflare's error 1033, for both | outside, a browser | pass |
| 5c | Log in with an address that Access does not let in | no code arrives | | | not run |
| 6 | Plan of each stack again | no change | no change, for both | maintainer's machine | pass |
| 7 | Look for the tunnel's token and secret in the state of `tunnel` | the state is read, and holds neither | tunnel read: 1, token: 0, secret: 0 | maintainer's machine | pass |
| 7c | The same filter on an invented state that holds both | both are found | token: 1, secret: 1 | maintainer's machine | pass |
| 8 | Apply `tunnel` while a lock file is in the bucket | refused | refused by R2, 412 | maintainer's machine | pass |
| 8c | Apply again without that file | accepted | accepted, nothing to change | maintainer's machine | pass |

## Extracts

2 and 4:

```
Apply complete! Resources: 2 added, 0 changed, 0 destroyed.
Apply complete! Resources: 4 added, 0 changed, 0 destroyed.
```

6, the same line for both:

```
No changes. Your infrastructure matches the configuration.
```

8:

```
Error: Error acquiring the state lock
Error message: operation error S3: PutObject, https response error
StatusCode: 412, RequestID: , HostID: , api error PreconditionFailed: At
least one of the pre-conditions you specified did not hold.
```

## Not checked

- **Someone else at the login** (5c). The plan shows a single email in the rule of each application, which is a setting read, not a refusal seen.
- **The state of `cloudflare`.** Only the state of `tunnel` was searched. `task check-state` (#41) will search the ones that CI can read.
- **Two applies at the same moment.** The lock file was put there by hand. It shows that R2 refuses a second lock, not a race between two machines.
- **SSH and the Kubernetes API through the tunnel.** There is no server yet: #4 and #6.
- **What each token is refused.** The read-only tokens were enough for a plan. That they cannot write was not tried.
