# ADR 0001: how the server is installed, and how its secrets get there

- **Status**: accepted on 2026-12-30
- **Decides**: #2
- **Changed by**: [ADR 0002](0002-order-by-hand.md): there is no `vps-order` stack
- **Tested**: what Terraform 1.17.3 writes to its state, plan and logs. Nothing on a server yet: [To check on the first rebuild](#to-check-on-the-first-rebuild)

## Context

The server has no open inbound port, so nobody can log in to install it. OVH's API can reinstall it with an SSH key and a script that runs once, on the first boot (`POST /vps/{serviceName}/rebuild`, in beta). Two secrets have to reach it, and neither may land in a Terraform state that CI can read:

| Secret | What it opens |
|---|---|
| The tunnel's token | Connects a machine as the server's end of the tunnel, next to the real one. It is replaced in minutes, and the old connections are cut apart |
| The cluster's `age` key | Every secret of this repository, those of its public history included. A new key does not protect what is already in the history: each secret has to be changed |

## Decision

1. **`task rebuild` is a script, not a Terraform stack.** It runs from the maintainer's machine only, and calls the API itself. The `vps-rebuild` stack is dropped.
2. **The script sent to OVH holds one secret, a token of the tunnel made for this installation, and replaced as soon as the server is identified.** The `age` key follows over SSH, through Cloudflare Access, once the server is identified.
3. **The tunnel and its routes stay in the `tunnel` stack**, applied from the maintainer's machine. CI gets no right on the tunnel.
4. **A failed installation is started again.** Rescue mode is for finding out why.

### What `task rebuild` does

1. Stops unless `main` is clean, equal to `origin/main`, and its last commit is signed by the maintainer's key (#4).
2. Shows the server's name and image, and asks to type the name: everything on its disk is erased.
3. Reads the OVH and Cloudflare credentials from the password manager. No secret goes into an argument or a file of the maintainer's machine: only the environment and standard input.
4. **Replaces the tunnel's token, and cuts every connection of the tunnel.** The old server, or a copy of an old token, can no longer answer in place of the new one.
5. Sends OVH the image, the SSH public key, `doNotSendPassword` and the script, which holds the new token, the maintainer's GPG public key, the commit of `main` to install and a random number for this run. It never prints what it sends or the body of an answer, on a failure either.
6. Follows OVH's task, and stops on any end but `done`. That says nothing about the script.
7. **Identifies the server before it trusts it.** It waits, with a time limit, for a machine to connect to the tunnel. There must be only one, and its public address, as Cloudflare sees it, must be the server's. It stops at once on a second machine or another address.
8. **Replaces the tunnel's token again.** By Cloudflare's documentation, the server stays connected, and what the script held lets nobody else in. It then checks that the same machine is still the only one, and that the SSH name leads to this tunnel. Only then does it record the SSH host key, new at each rebuild, and require it from there on.
9. Sends the new token over SSH, on standard input, to the file that `cloudflared` reads. Until it is written, a restart of `cloudflared` would shut the server out: the first run of Ansible does not restart it. Then it waits for the script's result, with a time limit. It goes on only if the result carries this run's number and is a success. Otherwise, it fetches the log over SSH, and stops.
10. Sends the `age` key the same way, to a file that only root reads. It restarts `cloudflared`, and checks that the same host key answers.
11. Searches the disk for the `age` key and the new token, given to the search on standard input, and reports each file that should not hold them. It deletes nothing by itself. A compressed or encoded copy is not found.

**When it stops between steps 4 and 8, it replaces the token and cuts every connection**, so that what the script held is worth nothing. After step 8, that is already so: the server stays connected, and the maintainer can look at it over SSH. If the replacement itself fails, or if the run is killed (a closed terminal, a power cut), the token of the script stays valid: the maintainer runs `task rebuild` again, or replaces the token in Cloudflare's dashboard.

### What the first-boot script does

It is versioned here, without its secret, and kept under 10 KB: a user reports that OVH's API fails on one of 18 KB.

1. Closes the inbound ports with nftables, before anything else, in the table that #4 describes: the loopback, the replies to the server's own connections and the ICMP that IPv4 and IPv6 need stay open. The rules survive a restart.
2. Turns SSH passwords off, and locks the default account's password. That account keeps `sudo` without a password: it is how `task rebuild` writes root's files, since root does not log in over SSH.
3. Installs `cloudflared`, which reads its token from a file (`--token-file`), not from the list of processes, and uses `http2` (#4).
4. Clones this repository over HTTPS, and checks that the commit chosen by `task rebuild` is signed by the maintainer's key: the one that came with the script, never one from the clone. It records that commit as the starting point of the ancestry check (#4).
5. Runs Ansible once. This first run uses no encrypted value, since the `age` key is not there yet.
6. Writes its result with the run's number. When all went well, it deletes itself and its log. Otherwise the log stays, for the break-glass. The token is never written to it.

### Rights

| Identity | Rights | Where |
|---|---|---|
| OVH, for the rebuild | A service account whose policy covers this VPS only: `rebuild`, and reading its state, its tasks and its images | Password manager |
| OVH, for the break-glass | The firewall's write token (#1) opens port 22. Rescue mode is started in OVH's console, by the maintainer | Password manager |
| Cloudflare, for the tunnel | `Cloudflare Tunnel Write`: the tunnel, its routes, its token, its connections. `DNS Read` on the zone, for step 8 | Password manager |
| Cloudflare, for CI (#7) | What its stack needs, never a right on the tunnel | `infra-plan` and `infra-apply` environments |

The service account's credentials do not expire. Its policy can, but an expired one would also block an urgent rebuild.

The tunnel is created without `tunnel_secret`, and the data source that reads its token is never used: by the provider's documentation, neither then reaches the state, the local one included.

### Break-glass

When a rebuild fails and the server still answers over SSH, its log says why. When it does not answer:

1. **Rebuild again.** Nothing on the disk is worth keeping: it comes from Git.
2. If it fails twice, **rescue mode**, to read the script's result and log:
   1. `task break-glass` opens port 22 in OVH's firewall for the maintainer's IP only (#5);
   2. the maintainer restarts the server in rescue mode, from OVH's console. OVH emails a temporary root password;
   3. the maintainer signs in over SSH, changes that password first, then mounts the server's disk read-only (`lsblk`, `mount -o ro`);
   4. `task break-glass` closes port 22, then the server is restarted on its own disk, and a scan from outside confirms it.
3. The fix goes into the script, through a pull request, and the server is rebuilt. It is never repaired by hand.

In rescue mode, nftables does not run, and OVH's firewall leaves two ways in: it only filters IPv4, and only what comes from outside OVH's network. So keep it short, and never write a secret there. Before #5, that firewall is not set up at all: until then, only rebuild.

### `task check-state`

It downloads each state that CI can read, runs gitleaks on it (`--redact`), and searches it for `AGE-SECRET-KEY` and private key headers. It prints a file name and a count, never a match, since CI's logs are public. It runs after each `apply`, and in the `plan` workflow (#7). It covers mistakes: by this decision, no secret should ever be there.

What stays in those states is the server's address, OVH's service name and the Access email. They are not secrets, but they never go public. `THREAT_MODEL.md` has to say that this is accepted.

## Why

### A script rather than Terraform

`terraform_data` with `ephemeral` variables was the plan. It was tried on 2026-12-30 with an invented secret, given to a `local-exec` command through its environment:

```hcl
variable "secret" {
  type      = string
  ephemeral = true
  sensitive = true
}
resource "terraform_data" "rebuild" {
  triggers_replace = filesha256("script.sh")
  provisioner "local-exec" {
    command     = "./call.sh" # prints $SECRET, then succeeds or fails
    environment = { SECRET = var.secret }
  }
}
```

| Where the secret was searched | Found |
|---|---|
| State, its backup, a saved plan | no |
| Normal output, and a full debug log (`TF_LOG=TRACE`) | no |
| **The error message, when the command fails after printing it** | **yes** |
| Control: the same value in an ordinary argument, in the state | yes |

So Terraform keeps its promise on the state. But:

- a failed call marks the resource as tainted, and the next `apply` erases the server again, without being asked to;
- Terraform hides the command's output, so nothing shows how a rebuild of several minutes is going;
- a rebuild is an action. Its state would hold nothing that is useful later.

The OVH provider does not fit either. Version 2.27.0 has no script. Version 3.0.0-rc.1 has one, but keeps it in the state, and destroying its resource cancels the server.

### The `age` key apart

OVH can read the server's disk, so this does not protect from OVH. It protects from what is not documented: whether its API keeps the script, in which logs, for how long, and where the server keeps its own copy. Once the server is identified, a copy of the script holds a token that no longer works. A copy of the `age` key would open the whole public history, for good. The server can wait for that key: nothing encrypted is needed on the first boot.

### The server identified first

The host key is new at each rebuild, and Access checks who the maintainer is, not which machine answers. Any machine with the tunnel's token can answer, and Cloudflare may pick it. Step 4 shuts out the copies of an old script, and step 8 those of this one: a token that was replaced opens no new connection, and the only one left comes from the server's address. What remains is someone who reads this run's script and uses the server's address, which takes OVH itself, and a change of the SSH name's DNS during the run.

### The routes with the tunnel

Reading the tunnel's token takes `Cloudflare Tunnel Write`, and so does managing its routes, as far as Cloudflare's documentation tells. Routes applied by CI (#3, #7) would have let CI connect a machine in the server's place. They change rarely, when an application is added.

CI still manages the DNS and the Access rules, after the maintainer's approval. A harmful change there could open the SSH page to anyone. What holds then is SSH itself: a key only, no password, and a host key that the maintainer's machine knows.

## Consequences

- `vps-rebuild` and its state go. `state-local` keeps `vps-order` and `tunnel`.
- These follow: #1 (the rights), #3 (the routes, a tunnel without its secret, and `task check-state`, with the first state that CI can read), #4 (the first rebuild), #5 (the rebuild and the break-glass), #7 (the routes, and CI's Cloudflare right), and #8 (no encrypted value in Ansible's first run). Until #3 updates them, the README's layout, the Taskfile's pointer to #2 and `THREAT_MODEL.md` (the rights, the `age` key, and what CI's states hold) still describe the frozen plan.
- `task rebuild` needs the maintainer, for the password manager and the Access login. The server itself needs no step by hand.
- `task rebuild` and the script need tests of their own: no secret printed, on each failure too, a stop when another machine answers, and a replaced token after each stop before the end of step 8.
- The recovery test (#13) keeps its own way in, cloud-init on another machine, with a key that opens nothing of production.

## To check on the first rebuild

Not documented, or only reported by users. #4 or #5 tries each one, and the result goes to `docs/evidence/`:

- the account that runs the script, where its copies and logs stay, and whether the server can read it again from OVH;
- the size limit of the script;
- whether a password is set or emailed in spite of `doNotSendPassword`, which OVH ties to `sshKey`, the name of a key saved in its console, and not to `publicSshKey`;
- whether the default account can log in with its key and use `sudo`, without having to choose a password first;
- that no port answers from the first boot on, over IPv4 and IPv6: SSH runs before the script closes it;
- that Cloudflare shows the server's own address, that a replaced token no longer connects, and that the server stays connected meanwhile;
- that rescue mode works with OVH's firewall on, and who can reach it, over IPv6 too.

## Sources

Read on 2026-12-30:

- OVH: the [VPS API](https://eu.api.ovh.com/1.0/vps.json), [rescue mode](https://docs.ovhcloud.com/en/guides/bare-metal-cloud/virtual-private-servers/rescue), the [network firewall](https://docs.ovhcloud.com/en/guides/bare-metal-cloud/dedicated-servers/firewall-network), [service accounts](https://docs.ovhcloud.com/en/guides/manage-and-operate/api/manage-service-account)
- Reported by users: [a password email in spite of `doNotSendPassword`](https://github.com/ovh/infrastructure-roadmap/issues/297), [the size of the script](https://github.com/qrafttech/orca-host/pull/69)
- The [OVH provider](https://github.com/ovh/terraform-provider-ovh/releases) and [its missing script](https://github.com/ovh/terraform-provider-ovh/issues/1559)
- Terraform: [ephemeral values in provisioners](https://developer.hashicorp.com/terraform/language/provisioners)
- Cloudflare: [replacing a token](https://developers.cloudflare.com/cloudflare-one/networks/connectors/cloudflare-tunnel/configure-tunnels/remote-tunnel-permissions/), [a tunnel's connections and their address](https://developers.cloudflare.com/api/tunnels/connections/methods/list/), [the provider's tunnel](https://github.com/cloudflare/terraform-provider-cloudflare/blob/v5.30.0/docs/resources/zero_trust_tunnel_cloudflared.md), [who can read a tunnel's token](https://developers.cloudflare.com/api/resources/zero_trust/subresources/tunnels/subresources/cloudflared/subresources/token/methods/get/), [who can change its routes](https://developers.cloudflare.com/api/resources/zero_trust/subresources/tunnels/subresources/cloudflared/subresources/configurations/methods/update/)
