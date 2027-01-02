# Cloudflare — OpenTofu (platform IaC)

OpenTofu manages the platform WAF ruleset and Caddy-facing service DNS records as
code. Run changes through Semaphore **Apply Cloudflare Tofu**, which invokes
[`apply-cloudflare-tofu.yml`](../../playbooks/apply-cloudflare-tofu.yml).

## Ownership

`waf.tf`, `ratelimit.tf` (the `http_ratelimit` entrypoint — per-source ceilings for
machine APIs) and `dns.tf` declare managed resources. `imports.tf` records completed
WAF/DNS adoption; it is not a pending DNS phase. `health.tf` declares one health check and its
mail notification, only when the inventory declares them (see
[Public address health check](#public-address-health-check)). `app-host.tf` declares one
public app outside the site, also only when the inventory declares it (see [App host](#app-host)).
`product-client.tf` excepts the product gateway's own client from the rate limit, also only when declared
(see [Product client](#product-client)). Unmanaged resources remain outside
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

`inference_api_chat_exception` is a second exception with the same conditions and the same
single rule, for `POST /v1/chat/completions`: pi's summary of a long conversation quotes shell
commands, which matched that rule. It has its own flag,
`inference_api_chat_exception_enabled`; activation and rollback each plan one in-place update.
A plan refuses any leading skip that is not exactly a declared exception, so changing an applied
exception's fields takes two applies: flag off, then the new text with the flag on. After an apply,
send the check below. The credential is a dummy, so no model is called: 401 means the request passed
the edge and the gateway refused the key; 403 with `Attention Required!` means the check failed. It
does not say which rule refused the request: read Security Events for that.

```bash
curl -sS -w '\n%{http_code}\n' "https://inference.<zone>/v1/chat/completions" \
  -H 'Authorization: Bearer not-a-real-key' -H 'Content-Type: application/json' \
  --data '{"model":"any","messages":[{"role":"user","content":"echo hi; python -c \"print(1)\""}]}'
```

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

## Public address health check

`health.tf` declares one Cloudflare health check on a public address and one mail notification for
it. Every other alarm runs inside the site, so none of them can report that the whole site is
offline. Cloudflare asks the address every 60 seconds from outside, sends a mail when it stops
answering, and sends another when it answers again.

### Declaring the health check

The check comes from the inventory variable `cloudflare_health_check`, which is read from
site-config inventory only; the playbook refuses it as an extra var. The playbook passes it to tofu
as `TF_VAR_public_health_check`, and the account id, read from the zone, as `TF_VAR_account_id`.
Declare `cloudflare_health_check` under the inventory's `all` vars (or as `localhost` host vars):
the play runs on localhost and does not read group vars, so a declaration on any other group is
silently ignored.

```yaml
cloudflare_health_check:
  hostname: <hostname>
  path: <path>
  expected_codes: ["<code>"]
  notify_email: <mail address>
```

| Placeholder | Meaning | Where the real value lives |
| --- | --- | --- |
| `<hostname>` | The public name to ask, in lower case, without scheme or port | site-config inventory |
| `<path>` | The path to ask; it starts with `/` | site-config inventory |
| `<code>` | An HTTP status that counts as healthy, such as `401` or `4xx`; list at least one | site-config inventory |
| `<mail address>` | Who gets the mail | site-config inventory |

All four keys are required and no other key is accepted. Choose a path that Caddy answers by itself
with 401 when no key is sent. That answer proves the way from the internet through Cloudflare to
Caddy, and it needs no service behind Caddy.

Removing the declaration removes the health check and the notification at the next apply.

### Token rights

The token in OpenBao `secret/services/cloudflare:api_token` needs two more rights:

- Zone > Health Checks > Edit
- Account > Notifications > Edit

With the check declared, the playbook reads both lists before it writes anything, and it stops with
the name of the missing right. A token that holds only the read right passes this test, and the
apply then fails.

### Testing the mail

1. Declare a wrong expected code, for example `["418"]`.
2. Run **Apply Cloudflare Tofu** with `tofu_action=plan`, review the change count, then run it with
   `tofu_action=apply`.
3. Wait for the mail that says the address is unhealthy.
4. Declare the right code and apply again. A second mail says the address is healthy.

None of this has been run against Cloudflare (not verified).

## App host

`app-host.tf` puts one name of the zone on a server outside the site, for a public app that does its
own sign-in and has callers that are not browsers. Undeclared, it creates nothing and adds no rule.
Declared, it covers that one name only:

- a proxied A record to the app's own server, created after all rules below;
- no browser check (the zone answers every other name without a skip rule with a challenge, HTTP 403).
  The country and AI-crawler blocks in `waf.tf` still apply;
- encryption Full (strict), no caching, and no rewriting of the answers;
- writes (`POST`, `PATCH`, `DELETE`) on the declared paths skip the managed firewall rules. Every
  other request stays filtered.

### Declaring the app host

The inventory variable `cloudflare_app_host` is read from site-config inventory only; the playbook
refuses it as an extra var and passes it to tofu as `TF_VAR_app_host`. Declare it under the
inventory's `all` vars (or as `localhost` host vars), as for the health check above.

```yaml
cloudflare_app_host:
  hostname: <hostname>
  address: <address>
  unfiltered_paths: ["<path>"]   # optional
  certificate_request: |         # optional
    <request>
```

| Placeholder | Meaning | Where the real value lives |
| --- | --- | --- |
| `<hostname>` | The public name: one lower-case label directly under the zone, and no name from `dns.tf` | site-config inventory |
| `<address>` | The IPv4 address of the app's server | site-config inventory |
| `<path>` | A path whose writes skip the managed firewall rules. With a `/` at the end it covers everything below it, otherwise it is exact. `/` alone is refused. Declare only paths where the app itself checks sign-in, size and content | site-config inventory |
| `<request>` | The app's certificate request in PEM form, made on its server so that the private key stays there. It is not secret | site-config inventory |

Removing the declaration removes the record and the rules at the next apply, and revokes the certificate
issued here. Both the configuration
rules and the cache rules of a zone are one list each, which this root creates and deletes as a
whole. The playbook therefore refuses to apply a plan that deletes one of them while it holds a rule made
elsewhere.

### Before the first apply

1. Give the token in OpenBao `secret/services/cloudflare:api_token` two more rights:
   Zone > Config Rules > Edit and Zone > Cache Rules > Edit. With a `certificate_request` it needs a
   third, Zone > SSL and Certificates > Edit. The playbook tests them before it writes anything and
   names the missing ones. A token that holds only the read right passes this
   test, and the apply then fails.
2. Decide where the server's certificate comes from, because Full (strict) refuses one Cloudflare does
   not trust for the name:
   - With `certificate_request` declared, the apply issues a Cloudflare Origin CA certificate for this
     one name, valid for 15 years, and the run shows it. Put it on the server. Until the server presents it,
     the name answers with Cloudflare's error 526. A changed request replaces the certificate and
     revokes the old one, so the name fails again until the server has the new one.
   - Without it, the server must present its own trusted certificate before the apply.

The playbook also stops when the zone already has a list of configuration or cache rules that is not
the app host's, even an empty one, because Cloudflare accepts no second list. It stops as well when the
name already has an A, AAAA or CNAME record this root did not create.

### Checking the result

Run **Apply Cloudflare Tofu** with `tofu_action=plan`. The first plan shows three resources to add,
or four with a `certificate_request`, and one, `cloudflare_ruleset.custom_firewall`, to change. After the apply, compare an answer through the name with
the same answer from the server itself: status, body and `Cache-Control` must match, and
`cf-cache-status` must never be `HIT`.

This has not been run against Cloudflare (not verified). `tests/app-host.tftest.hcl` plans the
declaration against a mocked Cloudflare: run `tofu init -backend=false` and `tofu test` in this
directory. CI has no OpenTofu, so it does not run there.

See the [Cloudflare plan](../../../plan/development/13-cloudflare-iac.md) for design history.

## Product client

`ratelimit.tf` allows ten requests in ten seconds per source address. A product calls the product gateway
(`product.inference.<zone>`) from one server, so all its users together share the ten. `product-client.tf`
adds one custom rule that lets the declared addresses skip the rate-limit phase on that name, and nothing
else. Every other sender keeps the limit, and the gateway's own budget limits the product.

```yaml
cloudflare_product_client_addresses: ["<address>"]
```

`<address>` is one public IPv4 or IPv6 address the product's server calls **from**, declared under the
inventory's `all` vars (site-config). Ranges are refused. Cloudflare answers every name of the zone over
IPv6 too, so a server with IPv6 needs that address as well. Take an address out before its server is given
up, because the provider hands it to somebody else.

Declare it only when the product needs more than ten requests in ten seconds. To check it after the
apply, send more than ten requests in ten seconds to a `/v1/` path of the name: from the declared server
none gets status 429, from any other address the eleventh does.
