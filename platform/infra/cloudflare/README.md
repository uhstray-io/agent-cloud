# Cloudflare — OpenTofu (platform IaC)

OpenTofu manages the platform WAF ruleset and Caddy-facing service DNS records as
code. Run changes through Semaphore **Apply Cloudflare Tofu**, which invokes
[`apply-cloudflare-tofu.yml`](../../playbooks/apply-cloudflare-tofu.yml).

## Ownership

`waf.tf`, `ratelimit.tf` (the `http_ratelimit` entrypoint — per-source ceilings for
machine APIs) and `dns.tf` declare managed resources. `imports.tf` records completed
WAF/DNS adoption; it is not a pending DNS phase. Unmanaged resources remain outside
this root. Removing a resource already owned in state from configuration can plan
its deletion, so review the complete plan before applying.

Keep vendor verification, external-host records, and Caddy's dynamic
`_acme-challenge` TXT records outside this root. The zone's mail records are the one
exception: `mail.tf` declares them from inventory (see [Mail records](#mail-records)). The legacy
`manage-cloudflare-records.yml` remains in the repository; do not let it manage
records already owned by OpenTofu.

## Credentials and state

The Ansible wrapper reads `secret/services/cloudflare` from OpenBao, supplies the
Cloudflare token and R2 access keys through environment variables, and renders the
R2 backend configuration. The same secret record supplies zone and origin values.
Do not put credentials in this directory or pass them on a command line.

## Operation

1. Change the declared HCL through the repository branch workflow.
2. Run **Apply Cloudflare Tofu** for generic DNS/WAF changes. Every apply uses the run's saved plan; the playbook inspects its private JSON before applying.
3. For the Grafana API challenge bypass, run **Apply Grafana API Cloudflare Tofu (Dev)** with `tofu_action=plan`, review its safe rule receipt, then apply with that `reviewed_plan_digest`.
   The dedicated operation accepts only the exact in-place rule insertion or a
   matching zero-diff rerun, applies the saved plan file, and proves zero diff after apply.

The Grafana guard is isolated to that Dev-bound operation. Generic Cloudflare
DNS/WAF plan and apply behavior remains available through **Apply Cloudflare Tofu**.
This is not an automatic PR-plan/merge-apply pipeline.
For any future adoption, declare imports and verify the plan preserves existing
objects before applying; do not recreate live DNS or WAF objects to gain ownership.

### Managed firewall adoption and Freehand exception

`managed-waf.tf` adopts the existing zone entrypoint for
`http_request_firewall_managed`. Its data-source preconditions fail closed unless
the entrypoint still contains the two active execute rules in Cloudflare-then-OWASP
order. The resource projects those existing rule fields, including action
parameters and logging, and has `prevent_destroy = true`.

The first reviewed plan imports the entrypoint and must return exit code 2 with
only `<address>: import` in the sanitized action summary; it must not show any
other action. The import count is not parsed as `plan_changes`, so that evidence
remains `null` until the resource is adopted. During adoption,
`inference_chat_exception_enabled` stays `false`, and an adoption-only
precondition refuses any leading skip, including this configuration's future
exception. After the import is applied, its post-apply verify plan must return
exit code 0 with zero changes. The reviewed activation change removes that
temporary precondition and enables the exception together. The flag alone is
insufficient. Its plan must show one in-place update to the managed entrypoint.
Apply through Semaphore and require a fresh zero-change verification plan.
The rule is limited to the exact Freehand POST path on the inference host with
one nonempty Bearer-shaped Authorization header, JSON content type, and no query.
The gateway performs authentication. The rule skips the one identified Cloudflare
managed rule and does not skip the managed phase or OWASP. Rollback is a reviewed
source change that disables the exception, followed by **Apply Cloudflare Tofu**
through Semaphore, setting the flag to `false` while keeping the managed
entrypoint in state. Verify the rollback plan contains one in-place update and
its post-apply plan has zero changes. Stop if adoption, activation or rollback
plans any unrelated change.
After this resource is adopted into the shared R2 state, do not run an older
checkout of this root against that state; it does not declare this entrypoint and
could plan to remove it.

## Mail records

`mail.tf` adopts the zone's existing mail records (MX, TXT, CNAME, none proxied). Plan 29
decision B4 ([`29-platform-mail.md`](../../../plan/development/29-platform-mail.md), unit S8)
makes this an exception to plan 13's rule that external records stay outside tofu. The
exception covers the mail records only.

### Declaring a record

The records come from the inventory variable `cloudflare_mail_dns_records`, which is read
from site-config inventory only; the playbook refuses it as an extra var. The playbook passes
it to tofu as `TF_VAR_mail_dns_records`. Declare `cloudflare_mail_dns_records` under the
inventory's `all` vars (or as `localhost` host vars): the play runs on localhost and does not
read group vars, so a declaration on any other group is silently ignored.

```yaml
cloudflare_mail_dns_records:
  <key>:
    type: MX            # MX, TXT or CNAME
    name: <record name>
    content: <content>
    ttl: <ttl>
    priority: <priority> # MX only
    comment: <comment>   # optional
```

| Placeholder | Meaning | Where the real value lives |
| --- | --- | --- |
| `<key>` | A stable lowercase name for the record, matching `^[a-z0-9][a-z0-9_-]*$` | site-config inventory |
| `<record name>` | The full record name (FQDN) under `<zone>`, exactly as the zone holds it | site-config inventory |
| `<content>` | The record content, exactly as the zone holds it | site-config inventory |
| `<ttl>` | The record TTL, as a number | site-config inventory |
| `<priority>` | The MX priority; present if and only if the type is MX | site-config inventory |
| `<comment>` | An optional record comment | site-config inventory |

An optional `private_routing` boolean is also accepted. `name` and `content` must be exactly
what the zone holds, because the record-id lookup matches type, name, content and (for MX)
priority exactly and refuses a declaration that matches zero or several live records.

### Adopting the records

1. Declare the records in site-config inventory.
2. Run **Apply Cloudflare Tofu** with `tofu_action=plan`. Expect
   `Plan: N to import, 0 to add, 0 to change, 0 to destroy.` and tofu exit code 2. The
   edge-dns step result records `fail` and its change count is not parsed, because the count
   pattern expects `Plan: N to add` (follow-up AC-1205). The mail plan guard receipt, which must
   report safe, is the gate for this first plan.
3. Run it with `tofu_action=apply`. With mail records declared, the apply uses that run's saved
   plan, never `-auto-approve`.
4. The post-apply plan must print no changes; the mail plan guard checks it again.

The mail plan guard fails closed: with mail records declared, a run whose plan or `tofu show`
produced no receipt is refused before apply. A guard refusal naming attribute X means: declare
X in the inventory entry; never edit the live record in the Cloudflare console.

Removing a declaration is refused: `lifecycle { prevent_destroy = true }` makes any apply that
would destroy or replace a mail record fail, including with `-auto-approve`. Retiring a record
is the work of a later unit. Deleting the `cloudflare_dns_record.mail` resource block from
`mail.tf` removes the protection, so that change needs its own review.

### The generated imports file

The playbook looks up each declared record's id at run time and writes literal import blocks
to `mail-imports.tf` in this directory. The file is generated and gitignored, and a real run
removes it at the start and at the end. A dry run refuses to start while one is present.

The import blocks cannot live in `mail.tf`. Measured with OpenTofu 1.11.0 in
`docker.io/semaphoreui/semaphore:v2.19.11` (the image pinned in
`platform/services/semaphore/deployment/compose.yml`):

- `import { for_each = <variable-derived map> }` is refused by validate and plan ("known only
  after apply"), even for an empty map.
- A plan with only imports exits 2 under `-detailed-exitcode`; after the apply a new plan exits
  0 with "No changes."
- `prevent_destroy` fails an apply that would destroy or replace a mail record, including with
  `-auto-approve`.

The OpenTofu version of the production Semaphore image was not read (not verified). None of
this has been run against Cloudflare (not verified).

See the [Cloudflare plan](../../../plan/development/13-cloudflare-iac.md) for design history.
