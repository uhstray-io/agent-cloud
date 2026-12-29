# o11y deployment

Author: Joseph A. Wisneski IV <stray@uhstray.io>.

`platform/playbooks/deploy-o11y.yml` manages the stack through Semaphore. Its
private inventory may define `dgx_spark_nodes` (name and address per node),
`dgx_spark_head_address`, `dgx_spark_head_name`,
`dgx_spark_node_exporter_port`, and `dgx_spark_api_port`. Set
`dgx_spark_gpu_exporter_enabled` and `dgx_spark_gpu_exporter_port` only after the
GPU exporter is validated on the nodes. `dgx_spark_scrape_enabled` defaults to
false: declaring nodes alone does not start scraping or page the ops channel.
The deployment removes the DGX scrape file while scraping is disabled.

With DGX scraping enabled, a single `image_primary_svc` host adds the
`dgx-spark-image` job. It reads `/metrics` at `image_bind` and `image_port`
without an API key. The job follows `image_server_tls`. For HTTPS, Prometheus
mounts only the public CA bundle and verifies `image_tls_server_name`
(default `image-primary.<dns_site>.<dns_zone>`). Coordinate the switch with
the server and gateway. Verify `up{job="dgx-spark-image"} == 1` and
`vllm_omni:peak_memory_mb{job="dgx-spark-image"}` after deployment.

Before enabling scraping, publish `Probe o11y DGX Exporter (Dev)` through the
scoped Semaphore template workflow. With the exact reviewed Dev SHA, select one
inventory-declared `probe_node_name` per run. The play reports the receiver's
route/source and makes one direct five-second `/metrics` request. Leave
`probe_expect_reachable=false` while the DGX owner observes the blocked packet
and its on-wire source. After the reviewed source-scoped firewall rule is
applied, repeat with `probe_expect_reachable=true` and require HTTP 200 on both
nodes. `Probe o11y Metrics Endpoint (Dev)` then checks the head's vLLM
`/metrics` with `probe_target=dgx-vllm`; its head address/name and API port
must match the private inventory. Only after all three metrics endpoints answer
from the receiver, enable `dgx_spark_scrape_enabled` in a separate private
inventory PR and verify the named Prometheus series. Keep GPU scraping and Loki
shipping separately gated.

For agentgateway, first bind its stats listener to its static LAN address and
apply a firewall rule limited to the o11y receiver. Run the same endpoint probe
with `probe_target=agentgateway`. Declare `agentgateway_metrics_address` and
`agentgateway_metrics_port` in a later private inventory PR only after that
probe gets HTTP 200. The receiver deploy refuses a target that differs from
the gateway's declared stats bind and port. An early scrape declaration creates
`up=0` and can fire the production service-down alert on the next o11y deploy.

The playbook renders `config/scrape.d/dgx-spark.yml` from the private inventory
and reloads Prometheus only if that file changes. The file is gitignored; keep
real node addresses in `site-config`. Metrics use the `service`, `component`,
`cluster`, `env`, and `node` labels. Retention defaults to 15 days for Prometheus
and 7 days for Loki until measured ingestion justifies a change.

Alloy's Loki external label and Prometheus's external label use the same
`o11y_cluster` inventory value. Local development defaults to
`agent-cloud-local`; production deploys require the label explicitly. This
implements the cluster-label portion of `estate-wide-observability-instrumentation`
task 3.3 (2026-09-28); the remaining instrumentation work stays with that change.
The source configs are `templates/config.alloy.j2` and
`templates/prometheus.yml.j2`; `Deploy o11y` renders their runtime files under
`config/` before starting the containers.

Receiver-owned signals carry the bounded `target_id="service:o11y"` alongside
their existing `service` labels. Prometheus applies it to the seven static
receiver scrape targets; Alloy applies it only to local container logs and
opt-in metrics whose Compose project is exactly `o11y`. The journal pilot adds
the same identity to its fixed `o11y-alloy` source, then a source-local
attributes processor upserts the Loki label hint to
`service,signal,target_id` before OTLP export. The shared receiver retains its
`service,signal` insert default, preserving the journal-provided hint without
adding `target_id` to other OTLP logs. This source slice does not establish a
receiver trace producer or a live receipt.

The agentgateway operations dashboard currently displays raw 4xx access records
from Loki. Its `http.status` filter does not parse or group a rejection reason.
Gateway tasks 4.2/4.3 must capture a real OTLP record and verify the exported
line shape and reason field before a reason-grouped panel can be implemented or
claimed complete.

Gateway spans always go to Tempo. Setting `o11y_gateway_span_logs_enabled: true`
in private inventory (default off) also writes one structured Loki line per span
under `{service="agentgateway", signal="span"}`: span name, status, duration and
trace id only, with no span attributes copied. It reuses the gateway OTLP/gRPC
receiver, so it needs no new port and the same receiver-inbound rule from the
gateway host to `o11y_otlp_bind:4317`. The client-view dashboard plots HTTP and
model (`agentgateway_gen_ai_server_request_duration`) p95 side by side, and the
inference latency dashboard links to it.

## OTLP receiver mutual TLS source contract

`o11y_otlp_tls_enabled` defaults false. When enabled, the existing OTLP gRPC
listener requires a step-ca client certificate, and the receiver-host journal
collector presents its fixed `o11y-journal` client leaf while verifying the required
`o11y_otlp_tls_server_name`. The receiver uses its fixed `o11y-otlp-server` leaf and
the authoritative root/intermediate bundle. Both certificate directories and the
bundle are mounted read-only. Alloy rereads staged leaves natively; existing
connections are not immediately reauthenticated after a reload.

Alloy's client-CA check verifies trust-chain membership, not a gateway-specific SAN,
so the existing source-scoped firewall remains part of the sender boundary. The
source change does not enable private inventory or prove live activation. Leaf
issuance, gateway exporter transport, coordinated journal/receiver rollout, runtime
mount and delivery checks, and OpenSpec task 6.5 handshake/refusal evidence remain
separate gates. Keep the switch false until those owners coordinate the rollout.
TLS-enabled Clean Deploy is refused because it would remove the issued certificate
tree.

## OTLP receiver resource bounds — source slice for task 3.3

Both OTLP inputs pass directly through their own Alloy memory limiter before
the existing gRPC trace/access-log and HTTP conformance-log routes. Each
limiter checks every second, with a 384 MiB hard heap limit and a 64 MiB spike
allowance (320 MiB soft threshold). The shared Compose base caps the Alloy
container at 512 MiB in local and production deployments; the local overlay
does not set a second Alloy cap. Gateway traces keep the optional
`o11y_gateway_span_logs_enabled` fan-out after the limiter.
These are initial source bounds, not measured tuning values; compare them with
receiver memory headroom before rollout.

The Tempo path batches at most 512 spans per batch (256 triggers a send, with a
one-second timeout), holds at most 128 queued batches with two consumers, uses
a 10-second exporter request timeout, and retries up to five minutes with a
30-second maximum interval. The queue is in memory and does not survive Alloy
restart. Its item count is bounded, while serialized byte size depends on span
payloads; the memory limiter and container cap provide the aggregate memory
bounds. Queue overflow, memory-limiter refusals, and lost data remain possible
during sustained receiver or Tempo outages; the alert source rules below do not
prove metric exposition or runtime delivery.

### Loki and Tempo ingestion caps — task 3.3 source slice

The committed Loki and Tempo configs make the pinned images' finite ingestion
defaults explicit: Loki uses global rate limiting (4 MB/s, 6 MB burst), a
5,000-stream aggregate limit, 3 MB/s per-stream rate with a 15 MB burst, a
256 KB line limit, and at most 15 labels per series. Tempo uses its local
strategy, 15,000,000 bytes/s with a 20,000,000-byte burst, 10,000 live traces
per user per ingester, and a 5,000,000-byte trace limit. These are aggregate
default-equivalent caps, not per-target controls; making the defaults explicit
does not establish a measured target budget or live config acceptance.

Rollout remains gated on measured baselines and follow-on per-target budget and
alert work. Keep task 3.3 open until its remaining source and live acceptance
gates are met; do not infer runtime acceptance from parsing these files.

### Per-scrape response and label budgets — task 3.3 source slice

Every declared Prometheus scrape job, including the optional DGX GPU job and
host-node fragments, and Alloy's local-container scrape use the same private
inventory object:

```yaml
o11y_scrape_limits_reviewed: true
o11y_scrape_limits:
  body_size_limit_bytes: <integer from 1 to 167772160>
  sample_limit: <integer from 1 to 100000>
  label_limit: <integer from 1 to 640>
  label_name_length_limit: <integer from 1 to 1280>
  label_value_length_limit: <integer from 1 to 20480>
```

The object is required and must be marked reviewed before a production render;
missing or unreviewed production values fail closed before deployment. The
review flag is an explicit rollout gate, not evidence that a live baseline was
measured. Until each current production target has a reviewed baseline, keep
the flag unset and do not deploy the candidate limits. Local mode has finite
defaults (16 MiB response, 10,000 samples, 64 labels, 128-byte label names,
2,048-byte label values) for development. Production values must be YAML
integers, positive, and no greater than ten times those finite local baselines;
the existing `o11y_scrape_sample_limit`, when set, must be a positive YAML
integer no greater than 20,000. Missing, unreviewed, malformed, nonpositive,
or excessive production values are refused before placement or rendering; they
are never coerced or clamped to one.

Alloy takes `body_size_limit` as a units string (for example `16MiB`), not a
number, so its config appends the `B` unit to the bytes carried in
`O11Y_SCRAPE_BODY_SIZE_LIMIT_BYTES`; a bare number fails the config load and
crash-loops the container. The other four limits stay numeric.

The existing `o11y_scrape_sample_limit` remains the stricter ceiling for the
receiver-host and host-node exporters, and for the scrapes of Alloy's own self-metrics. One filter,
`o11y_effective_scrape_limits` (`platform/playbooks/filter_plugins/o11y_scrape_budget.py`), defines
that sample limit for both producers: `templates/env.j2` gives it to Alloy's self-scrape,
`templates/prometheus.yml.j2` to Prometheus's `alloy` and `receiver-host` jobs, and every availability
source-review caller passes the same result, so the source gate compares whichever producer is current
against the limit it was given. The other Prometheus jobs keep the declared `sample_limit`.
The scrape-baseline survey's budget preview and loaded-limit coverage read the same capped-job set
(`CEILED_SAMPLE_JOBS` in that module: `receiver-host`, `host-node` and `alloy`), so they judge each job
against the limit it actually runs with. All scrape paths retain the forbidden
label drop and target identity labels. Per-scrape bounds restrict one response
at a time; they do not cap lifetime series churn as label values change across
scrapes. Live target readback, over-budget refusal checks, and calibration of
the private values remain open. Prometheus's `body_size_limit` is documented
as experimental in the pinned v3.1.0 configuration reference.

### Native endpoint availability source contract — task 2.2/3.3 source slice

The private estate declaration remains the only target authority. An applicable
`signals.health` entry may opt into `collection_method: alloy-blackbox-http`
with one fixed RFC1918 IPv4 HTTP(S) GET endpoint, exact accepted statuses, and
`budget.health` interval, timeout, body, and sample limits. HTTPS requires a
reviewed DNS server name and `system` or `internal-ca` trust; certificate
verification stays enabled. Redirects and environment proxying are disabled.
Endpoints, TLS names, and activation limits belong in site-config, never in this
repository, command logs, or rendered labels.

Source validation requires a matching canonical inventory revision, explicit
reviewed enablement, a nonempty deployed target set, receiver-matching
environment, and finite limits. Source safety ceilings are 64 targets, 30–3600
second intervals, probe timeout at most 10 seconds, scrape timeout at most 30
seconds with probe < scrape <= interval, response bodies at most 65,536 bytes,
raw scrape samples at most 256 and within the existing shared cap, aggregate
probe timeout at most 120 seconds, and at most 384 retained series. These are
hard source ceilings, not production defaults or a measured cadence. The
candidate retains six fixed families and fixed service, target, environment,
cluster, job, and instance labels; endpoint text is not a label.

Availability is explicitly off by default. Enabling it requires
`o11y_availability_probes_enabled` and `o11y_availability_probes_reviewed` to be
true, a revision-matched `estate_coverage_inventory` target declaration, and
finite reviewed limits. Before placement and immediately before lifecycle
apply, the deployer must prove the actual Linux network namespace is distinct;
after apply it must bind the new Alloy process to the reviewed candidate and
pass the fixed component, target, loaded-limit, and fresh-sample readback gates.
These source gates and their regressions are implemented. A bounded pinned
Alloy v1.5.1 fixture also parsed the expected component metadata after warm-up.
No production inventory or live source transition has been accepted, and the
fixture does not prove fresh sample delivery or endpoint health; runtime
availability and probe traffic remain unverified. Candidate rendering, source
tests, and the public source flag alone do not establish runtime availability.
The Alloy handler and profile consumer use loopback in the availability overlay;
internal-CA trust uses the existing public CA bundle in a read-only mount,
deduplicated with the OTLP TLS overlay. Existing self-monitor labels and metrics
are forwarded through the existing private receiver path. Keep task 3.3 and all
live acceptance gates open.

**Proving the namespace gate before the first enable.** `Survey o11y Availability Gate (Dev)`
(`survey-o11y-availability-gate.yml`) runs the pre-placement namespace proof in enabled mode and
prints one fixed category. `isolated` means the proof passed for the receiver as it runs at that
moment. Any other value names the decision point that refused: `namespace_alloy_unavailable` (no
single project Alloy container running with a start time), `namespace_alloy_host_port`
(a container publishes host port 12345), `namespace_shared` (the Alloy network namespace equals the
host's, which is the helper's own network namespace, or a project sibling's), `namespace_network_mode` (a network mode that is host, none, or joins
another namespace), `namespace_provider_unverified` (the compose or podman provider, its version or
executable identity, or the enabled-mode overlay does not match), `namespace_unstable` (two passes
disagree, or an expected fingerprint does not match), `namespace_runtime_unreadable` (an inspect,
`/proc` (including the helper's own namespace) or listing read failed or was malformed, or a running
container had no usable pid), `namespace_internal_error` (the helper raised an unexpected error; no
detail is printed), and `namespace_unverified` for every other refusal. The filter adds
`namespace_helper_failed` when the helper exited with a code other than 0 or 2 before printing a
result. The producer source gate
(`--verify-availability-source`) reports `namespace_unverified` in place of the finer categories, so
its fixed reason set does not change.
The survey reads no activation switch, places nothing, and prints no container, process or namespace
identity. A refusal is evidence about the receiver's current state, not a verdict on the overlay, and
an `isolated` result does not accept availability: the source, placement and post-apply gates still
apply. The survey covers only the pre-placement runtime proof.

**Candidate-mode refusals.** The effective compose file checks run in candidate mode (`deploy.sh`,
on the real enabled deploy, at three points: before the first start, before the final start, and
after apply). Each refusal names the decision point that raised it:
`namespace_candidate_compose_unreadable` (an overlay file is missing, `compose config` failed, its
output is not UTF-8 or YAML, `services` is not a mapping of 1 to 32 entries, a service entry is not a
mapping, or the project `name` is missing or empty),
`namespace_candidate_inputs_label` (more than one final label overlay, an overlay path or file that
does not validate, a label service set that differs from the services, or an
`io.agent-cloud.inputs-sha256` label that does not match), `namespace_candidate_pod` (enabled mode
without `x-podman: {in_pod: false}`), `namespace_candidate_alloy_spec` (the `alloy` service is missing
or not a mapping, or its entrypoint, command, network mode, image or config mount differs from the
declared one; the config mount is read in either form, the long mapping Docker Compose emits or the
short `source:target:ro` string `podman-compose config` keeps), `namespace_candidate_ports` (a port list or entry is malformed, a port uses 12345, or
an Alloy port is outside the declared target, protocol or loopback and private address rules),
`namespace_candidate_project` (the running Alloy belongs to a different project than the candidate),
and `namespace_network_mode` (a service other than `alloy` declares a network mode; Alloy's own network mode is part of `namespace_candidate_alloy_spec`). `deploy.sh` prints one line,
`Availability gate category: <category>`, before its error message, so the failing decision is in the
deploy output. The current-source check of `deploy.sh` prints the same line with the reason the source
helper gave (for example `native_readback_timeout`), `source_helper_failed` when the helper exited
with a code other than 2, and `source_unverified` when it gave no usable reason. It never prints the
helper's raw output. The producer source gate folds all of these
to `namespace_unverified`.

**Post-apply source readback refusals.** After the lifecycle apply, the deploy reads the Alloy
self-metrics producer back and prints `Post-apply self-metrics producer diagnostic: <category>`
when it does not observe the reviewed producer (the pre-placement read prints the same line as
`Current self-metrics producer diagnostic`). With availability enabled the readback also binds
the running Alloy to the reviewed candidate config, and each binding check has its own category:
`native_binding_digest_invalid` (no valid candidate digest), `native_binding_started_before_apply`
(Alloy was not restarted after the apply boundary), `native_binding_argv` (Alloy's command line),
`native_binding_compose` (the effective compose project), `native_binding_image`,
`native_binding_config_digest` (the placed config is not the reviewed candidate),
`native_binding_config_bytes` (the config Alloy loaded differs from the placed one),
`native_binding_components` (an unknown root component or a config-loading `import`, `module` or
`remotecfg` block; a `module = ...` attribute is not a block) and `native_binding_mounts`.
`native_source_identity_changed` means the Alloy process changed during the read,
`native_source_transition_unproven` that a producer change was not proven by a new Alloy process,
and `native_source_internal_error` that the helper raised an unexpected error. Reading the current producer
itself reports `native_identity_alloy_count` (not exactly one `alloy` service container),
`native_identity_alloy_not_running`, `native_identity_podman_unavailable`, `native_targets_unavailable`
(the Prometheus targets API did not answer) or `native_targets_invalid` (its response was
malformed, over the bounded target count, or carried warnings). The read-only
`Survey o11y Scrape Baseline (Dev)` runs the same binding without applying anything.

The Dev-bound survey can also emit an optional **source-only candidate
compatibility preview** when `o11y_scrape_limits_reviewed` is true and the
candidate object is complete. It compares every fixed public job category in
the bounded receipt with the declared global candidates; `receiver-host` and
`host-node` use the smaller of the global sample limit and
`o11y_scrape_sample_limit` (whose source default is 2,000). Each observed
maximum must be strictly below its candidate, so equality reports
`incompatible`. Missing or unreviewed candidates produce only the fixed
`unavailable/candidate_limits_unavailable` result and do not fail or alter the
baseline receipt. The preview prints no limit or observation values. It is a
comparison of the survey window and source candidates, not live enforcement,
deployment acceptance, or proof that Prometheus loaded those limits.

Operational evidence through 2026-10-13: Dev task 5057 reported Alloy healthy;
task 5058 completed the o11y deployment in check mode; and prior real deploys
5037 and 5042 recorded a changed deployment followed by a no-change rerun.
Read-only baseline task 5062 reported 11 healthy scrape targets. Its 24-hour
`scrape_samples_scraped` maxima were 3,059 for Loki and 2,285 for Grafana; the
DGX category covered three targets and a maximum of 42 stored-series labels in
the 24-hour series query. Response-body bytes are a separate point-in-time GET
measurement, not a 24-hour maximum. These values are review inputs and do not
prove future load, runtime rejection, or loaded configuration.

The Dev-bound read-only `Survey o11y Scrape Baseline (Dev)` queries active targets
and the 24-hour maximum of `scrape_samples_scraped` from the existing Prometheus
instance. Prometheus v3.1.0 exposes `scrape_body_size_bytes` only when
`--enable-feature=extra-scrape-metrics` is set, and the committed production
Compose command does not set it. The survey does not enable that feature or
change/restart/reload Prometheus. Instead, its receiver-side helper uses the
active target list, privately joins each target to its 24-hour sample maximum,
and performs one direct HTTP GET from the existing Grafana container for each
currently healthy target. The GET sends `Accept-Encoding: identity`, follows no
redirects, uses no proxy or authentication, and discards the response body while
counting at most 160 MiB with explicit connect and overall timeouts. The helper
requires curl 8.4 or newer so the download limit also applies to unknown-length
responses. It refuses non-HTTP URLs, userinfo, query strings, URL/instance host
or port mismatches, unsupported jobs, duplicate targets, unhealthy targets,
missing sample series, empty bodies, non-2xx responses, compressed responses, and
oversized or incomplete probes. URLs, private labels, response bodies, API
responses, and subprocess errors stay inside the protected helper invocation.

After validating all active targets, the helper also queries Prometheus
`/api/v1/series` once per target with a selector fixed to that target's exact
`job` and `instance` and a 24-hour start/end window. It derives the maximum
stored-series label count and maximum UTF-8 label-name and label-value byte
lengths, then aggregates those numeric maxima by the same fixed public job
categories. The private selector is sent to curl through config on stdin, not
argv. API responses are capped at 16 MiB and require a successful HTTP status
and complete, unambiguous series data; any missing or malformed response refuses
the receipt.

The sanitized receipt groups by fixed public job names, reports active and
healthy/unhealthy target counts, and shows integer sample maxima for 24 hours,
point-in-time response-body byte maxima, and 24-hour stored-series label
maxima. The direct GET is a current observation, not a 24-hour response-size
maximum. The series API describes stored series metadata selected for the time
window and may include series without samples in that period; these maxima are
not proof of every future label value or lifetime series churn. Treat the
measurements as inputs for reviewing sample, body-size, and label limits. They
do not establish runtime rejection behavior or acceptance of configured limits
by deployed binaries. Label limits still require review and runtime acceptance.
Keep task 3.3 open until its full source and live acceptance gates are met.
Check-mode output is explicitly unverified.

The survey does not read a mounted scrape file as evidence that Prometheus
loaded it. Its loaded-limit receipt uses the pinned v3.1.0
`/api/v1/status/buildinfo`, `/api/v1/status/runtimeinfo`, and
`/api/v1/status/config` endpoints. It requires version `3.1.0`, successful
reload state, stable process/config timestamps, and byte-identical config
readbacks around the runtime snapshots. A changed or malformed readback becomes
a fixed `unavailable` result; this is a bounded consistency check, not an atomic
snapshot or proof against an unobserved change-and-revert between requests.

Prometheus's status-config endpoint serializes the main in-memory `Config`;
`scrape_config_files` remains a list of patterns, while loaded file-job
expansion is exposed separately by `Config.GetScrapeConfigs()` and is not used
by the endpoint. See the pinned [Prometheus 3.1.0 API handler](https://github.com/prometheus/prometheus/blob/v3.1.0/web/api/v1/api.go#L1531-L1551)
and [config implementation](https://github.com/prometheus/prometheus/blob/v3.1.0/config/config.go#L283-L331).
The receipt parses only inline jobs and compares all five effective values
against the reviewed inventory; `receiver-host` uses the stricter of the
reviewed global sample limit and `o11y_scrape_sample_limit`. A missing, invalid,
or mismatched value does not pass. Split scrape-file jobs remain explicitly
unverified, including DGX and host-node jobs. Raw YAML, targets, limit values,
paths, and errors remain in protected tasks; the visible loaded-limit receipt
contains only fixed statuses, reasons, and public job categories.

The candidate preview and active-load baseline remain separate receipts. A
loaded-limit match proves only the values visible in the inline status-config
readback match reviewed candidates at that observation point. It does not prove
over-budget runtime rejection. Verified live Dev survey task 5194 at reviewed
SHA `ed547385` succeeded with 11 targets across nine public categories and a
compatible candidate preview for all nine. That task proves the baseline and
candidate comparison only; it contains no loaded-limit readback or rejection
evidence. Keep task 3.3 open, retention unchanged, and live acceptance pending.
Check mode reports the baseline, candidate preview, and loaded limits as
`check_mode_unverified`.

The survey also emits an independent alert-input availability receipt for the
six raw counters referenced by the existing Alloy receiver/exporter, Loki
discard, and Tempo discard alerts. Each raw selector query explicitly sets
`lookback_delta=5m` and omits `or vector(0)`, so an empty vector reports a
missing or stale input. The helper validates the query response shape, privately
joins series to active targets, permits multiple distinct reason series, and
requires finite nonnegative values. Each public row contains only its fixed metric family, status
(`observed_zero`, `observed_nonzero`, `missing_or_stale`, `absent_lazy_counter`, or `unavailable`), and
fixed reason. `absent_lazy_counter` applies only to the Alloy enqueue-failed and Loki discarded-samples counters, which upstream
creates on the first drop: it is reported when the family is empty but a liveness series is present for every
expected target of the same job, and it never counts as an observed zero. Labels, values, timestamps, selectors, URLs, response bodies, and
exceptions stay private. Failures remain isolated from the active-load baseline,
candidate preview, and loaded-limit receipt; check mode reports
`check_mode_unverified`. This source receipt does not prove metric exposition,
controlled loss, or alert delivery.

Operator-supplied verified sanitized Dev survey task 5208 evidence reports 11
healthy targets across nine public categories. Seven inline categories matched
reviewed loaded limits; agentgateway and dgx-spark remained unverified because
their jobs come from split scrape files. The separate source-only candidate
preview was compatible for all nine categories. This evidence predates the new
alert-input receipt and does not verify its runtime behavior. Task 3.3 remains
open, split-file jobs remain unverified, and retention is unchanged.

**Split scrape-file source drift, 2026-10-13:** The same exact-SHA-guarded
receiver survey now reads only the generated `agentgateway.yml` and
`dgx-spark.yml` files from the receiver's declared deployment checkout. It
opens the expected files without following symlinks, requires bounded regular
single-link files, rejects malformed YAML, aliases, duplicate keys, duplicate
or unexpected jobs, and compares all five finite limits with reviewed
inventory. The protected helper result carries no file paths or raw config;
the visible receipt contains only fixed `agentgateway` and `dgx-spark`
categories and fixed status/reason codes. A match proves only on-disk source
values at that read. It does not establish that Prometheus mounted or loaded
those bytes or enforces the limits. Keep both categories `unverified` in the
separate loaded-limit receipt, keep task 3.3 open, and treat check mode as
`check_mode_unverified`. No live survey or deployment is claimed for this
source slice.

**Read-only scrape baseline task 6190 (2026-10-16):** The Dev-bound survey
failed while consuming the protected helper response. The helper can return a
top-level `{"status":"unavailable","reason":"<fixed category>"}` on a
collection refusal, while the playbook expected the successful nested receipt
and dereferenced `baseline` before validating the envelope. That wrapper error
masked the helper's reason. The task output retained here does not identify the
underlying helper refusal category; it remains unknown. No baseline receipt was
produced, and task 6190 is not baseline or coverage evidence. The playbook now
classifies the exact successful envelope or an allowlisted fixed refusal before
reading nested fields; empty or malformed JSON maps to
`status=unavailable, reason=malformed_helper_response`. This source change has
not been exercised by a live survey, and task 1.3 remains open.

The Dev-bound `Survey o11y Alloy Health (Dev)` is a separate read-only
diagnostic for the fixed `o11y-alloy` receiver container. It requires the exact
reviewed controller SHA, one production `o11y_svc` target, and the receiver's
declared Podman runtime. Its helper inspects only that named container and emits
presence, run and health status, restart count, OOM state, the last health-probe
exit code, and an optional coarse started-age bucket. Missing or malformed
metadata produces a fixed refusal category; inspect JSON, process output, logs,
paths, addresses, and command details remain private. Check mode skips Podman
inspection and reports `check_mode_unverified`. This survey does not change
container state, deployment behavior, or retention. Dev check-mode task 5027 at
`318c7e84baf5e4bdb24277e50738d452465ac976` failed its Alloy health check after
eight retries with sanitized health `starting`; the root cause remains unknown,
and no production apply occurred.

### Receiver-loss and backend-discard alerts — task 3.3 source slice

The provisioned `service-telemetry` group includes an Alloy receiver-refusal
alert for `otelcol_receiver_refused_log_records_total` and
`otelcol_receiver_refused_spans_total`, a Tempo exporter queue-admission alert
for `otelcol_exporter_enqueue_failed_spans_total`, and a sustained send-failure
alert for `otelcol_exporter_send_failed_spans_total`. These are the Prometheus
counter names for the pinned Alloy v1.5.1 / OTel Collector v0.112.0 metrics.
Each optional counter uses a five-minute window and `or vector(0)`, so an absent
series contributes zero. The receiver alert adds the two refusal counts; the
queue-admission alert uses `increase` and the send-failure alert uses `rate`,
both grouped to avoid per-exporter alert instances. Refusal and enqueue-failure
rules fire above zero for two minutes; the send-failure rule requires a positive
rate for ten minutes. All use `service=o11y/alloy`. `enqueue_failed_spans_total`
means a span could not be admitted to the bounded exporter queue and was lost.
`send_failed_spans_total` increments when an exporter operation returns a final
error after retry handling; transient failed attempts followed by a successful
retry do not increment it. This identifies a final exporter-operation error,
but does not establish whether the downstream backend received or lost spans.
The pinned [base-exporter sender chain](https://github.com/open-telemetry/opentelemetry-collector/blob/v0.112.0/exporter/exporterhelper/internal/base_exporter.go)
and [exporter observation implementation](https://github.com/open-telemetry/opentelemetry-collector/blob/v0.112.0/exporter/exporterhelper/internal/obsexporter.go)
show the observation/retry boundary.
Alloy documents that failed batches are discarded after
`retry_on_failure.max_elapsed_time` if they have not been sent successfully.
See [OpenTelemetry Collector internal
telemetry](https://opentelemetry.io/docs/collector/internal-telemetry/) and
[Alloy OTLP exporter retry behavior](https://grafana.com/docs/alloy/latest/reference/components/otelcol/otelcol.exporter.otlp/).
Refused log records and spans were rejected at the receiver and were not
accepted into the pipeline.

The rules remain paused unless private inventory sets
`o11y_receiver_loss_alerts_reviewed: true`, `o11y_alerts_enabled` is true, and
the render is production (`local_mode` false, environment `prod`) without an
alert canary. The new review flag defaults false in the template; do not add it
to production inventory until metric exposition and alert delivery have been
verified.

Live acceptance requires reading the exact pinned Alloy `/metrics` endpoint
and confirming all four counters are exposed, then using a controlled,
non-sensitive refusal and a bounded queue-pressure scenario to observe the
corresponding counter increases. After enabling the reviewed inventory flag,
read back all three provisioned rules from Grafana and prove they can fire and route
through `agent-cloud-ops`, then verify resolution. For send failures, prove the
rate rule with a controlled bounded exporter failure and describe the receipt as
a final exporter-operation error after retry handling; backend receipt or loss
remains unverified. Do not use secrets, prompts,
request bodies, or span attributes in these checks. Source rendering does not
prove metric exposition, delivery, or runtime behavior; those remain
unverified.

The same group also has one aggregate alert for each backend's discarded data:
`loki_discarded_samples_total{job="loki"}` and
`tempo_discarded_spans_total{job="tempo"}`. Each uses
`sum(increase(metric[5m])) or vector(0)`, fires above zero after two minutes,
and produces one rule instance per backend rather than one per `reason` label.
The new `o11y_backend_drop_alerts_reviewed` switch defaults false; both rules
remain paused unless the existing alerts switch is enabled, the render is
production and non-local, and no alert canary is set. Active rules use the
existing low-noise `agent-cloud-ops` grouping. Grafana documents the Loki
counter and its `reason` label in [Loki monitoring metrics](https://grafana.com/docs/loki/latest/operations/meta-monitoring/metrics/)
and describes the Tempo counter and `reason` label in [Tempo trace ingestion](https://grafana.com/docs/tempo/latest/operations/manage-trace-ingestion/).
The self-monitoring dashboard adds rate-by-reason timeseries for both counters
without moving the existing panels.

Keep the review switch false in production inventory until the exact pinned
Loki and Tempo metric endpoints expose these counters and a controlled,
non-sensitive drop increments each counter. Then read the provisioned rules
back from Grafana and verify firing, `agent-cloud-ops` delivery, and resolution.
No controlled drop, live alert delivery, or telemetry-privacy proof is claimed
by this source change.

Task 3.3 still requires nonzero Prometheus size retention, broader receiver
memory/backpressure and ingestion protections, inventory-driven
environment/cluster labels across Prometheus and Alloy with dependent
dashboard/alert migration, and proof that secrets, prompts, and request bodies
do not enter telemetry. These alert source rules do not close the live metric,
delivery, or telemetry-privacy gates.

The rollout gate remains: validate rendered River with the exact pinned Alloy
image, complete final-head review and CI, run the Dev-bound Semaphore check and
reviewed apply, and prove the exact-target trace path plus refusal/drop behavior
without sensitive payloads. The local Podman and Docker daemons were
inaccessible, so cached-image availability and River validation are
unverified here; no pull was attempted and no rollout is authorized by this
source change. Complete task 3.3 and its
separate task 3.4 firewall/budget/runtime gate before expanding the sender
cohort.

The production Semaphore inventory is a static copy of private site-config. After
a private inventory change is reviewed and merged, run the code-managed
operator-side `platform/semaphore/sync-inventory.yml` check and apply from the
reviewed agent-cloud worktree against Semaphore. Set `inventory_source` to the
production inventory file from the reviewed site-config revision, then verify
Semaphore's readback matches that source before a Dev-bound deploy relies on the
new values. Pin that deploy to the exact reviewed and pushed `dev` SHA. A
site-config merge alone does not update Semaphore's inventory copy.

Deployment does not establish target reachability. Confirm each target reports
`up == 1` after the observability host and DGX firewall source rules are set.
Run `Verify o11y Metrics Target (Dev)` through Semaphore for each enabled
exporter, supplying the exact reviewed `dev` SHA, its `service` label, the
inventory-declared `host:port`, and one metric name from that exporter. The
read-only receipt requires that exact instance to be healthy and its named
series to exist in Prometheus. A different failed instance does not mask this
target's result; a service-wide check without an instance still requires every
scrape to be healthy. Keep the separate Loki log receipt for log shippers.

## Recreate only on change

`deploy.sh` starts the stack through `compose_up_if_changed` (`platform/lib/common.sh`). It
hashes every input that must restart a container — the compose files in effect (including
`compose.prod.yml` and the capacity textfile overlay when enabled), `.env`, `env/*.env` and everything under
`config/` — and stores the digest as a label on each container. A deploy whose digest and
image IDs match the running containers leaves them alone; a changed input, a re-pulled tag,
a stopped or missing container, or a leftover container whose service is no longer
declared recreates the whole project (`--remove-orphans` removes the leftover). The service set
comes from the effective config (`compose config --services` over the same files). The script prints
`DEPLOY_CHANGED=true` or `DEPLOY_CHANGED=false`, and `deploy-o11y.yml` reports the task
changed only on the first. Operator decision 2026-10-04: a second deploy with identical
inputs is a true no-op.

**Force a recreate.** Launch `Deploy o11y (Dev)` with the survey input
`deploy_force_recreate=true` (default `false`; only the literal `true`, any case, forces — `yes` or `1` do not); the playbook passes `FORCE_RECREATE=true` to
`deploy.sh` and every container is recreated even though its digest matches. Use it when a
running container holds a stale bind mount: a mounted directory (`config/scrape.d`,
`config/grafana/provisioning`, `config/grafana/dashboards`) deleted and recreated under it
keeps pointing at the deleted inode while every input hashes the same. Deploys converge those
directories in place; `platform/tests/test_no_bind_mount_dir_delete.py` fails if a deploy
task deletes one.

## Expected metrics target contract

Production per-target missing-telemetry rules stay off until private inventory
sets `o11y_expected_metrics_targets_reviewed: true`. With production alerts
enabled, the reviewed declaration must contain at least one active target or an
explicit retirement and may contain at most 100 active and 100 retired entries.
The public repo contains the schema and validator only; endpoint and identity
values belong in site-config.

Each active private entry has one stable Grafana `uid` and exact `job`,
`instance`, `service`, `cluster`, and `environment` values. Keep the UID when an
endpoint changes: update the reviewed `instance`, verify the new scrape target,
then deploy the updated rule through Semaphore. Exact matcher values are
validated before placement and serialized as PromQL/YAML strings. Target rules
use `absent_over_time(up{...}[5m])` and hold for two minutes. An endpoint that
still exists with `up=0` remains the service-down condition; a target missing
from Prometheus for five minutes is the disappeared-target condition.

The optional native endpoint-health rules keep three observations separate:
`probe_success=0` means the reviewed health contract failed while its scrape is
healthy, `up=0` means telemetry collection failed, and an absent exact
`probe_success` series is missing health data. The failed-probe rule requires
`up=1` for the same six-label target identity. The missing-probe rule uses the
reviewed health freshness window and is suppressed only by `up=0` for that same
identity. The existing generic service rule reports a telemetry scrape failure
and does not claim the application is down. Both endpoint rules use the
existing alert enablement, canary, ownership, and Discord route; disabling the
source, alerts, or activating the canary removes the rules through the existing
`deleteRules` cleanup. A rendered rule and source-level PromQL evaluation do not
prove Grafana readback, live firing/recovery, endpoint behavior, or notification
delivery. The `agent-cloud-conformance` silence duration remains private and
must follow its verified schedule; no default cadence is inferred here.

When production alerts or the reviewed-target gate turns off, Grafana's generated
file keeps every validated previously owned target UID as a paused `vector(0)`
rule with generic labels and no route. The next deploy or baseline restoration
reads the prior provisioning file before writes and accepts ownership only when
the rule matches the expected-target schema, folder, and group. Re-enabling uses
the current reviewed declaration; every prior UID must either return or be named
for explicit retirement. A malformed prior file, unowned live expected-target
UID, or drifted live rule refuses before placement or restart. Unrelated rules
are never retired by this transition. Check mode validates local declarations
but skips rendering and live verification.

For retirement, remove that target from the active list and add only its exact
`o11y_missing_<stable-suffix>` UID to
`o11y_expected_metrics_targets_retired_uids`. The preflight requires that UID in
the validated prior ownership record. It renders a generic paused `vector(0)`
tombstone with no target labels or route. The tombstone remains through gate-off,
canary restoration, and retries; the retired UID cannot be reused. No live rule
is deleted by omission, and unrelated rules are never touched.

The Dev-bound `Survey o11y Expected Metrics Targets (Dev)` receipt compares
the reviewed identities with every active Prometheus target, including
unhealthy targets. It reports fixed status/reason values and bounded expected,
active, matched, missing, unexpected, and unhealthy counts. Missing or
unreviewed declarations and check mode are unverified; raw labels, selectors,
URLs, API responses, inventory values, and exceptions stay protected. A
coverage match does not replace the separate scrape baseline, loaded-limit,
candidate, alert-input, or live Grafana rule-readback receipts.

Before production rollout, review the private declaration and rollout flag,
run focused source validation, merge through the normal branch workflow, then
use the reviewed Dev-bound Semaphore deploy and coverage survey. Require exact
coverage with no missing, duplicate, or unexpected identities; resolve unhealthy
targets separately; and confirm the provisioned rule UID and its evaluation
after deployment. A config digest change may recreate the receiver Compose
project. Use only the non-destructive Deploy o11y workflow; do not use a clean
deploy or remove telemetry volumes for this change.

The reviewed Dev-bound read-only target survey, task 5221, observed 11 healthy
active targets across nine public categories. Four loss counters had current
zero samples, while two optional error-only counters had no sample in the
five-minute lookback. Missing optional counters are not evidence of telemetry
loss. This receipt predates the expected-target coverage implementation and is
not live validation of that new survey or of production per-target rules.

## Inference dashboards and alerts

Three provisioned dashboards cover the DGX Spark pair: `inference-latency-capacity`
(first-token, end-to-end, inter-token, queue, prefill and decode latency; running and
waiting requests; KV-cache use; preemptions; token throughput), `inference-fleet-health`
(scrape health, memory headroom against the memory guard's thresholds, CPU, load, root
filesystem and the vLLM journal from Loki, plus the "Inference probe serving" panel: the
synthetic probe's result per model, 0 shown as "not serving" and 1 as "serving", which can
be red while every scrape panel is green; the probe drill below asserts against it; the
panel has data only where `o11y_inference_probe_enabled` is true and the probe has taken
its first sample, so a whole-dashboard `Verify o11y Dashboard Data` of `inference-fleet-health`
needs the probe on, or `expected_empty_panels=["Inference probe serving"]`), and `inference-placement-comparison`
(the same signals against an earlier window, with a link to the dgx-spark `results/`
run manifests). Each has a `model_alias` variable. vLLM labels its series with
`model_name`, which carries the served model name, so the variable filters on that
label; Loki streams carry the same value as `model_alias`.

Every `vllm:` name the dashboards and alert rules use must appear in
`platform/tests/fixtures/vllm-metric-names-506e66caa3ef.txt`, a vendored copy of the
list dgx-spark recorded from the running image. Every `node_` name must appear in
`platform/tests/fixtures/node-exporter-metric-names-v1.12.1.txt`. The o11y BATS suite
enforces both. When dgx-spark re-pins the vLLM image and records a new list, replace the
fixture and fix any panel that names a metric the new list no longer has.

The alert template adds the DGX rules only when `dgx_spark_scrape_enabled` is true, and
the synthetic probe rules only when `o11y_inference_probe_enabled` is true, so local
renders never carry rules without a producer. For each flag that is false the template
lists its rules under `deleteRules` instead: Grafana keeps a provisioned rule whose group
leaves the file, so turning a flag off would otherwise leave the rules live and routed.

- `inference-failing`: requests are waiting while vLLM has generated no tokens for five
  minutes (`inference_queue_stalled`, DGX scrape). Health can still answer while this
  fires. `inference_queue_depth_high` is a warning (10 minutes) when more requests are
  waiting than `o11y_inference_queue_waiting_warn` (default 6: twice the 7-day peak of 3 in
  the production baseline, task 5349; an override replaces it and the alert text follows).
  With the probe on, two more rules read the probe's samples from the
  `receiver-host` job, per `model_name`: `inference_probe_failing` when
  `inference_probe_success` stays 0 for five minutes, and `inference_probe_stale` when the
  newest `inference_probe_last_run_timestamp_seconds` is more than 15 minutes old, or no
  sample exists at all. The second rule matters because a stopped timer leaves the last
  success value in place, and the first rule alone would read that as healthy.
  `inference_probe_failing` stays quiet during a planned hold (below).
- `telemetry-missing`: any DGX Spark scrape target (`up{cluster="dgx-spark"}`) is down,
  or `vllm:num_requests_running` has been absent from the vLLM job, for five minutes
  (`inference_target_down`, `inference_vllm_metrics_absent`). Without these, a quiet
  inference board can mean no data rather than no problem. During a planned hold the
  vLLM target of `inference_target_down` and `inference_vllm_metrics_absent` stay quiet;
  a down node or GPU target still alerts.
- `inference-recovery`: one rule, `inference_vllm_not_recovered`, read from the vLLM
  lifecycle journal in Loki (`service="vllm"`, the lifecycle node, unit
  `vllm-lifecycle.service`). It fires at once (`for: 0s`) when the lifecycle logs
  `OPERATOR_REQUIRED`, when it has logged only `WAITING_PEER` for the waiting-peer window,
  or when it was logging at the start of the recovery window and has logged no `SERVING`
  or `DEGRADED` state and no `maintenance_owned` hold since. A lifecycle that logs nothing
  gives no data and stays quiet; the scrape rules above report vLLM down.

**Planned hold.** The three held rules (`inference_probe_failing`, the vLLM target of
`inference_target_down`, `inference_vllm_metrics_absent`) and `inference_vllm_not_recovered`
stay quiet while the lifecycle is in a planned hold: in the last 2 minutes it logged an
`INHIBITED` line with reason `maintenance_owned`, or at least 4 `UNKNOWN` lines with reason
`busy`. The daemon logs `busy` on each 20-second tick while an operator command holds its
lock, which a `prepare` can do for hours. The heavy inference check takes the same lock in
three short sections, so up to 3 `busy` lines in 2 minutes are not a hold. Known limit: a
lifecycle command that hangs while holding the lock keeps these rules quiet; the `busy`
clause goes once dgx-spark item DGXSPARK-170 reports the held operation (Plane AC-1585). The
held rules also depend on Loki: if Loki fails they enter their error state, which
`o11y_alert_evaluations_failing` reports.

Three inventory variables set the recovery rule:

| Variable | Default | Effect |
|---|---|---|
| `o11y_dgx_spark_lifecycle_node` | `dgx_spark_head_name` | The `node` label of the lifecycle journal in Loki |
| `o11y_dgx_spark_recovery_minutes` | `45` | Minutes without a serving state before the rule fires; a whole number above 2 |
| `o11y_dgx_spark_waiting_peer_minutes` | `10` | Minutes of `WAITING_PEER` only before the rule fires; a whole number above 2 |
- `memory-thermal`: a node's `MemAvailable` stays under the memory guard's stall line
  (512 MiB) or its `MemFree` stays under the guard's floor (1 GiB) for five minutes. The
  guard kills the serving container well inside that time, so the alert means the guard
  did not recover the node. Override the lines with `o11y_dgx_spark_memavailable_stall_bytes`
  and `o11y_dgx_spark_memfree_floor_bytes` if dgx-spark changes them. Thermal rules wait for
  the GPU exporter, which is not scraped yet.
- `benchmark-gate`: one placeholder rule that evaluates a constant and stays paused until
  the dgx-spark benchmark manifest writer publishes a metric.
- `kv-pool-trial`: a temporary warning, `inference_kv_pool_trial_stop_line`, for the
  dgx-spark 8 GiB KV pool trial. It fires when the stop line is reached: a vLLM preemption,
  a KV pool peak of 0.90 or more, or a prefix-cache hit ratio under 0.75 on a day with at
  least 1 million prompt tokens. The rule is evaluated every five minutes over a one-day
  window and holds for 15 minutes. The group is removed when the trial ends, by a PR that
  deletes the group and lists its uid under `deleteRules` unconditionally.

Every rule except `inference_vllm_not_recovered` holds for at least five minutes, and every
rule routes to the existing `agent-cloud-ops` Discord contact point. Their uids start with `inference_`. The deploy readback covers
them: it requires Grafana's live rules in the provisioned folders and groups to equal the
rendered file, whatever the uid ("Require the live rule set to equal the provisioned
rules" in `deploy-o11y.yml`). The drills check only the `o11y_` rules, so they do not
cover these yet.

## Synthetic inference probe

`/health` answering means the host is reachable. It does not mean the model is serving.
The probe sends one short chat completion every five minutes and records the result as
metrics. It sets `reasoning_effort: none` and `max_tokens: 16`. By default it uses the
public inference hostname, so it goes through Cloudflare, Caddy and the gateway, the same
path a client uses. With a gateway client identity (below) it goes straight to the
gateway's mutual-TLS listener instead, which is how production runs it until the public
route points at the gateway. This is task 3.3 of `inference-telemetry-production`.

The probe is off unless private inventory sets `o11y_inference_probe_enabled: true`.
With the flag off, `Deploy o11y` reads the same secrets and renders the same files and
node_exporter command it did before the probe existed. It also needs no sudo for the
probe. `platform/tests/test_inference_probe.py` checks both.

To enable it, set these on the o11y host in site-config:

- `o11y_inference_probe_url`: the public base URL, `https://<host>/v1`. The hostname is
  site-specific, so it is never committed here.
- `o11y_inference_probe_model`: a model name the endpoint serves.
- `o11y_inference_probe_key_field`: the OpenBao field that holds the probe's API key,
  under `secret/services/<o11y_inference_probe_key_service>`. The service defaults to
  `agentgateway`. Give the probe its own gateway identity: add a name to `agw_clients`
  on the gateway host, deploy agentgateway (it mints `client_<name>` once), then set this
  field to `client_<name>`. The probe's traffic can then be identified on the gateway
  dashboards and revoked on its own. The key is read through `_shared_reads`; it is never
  copied into `secret/services/o11y`.
- `o11y_inference_probe_timeout_seconds` (optional): the latency budget, 1 to 120,
  default 30. A request that takes longer than this counts as a failure.

What an enabled deploy installs:

- **Key file.** `probe/inference-probe.env`, mode 0600 and gitignored, holding the URL,
  model, key and budget. It is a separate file from `.env` because Grafana loads `.env` as
  its `env_file`, and the inference key does not belong in Grafana's environment.
- **Units.** `/etc/systemd/system/inference-probe.service` is a oneshot that runs as the
  deploy user. It has `ProtectSystem=strict` and can write only
  `/var/lib/node_exporter/textfile`. `inference-probe.timer` runs it at `OnCalendar=*:0/5`.
  The key reaches curl as a config line on stdin, so it never appears in an argument list
  or the journal.
- **node_exporter overlay.** Production deploys always apply
  `capacity/compose.textfile.yml`, whether or not the inference probe is enabled.
  Local mode skips the capacity sampler and applies this overlay only when the
  optional inference probe is enabled. The host directory is already visible through
  the read-only `/:/host` mount. The existing `receiver-host` scrape job collects the
  metrics, so no new scrape job or published port is needed.
- **Metrics.** Three gauges, each labelled `model_name`:
  - `inference_probe_success`: 1 only for HTTP 200 carrying a completion within the
    budget, otherwise 0.
  - `inference_probe_latency_seconds`: curl's total request time.
  - `inference_probe_last_run_timestamp_seconds`

  The script writes a temporary file in the same directory and renames it into place, so
  node_exporter never reads a partial file. A failed inference is recorded as a sample;
  it is not a failed unit.

The deploy then checks the result. The timer must be active. The deploy records the
host time, takes one sample immediately, and requires all three series in Prometheus
with the configured `model_name` and a last-run timestamp no older than that sample's
start, so a stale series or another model's series does not pass. Under `--check` the
unit files are only simulated, so activation and this check are skipped. The deploy does
not fail when inference itself is failing. That case is alerted by
`inference_probe_failing` (success 0 for five minutes) and `inference_probe_stale` (no
sample for fifteen minutes), both rendered only when `o11y_inference_probe_enabled` is
true (see "Inference dashboards and alerts"). Neither is proven at runtime until the
task 3.5 probe drill.

Setting the flag back to false removes each artefact an earlier enable left, checked one
by one: the timer (stopped and disabled first), the service unit, the last metrics file
and the key file. An interrupted install or removal is therefore still cleaned up.
Privileged steps run only for an artefact that exists, so a host that never ran the
probe needs no sudo.

### Gateway client identity

Until the public inference route points at the gateway (gateway task 4.3), a gateway
key sent through the public hostname reaches vLLM, which does not accept it. The probe
can instead go straight to the gateway's mutual-TLS listener as a gateway client
identity. Set `o11y_inference_probe_client_leaf` on the o11y host to the name of an
internal-CA client leaf declared for it. Unset, the probe stays on the public path and
nothing below runs.

The probe then presents that leaf, verifies the gateway's server leaf against the
internal CA bundle, and names the gateway by its server leaf's SAN. The paths reach curl
as arguments (they are not secrets); the key still travels on stdin only. Before
anything is placed, the deploy refuses the declaration unless all of these hold:

- exactly one `agentgateway_svc` host, with `agw_listener_tls` on and the leaf in its
  `agw_client_cert_allowlist`. The gateway admits a client leaf by its SANs only through
  that list (`agentgateway/deployment/templates/config.yaml.j2`); a leaf outside it gets
  403 even with a valid key.
- one `internal_leaves` entry of that name: profile `client`, host this o11y host, reload
  `none`.
- `o11y_inference_probe_key_field` is `client_<leaf name>`, read from `agentgateway`,
  and the leaf name is in the gateway's `agw_clients`. The key is the leaf's own
  identity. Another client's key would put the probe's traffic on that client's
  budget and dashboards, so it is refused even when that client is enrolled.
- `o11y_inference_probe_url` is exactly `https://<gateway server name>:<agw_port>/v1`, and
  this host declares `agw_verify_base_url` as the same URL without `/v1`. The daily
  `Renew Internal Certs (Dev)` proves a per-call client leaf off the gateway host through
  that variable and refuses the whole run for a leaf it cannot prove, so the probe and the
  renewal proof must use one path.
- one `step_ca_svc` host, and the gateway published on a non-loopback IPv4 address (its
  `agw_bind`, or its `ansible_host` when it binds every interface), with every octet
  0-255. The shared resolution step refuses a malformed name or address too, before it
  writes the hosts line.
- the leaf has been issued: `current/cert.pem` and `current/key.pem` exist, and the key is
  mode 0600 and owned by the deploy user, which the probe unit runs as.

An enabled deploy then places two host inputs that the renewal proof also reads:

- **Trust bundle.** The CA's root and intermediate, written to
  `<leaf dir>/../step-ca-bundle.crt` by `tasks/distribute-ca-root.yml`.
- **Gateway name.** The server leaf's name is mapped to the gateway's address by the
  shared resolution step, `tasks/agw-probe-resolution.yml`. This is the interim marked
  `/etc/hosts` line, or the internal zone once this host declares
  `agw_internal_dns_authoritative`. The interim line is also written to cloud-init's hosts
  template when the host has one, so it survives a reboot (`docs/LESSONS.md` L-083).

The env file gains `INFERENCE_PROBE_CACERT`, `INFERENCE_PROBE_CLIENT_CERT` and
`INFERENCE_PROBE_CLIENT_KEY`. The script requires all three or none, and records a failed
sample naming only the variable for a path that is not an absolute, readable file. When
the probe is disabled, neither host input is removed: the declared leaf must stay
provable until it is removed with `Issue Internal Leaf (Dev)`, action `remove`, and then
its declaration dropped.

Rollout order, as first run in production on 2026-10-05: site-config declarations
(leaf, allowlist, `agw_clients` entry, the gateway's firewall rule for the o11y host,
the o11y probe variables) and an inventory sync; `Deploy step-ca (Dev)` (the CA signs
only declared SANs); `Deploy agentgateway (Dev)` (allowlist rule, `client_<name>`
minted); `Apply Firewall (Dev)` on the gateway; `Issue Internal Leaf (Dev)` with
`target_service=o11y_svc`; `Deploy o11y (Dev)`; then `Renew Internal Certs (Dev)`,
which must classify the leaf as a probe client. Leaf directories under this deployment's `certs/` are
gitignored.

Caveats:

- **Rollback.** On the public path, a `direct`-mode rollback (`rollback-inference-route.yml`)
  points the route at vLLM, which does not accept gateway keys, so the probe records
  failures. To keep it green, point `o11y_inference_probe_key_field` at the published
  `direct_<name>` field until the route is restored. The gateway client-identity path does
  not use the route: that mode moves only Caddy and leaves the gateway running, so the
  probe keeps its `client_<name>` key (and a `direct_` field is refused there).
- **Local canary.** The local-only `Drill o11y Alert Canary` restarts the stack through
  `deploy.sh` without the textfile overlay. In local mode the capacity timer is not
  installed; the overlay is applied by `deploy-o11y.yml` only when the optional
  inference probe is enabled.
- **Runtime evidence and gaps.** The first enabled production deploy (2026-10-05, Deploy
  o11y (Dev) task 2967) ran the gateway client-identity path: its forced sample read back
  success 1 for the configured model, so the served model accepts `reasoning_effort: none`
  through the gateway. Still unproven: a renewal run that re-issues the probe's leaf and
  proves it from the o11y host (task 2969 was a dry run, with the leaf outside its renewal
  window), and the public path, including the o11y host's egress to the public hostname,
  which the probe does not use until the route points at the gateway (gateway task 4.3).

## Scheduled jobs and internal CA expiry

Two Loki-backed groups render in every environment (change `production-internal-ca`,
task 6.4, design decision 10). Their uids start with `o11y_`, so the deploy readback and
the drills require them active whenever alerts are enabled; like the other `o11y_` rules
they pause while the canary runs.

- `scheduled-jobs`: one rule, "Scheduled job silent", over the declared list
  `o11y_scheduled_jobs` (each entry `job` and `max_silence_hours`). It fires, per job,
  when that job has pushed no successful result line within its silence. The template
  default declares `renew-internal-certs` at 36 hours; an inventory value replaces the
  whole list, so keep that entry when adding a job. An empty list removes the rule
  through `deleteRules`. It is one rule rather than one per job so that removing a job
  rewrites an expression instead of leaving a provisioned rule behind. A job declared
  here fires as soon as alerts are active and the job has not run, so declare it in the
  same rollout that schedules it, or set the list in an environment that does not run it.
- `internal-ca`: a leaf with fewer than seven days left (critical) and the intermediate
  with fewer than ninety (warning).

Every line goes through `platform/playbooks/tasks/push-loki-lines.yml`. The rules select
on these stream labels; anything else belongs in the line body, never in a label:

| Line | Stream labels | Body (JSON) |
|---|---|---|
| Scheduled-job result, one per run, pushed last | `job`=`<declared job>`, `kind`=`run`, `status`=`success` or `failure` | free-form run summary |
| Leaf expiry, one per declared leaf per run | `job`=`renew-internal-certs`, `kind`=`cert`, `role`=`leaf`, `host`=`<consumer inventory host>`, `leaf`=`<declared leaf name>` | `not_after` (epoch seconds), `remaining_seconds` (integer, at push time), optional `serial` |
| Intermediate expiry, one per run | `job`=`renew-internal-certs`, `kind`=`cert`, `role`=`intermediate`, `host`=`<CA inventory host>`, `leaf`=`intermediate` | as for a leaf |

`status` is `success` only when the whole run passed, including every leaf's proof. Only
a `success` line resets the silence: a failing renewal stops publishing expiry lines, and
an expiry series that stops reads as no data, which the expiry rules treat as OK. The
expiry rules read the newest `remaining_seconds` within two days, so the value can be one
run interval stale, and the two-day window outlasts the 36-hour silence, so a stopped run
raises the silent alert before its expiry series disappears.

## Grafana SMTP and the alert email receiver (AC-1128)

Grafana sends its alert email with the platform's SMTP settings (plan 29). The inventory
names the host, port, login and sender: `smtp_host`, `smtp_port`, `smtp_username`,
`smtp_from_address` and `smtp_starttls`. The receiver's address is `o11y_alert_email`. The
token is `grafana_smtp_token` in OpenBao `secret/services/smtp`, and this deploy only reads
it.

**Mail on** means `smtp_host` is set to a non-blank value. This is the same gate that
`tasks/assert-smtp-settings.yml` uses. While mail is on, `env.j2` renders six lines:
`GF_SMTP_ENABLED=true`, `GF_SMTP_HOST` (the host and port), `GF_SMTP_USER`,
`GF_SMTP_PASSWORD` (the token), `GF_SMTP_FROM_ADDRESS` and `GF_SMTP_STARTTLS_POLICY`. The
policy is `MandatoryStartTLS`, or `NoStartTLS` when `smtp_starttls` is false.
With `NoStartTLS`, which the guard allows only on a local-dev inventory, `GF_SMTP_USER` and
`GF_SMTP_PASSWORD` are left out. Grafana 11.4.0 refuses to send a login over an unencrypted
connection ("failed to send email: unencrypted connection"), so it sends without one; the
local Mailpit accepts that. The block does
not depend on `o11y_alerts_enabled`. Phase 1 reads `grafana_smtp_token` through
`_shared_reads` only while mail is on, so a mail-off deploy never reads the token.

**The contact file.** `templates/alert-contact.yml.j2` is the one definition of which
receivers exist. It renders each known uid on its own gate and lists every other known
uid in `deleteContactPoints`:

| Uid | Rendered when | Otherwise |
|---|---|---|
| `o11y_ops_discord` | `o11y_alerts_enabled` is true | deleted |
| `o11y_ops_email` (type `email`, `addresses` = `o11y_alert_email`) | alerts on, mail on, `o11y_alert_email` non-blank, and not the drill canary (`o11y_canary_preserve_env`) | deleted |

Grafana expands `$NAME` references in provisioned receiver settings, so the template writes each `$` of `o11y_alert_email` as `$$`, Grafana's literal dollar.

The canary flag is read first in the email gate, so the canary and the baseline restore
render this file without evaluating a mail variable. Each known uid sits in exactly one of
the two lists. Grafana 11.4.0 behaves as follows, as measured on throwaway containers: a
receiver dropped from `contactPoints` survives a reload, so the `deleteContactPoints` entry
is what removes it, and deleting an absent uid is accepted.

**Verify.** The deploy's verify block reads `contact.yml` back. The rendered and deleted
uids must together be exactly `o11y_ops_discord` and `o11y_ops_email`, each once. Each
rendered uid must be live exactly once in Grafana, and each deleted uid must be live
nowhere. The match is exact, so `o11y_ops_email2` does not count as the email receiver.
The live contact points are read in a `no_log` task; the asserts read only the uid lists.

**Local test send.** On a local-dev inventory, with mail on and not a dry run, the deploy
sends one test mail through Grafana's test-receivers API. The recipient is
`o11y-verify@<zone>` and the subject is a per-run marker. The mail goes to the local Mailpit
catcher on `mailpit:1025`. Each receiver must report `ok`, and `tasks/assert-mail-captured.yml`
must then find the marker in the catcher's API at `http://mailpit:8025`. Production sends
nothing in this step. Grafana's test API answers HTTP 200 when every receiver delivers and
207 with `status: failed` when one does not. The request uses `curl -fsS`, so a 4xx or 5xx
fails the step, and a 207 is decided by the `status` values in its body.

**Inventories.** The local-dev inventory sets `smtp_host` (to `mailpit`) and `o11y_alert_email`
(to a `.test` address), so a local deploy renders the `GF_SMTP_*` lines and sends the test mail.
It leaves `o11y_alerts_enabled` off, so a local deploy deletes the email receiver as it deletes
the Discord one. The production inventory leaves the five SMTP names and `o11y_alert_email`
commented out. No inventory in this repository turns mail on. The first instance turns it on in
site-config (`plan/development/29-platform-mail.md`, "Production rollout (2026-12-13)"). A production deploy with `smtp_host` unset renders no SMTP line, reads no SMTP
token, and deletes the email receiver.

## Local alert-delivery canary

After `Seed o11y Alert Webhook (Dev)` stores the approved webhook in OpenBao,
launch `Drill o11y Alert Canary (Dev)` through Semaphore with the exact pushed
`dev` SHA. It requires the local paused baseline, renders an active rule only
for its unique disposable probe, proves rule firing and a newer Discord message
from that webhook, and restores the paused rules and removes the contact point
in an Ansible `always` path. Discord history access and credentials are
checked before activation. A failed receipt is not a passed drill.

If the controller is interrupted before cleanup, run `Restore o11y Alert
Baseline (Dev)` with the reviewed `dev` SHA. It renders paused rules and
contact-point removal from code, removes the webhook line from the existing
`.env`, and verifies the live paused state. It can restore alerts while
OpenBao is unavailable. Persistent alert enablement is a separate reviewed
inventory rollout after a successful canary receipt.

## Query errors keep the last state

Alert rules set `execErrState: KeepLast`. When a rule's query errors or runs past
Grafana's 30s evaluation timeout, the rule keeps the state it had before the error
instead of moving to `Alerting` and paging as a datasource error. The 2026-11-04
review found that I/O-wait spikes on the receiver host pushed rule evaluations past
that timeout, and under the earlier `Alerting` setting every rule paged together for
those transient timeouts. Most of the Discord firing notifications in that review
came from them.

A sustained failure still pages once. The `alerting-health` group's rule
`o11y_alert_evaluations_failing` fires when rule evaluations have failed more than
five times in a five-minute window, and that holds for fifteen minutes, so only a stall
that keeps failing for about fifteen minutes pages; a short spike does not. A 14-day
backtest against production (2026-10-21 to 2026-11-04) gave 4 such episodes; counting
failures over fifteen minutes instead of five would have paged 17 times. It keeps
`execErrState: Alerting`, so a prolonged disruption is reported by one alert rather
than by every rule. Rules whose queries are still failing hold their last state while
it fires; check the receiver host's I/O wait and Prometheus health.

The same group's `o11y_grafana_db_check_failing` warns when Grafana's own database check
(`/api/health` answering 503) fails more than four times in an hour and that holds for
fifteen minutes. The external liveness watcher retries each probe before it pages, so this
rule is what still reports Grafana's store failing in short bursts. Backtested on the 14
days before the SQLite fix was deployed (merged 2026-11-07, deployed 2026-11-08; window 2026-10-25 to 2026-11-08), it would have fired twice,
on 2026-10-30 and 2026-11-07; a threshold of more than three would have fired seven times.

Order matters. Run `Deploy o11y (Dev)` with this change before any alert drill or recover
template. `Drill o11y Active Alert Delivery (Dev)` and `Recover o11y Active Alert Drill (Dev)`
validate the live rules against the KeepLast contracts and refuse `live_target_drift` until a
deploy has re-provisioned them. `Restore o11y Alert Baseline (Dev)` accepts either state, and so
does the transition check at deploy, so a deploy interrupted between writing the file and
Grafana's reload can simply be rerun. Main-bound o11y templates cannot apply this change until
the `dev` to `main` promotion.

A full Grafana or Prometheus outage is covered by the external liveness watcher
(`Check o11y Liveness (Dev)`, `platform/playbooks/check-o11y-liveness.yml`), which runs
from the Semaphore host and does not depend on Grafana's rule evaluation. Each probe is
retried twice, `o11y_watch_retry_delay` seconds apart (default 10), before it counts, so a
page means about 20 s of failure rather than one lost request. Only a datasource health
400, Prometheus's own unhealthy verdict, is reported as `prometheus datasource unhealthy`.
A 500 is reported as `grafana datasource health errored`: Grafana itself errored (loading
the datasource, building the plugin context, the plugin call, or parsing its details), and
`grafana_plugin_request_total{endpoint="checkHealth"}` shows only whether the plugin call
failed. A 401 or 403 is reported as `watcher token rejected by Grafana`. Any other status,
such as a 502 from the edge while Grafana is down, is reported as
`grafana datasource health probe failed`. The 500 and probe-failure messages name the datasource uid, so a mistyped
`o11y_watch_prometheus_uid` (Grafana answers it with 500 too) is visible in the message.

Grafana's store is SQLite, and its defaults (`wal=false`, `query_retries=0`) fail a read
that meets a writer's lock. Lock contention is the suspected cause, not log-confirmed:
Grafana's logs reach Loki only since the journal collector added it on 2026-11-08 (after
the fix), and Grafana logs `Database locked, sleeping then retrying` whenever a lock retry
fires. What was observed: from 2026-10-24 to 2026-11-07 Grafana's own metrics recorded
`/api/health` 503 (database check) in 26 separate hours and datasource health 500 in at least 4, with
zero Prometheus plugin `checkHealth` errors, which rules out a failed plugin call but not the
other 500 paths; the watcher, then unretried, paged on any single 500. `compose.yml` sets
`GF_DATABASE_WAL=true` and `GF_DATABASE_QUERY_RETRIES=10` (10 attempts, waits doubling from
10 ms to the 1 s cap, about 3.3 s in all, per Grafana's `pkg/util/retryer`). To judge the fix, compare
`sum by (handler, status_code) (increase(grafana_http_request_duration_seconds_count{status_code=~"5.."}[7d]))`
for a week after the deploy against that baseline. A drop is consistent with the suspected
cause, not proof of it; Grafana's error log would confirm it.

Rolling the setting back does not take the database out of WAL mode. SQLite stores WAL
mode in the database file and reopens it in WAL ("Persistence of WAL mode",
<https://www.sqlite.org/wal.html>), and Grafana 11.4 adds `_journal_mode=WAL` to its
connection only when `wal` is true (`pkg/services/sqlstore/database_config.go`), never
the reverse. A WAL-mode file with `wal=false` keeps working. Returning to the rollback
journal means running `PRAGMA journal_mode=DELETE;` on `grafana.db` in the `grafana-data`
volume with Grafana stopped; no playbook does that yet, so write one before it is needed.

If the 503s persist, the next step is an
external Postgres for Grafana.

## Production alert-delivery drill

When production alerts are already enabled, use `Drill o11y Active Alert
Delivery (Dev)` with the reviewed Dev controller SHA and the exact current
deployed receiver SHA. It checks that the
service-down rule and all o11y rules are active, the Discord contact exists
once, and the bot can read channel history before it adds a uniquely labeled
failed scrape. The shared probe waits for the named `up=0`, Grafana firing, and
a newer matching Discord message. Its `always` path removes only the generated
scrape file, reloads Prometheus, and verifies the active rules and contact are
still present.

If the controller stops before that verification, normal receiver deploys
refuse the `.o11y-active-alert-drill` marker. Run
`Recover o11y Active Alert Drill (Dev)` with the same two reviewed SHAs. Recovery is
safe to repeat and clears the marker only after Prometheus no longer has the
drill job and the active alert/contact state is read back. It does not remove
stored metrics, logs, or traces. This recovery is separate from the paused
canary's `Restore o11y Alert Baseline (Dev)` workflow.

## Endpoint availability drill

`Drill o11y Endpoint Availability (Dev)` proves that an endpoint availability rule fires to
Discord for one reviewed availability target. The survey's `availability_drill_mode` picks the
fault. `fail` (the default) sets that target's only expected status code to 599, which the
target never returns, so its health probe fails and `o11y_endpoint_probe_failed` must fire.
`absent` removes that target's probe from the projection, so no `probe_success` series
exists and `o11y_endpoint_probe_missing` must fire; see [Absent mode](#absent-mode). A second
deploy then restores the normal projection. The drill sends a real Discord alert, so tell the
operator before it runs.

The drill cannot run until availability is enabled and reviewed in production. The census
refuses it unless `o11y_availability_probes_enabled` and `o11y_availability_probes_reviewed`
are both set. Tasks 2.3c.1 to 2.3c.3 in
`plan/development/openspec/changes/estate-wide-observability-instrumentation/tasks.md` must be
complete first.

The survey takes the reviewed Dev commit (`expected_repository_sha`), the branch both
deploys clone (`service_branch`, default `dev`), `availability_drill_target_id`, which
must name one selected availability target of this receiver, and `availability_drill_mode`,
which must be `fail` or `absent` (default `fail`). The drill refuses a
check-mode run, a local-mode run, a run with alerts disabled, and a run with no declared
Discord channel.

Before it claims anything, the play checks that the controller checkout is at the reviewed
commit with no uncommitted files. It refuses to start while the paused-canary markers
(`config/scrape.d/o11y-prod-canary.yml` and `config/.o11y-alert-canary-active`) or an
active alert drill's markers (`config/.o11y-active-alert-drill` and
`config/scrape.d/o11y-prod-alert-drill.yml`) exist in the receiver's deploy directory, or
while an earlier endpoint drill marker exists. It also requires the rule to exist and be
unpaused, the Grafana contact point `o11y_ops_discord` to exist exactly once, and the Discord
credentials to be usable: the bot token must be present, the stored alert webhook must be a
Discord webhook URL, and the channel's message history must be readable. The census then
requires the named target to be one selected availability target of this receiver. The target's
health probe must read 1 and its endpoint alert must not be firing or pending now. Every
drill-specific refusal (target, availability, markers, rule, contact, Discord, current target
health and alert) happens before the marker is claimed, so a refused run leaves nothing to recover.

Only then does the play create the marker, an empty directory named `.o11y-endpoint-drill`
in the parent of the monorepo checkout on the receiver. It sits outside the checkout, so
placing the monorepo never touches it. The drilled deploy imports `deploy-o11y.yml` with the
internal input `_o11y_availability_drill`, which names the target and either status code 599
(fail) or the mode `absent`. In fail mode the census replaces only that target's expected
status codes in the projection it prepares. In absent mode it moves that one target out of
`targets` into `alert_only_targets`, so the target gets no blackbox module and no Alloy
component, while its alert rules still cover it. The census refuses an absent drill that
would leave no other probed target, or that would drop the only internal-CA target.

The shared alert probe (`tasks/o11y-alert-probe.yml`) then waits for three things, in order.
In fail mode, the `probe_success` series for the target reads 0; in absent mode the series is
gone. Grafana reports the rule's alert as firing for the target. A Discord message newer than
the last one seen before the probe names the drill's delivery marker and carries a
` - instance = <target_id>` line. Each wait has a fixed retry budget in
`tasks/o11y-alert-probe.yml`; the firing wait's budget is larger in absent mode (see below).
The waits run inside a block with a rescue. A pass
records the outcome `passed`. A failure records `failed` and does not stop the run, so the
restore still runs.

The second import of `deploy-o11y.yml`, without the drill input, restores the normal
projection. If either deploy fails, the run stops there and the marker stays.

The final play waits for one fresh `probe_success` series for the target to read 1, and for
Grafana to stop reporting the rule as firing for the target. If either proof fails, the run
says the marker stays and fails. Otherwise it removes the marker with `rmdir`, prints the
census command only when the outcome is `passed`, and fails unless the outcome is `passed`.
The marker is removed before that last check. A run whose restored projection is proven but
whose Discord proof failed therefore clears the marker and still fails.

A passed drill still needs its census, because the drill does not launch the strict health
receipt or the census. From a workstation, the operator runs:

```bash
python3 scripts/o11y-coverage-refresh.py --url <semaphore-https-origin> \
  --reviewed-dev-sha <reviewed-sha> --target-signal <target_id>:health < <token-file>
```

The script reads the Semaphore token from standard input, so the command ends with a
redirect from a token file. It requires the local checkout to be
on `dev` at the reviewed commit with no uncommitted files, and it refuses unless
`receipt_bindings[<target_id>][health]` is declared in the `estate_coverage_inventory` that
the Semaphore inventory holds. Task 2.3c.1 covers that declaration. Each binding carries the id of the
`Verify o11y Target Receipt` template and a positive `observation_window_seconds`, and
`task_id` is optional.

A run that stops after the marker is claimed leaves `.o11y-endpoint-drill` in place, and the
next drill refuses to start. Run `Recover o11y Endpoint Drill (Dev)` with the reviewed commit.
It needs a clean reviewed checkout and a real production run with alerts still enabled. It
runs a normal `deploy-o11y.yml` import, then removes the marker. It does not check endpoint
health, so a target that is really down can still be recovered. A normal deploy does not
refuse on this marker, because a deploy is the recovery path. Other Deploy o11y refusals, and a
dev move during the drill, can stop the drilled or the restoring deploy after the marker is
claimed; Recover o11y Endpoint Drill (Dev) is the path back.

### Absent mode

With `availability_drill_mode` set to `absent`, the drill proves the missing-data rule
`o11y_endpoint_probe_missing` instead of `o11y_endpoint_probe_failed`. The rule takes
`absent_over_time` of the target's `probe_success` series over the target's declared
`freshness_seconds`, and it is suppressed while the target's own scrape is down (`up == 0`).
So the alert cannot fire until the probe series has been silent for the whole freshness
window, and its two-minute `for:` window must then hold. The firing wait allows
`freshness_seconds + 240` seconds, polled every 10 seconds: the freshness window, the `for:`
window, and a two-minute margin. For example, a declared freshness of 600 seconds gives 84
polls, about 14 minutes. The Discord receipt wait follows the firing wait with its own fixed
budget in `tasks/o11y-alert-probe.yml`.

The readiness wait is `absent_over_time(<the probe selector>[30s]) - 1`. It returns nothing
while the probe series is present and one series with value 0, carrying the probe's labels,
once the series has stopped. The pre-claim health check still requires the probe to read 1,
so the drill starts from a healthy target in both modes. Recovery is unchanged: the normal
deploy restores the probe, the recovery play waits for one fresh `probe_success` of 1, and it
waits for the missing-data alert to resolve before it clears the marker.

`platform/tests/test_o11y_endpoint_missing_promql.bats` proves the readiness query the
playbook renders by native PromQL evaluation over synthetic series. A mutant without the
`- 1` offset fails as a result mismatch. The census's absent input is covered by
`platform/tests/test_o11y_coverage_census.py`. A live run is still the only proof that
Grafana fires the rule and Discord receives it.

## Fault drills (`o11y Fault Drill (Dev)`)

`platform/playbooks/o11y-fault-drill.yml` induces one bounded fault, proves the alert
path it should trip, restores in an `always:` section and proves the alert cleared. It is
the drill that inference-telemetry-production tasks 2.5, 3.5 and 3.6 name.

| Mode | Fault | Proof | Restore |
|------|-------|-------|---------|
| `exporter` | stop one DGX node exporter's systemd unit | `up{job="dgx-spark-node",node=…} == 0`, then `inference_target_down` (group `telemetry-missing`) firing for that node within 12 min, matched by its `alertname` | unit started; `up == 1`; alert no longer firing |
| `probe` | probe environment points at an unservable model; `inference-probe.service` started at once | `/health` 200 on 24 checks over 12 min (see below for where it is read), `inference_probe_failing` firing for that model, matched by its `alertname`; one contact-point Discord message carrying the `service=vllm` line and, in its Firing section, that `alertname` and model | environment copied back, one good sample taken, alert cleared |
| `grafana` | `o11y-grafana` stopped (≤15 min, `drill_grafana_hold_minutes`) | the liveness watcher's Discord line naming Grafana's own health check (`o11y liveness watcher: grafana /api/health failed`), posted by its scheduled `Check o11y Liveness (Dev)` run | container started; `/api/health` answers |

The probe mode's `/health` is read where it means "the upstream serves while the probe
fails". On the public path it is the probe URL's own `/health`, from the runner. With a
gateway client identity (`o11y_inference_probe_client_leaf`, see "Gateway client
identity") the probe URL names the gateway's mutual-TLS listener, which resolves only on
the o11y host and declares no `/health` route (`config.yaml.j2` routes only the LLM API;
its readiness port binds loopback by default). The drill then reads the gateway upstream's `/health`
(`agw_upstream_base_url` without `/v1`) from the o11y host, and refuses to start without
exactly one gateway declaring that URL.

Every run requires `expected_repository_sha` (clean reviewed controller checkout) and
`confirm_fault_drill` equal to `drill`. `exporter` also refuses unless
`drill_window_confirmed=true` (an agreed dgx-spark window) and `drill_node` is declared in
the private inventory map `o11y_fault_drill_exporters: {<node>: {host: <inventory host>,
unit: <exporter systemd unit>}}`. `exporter` and `probe` refuse a paused rule (alerts must
be enabled). A dry run (`--check`) runs every refusal and read and induces nothing. After an
interrupted run, launch the same mode with `drill_restore_only=true`. A host that becomes unreachable
mid-drill does not skip the restore (the fault section sets `ignore_unreachable`; Ansible
skips `always:` for unreachable hosts); the run then fails naming that recovery. The
probe environment file holds the inference key, so every task touching it sets
`diff: false` and `no_log`. The probe restore requires a success sample for the deployed
model newer than the restore, and the resolved check covers every drill model name.

Exporter mode runs unprivileged. Its stop and restart tasks set `become: false`, so
`systemd_service` runs as the connecting account on the DGX node, and the node's polkit
authorizes that one account for the `start` and `stop` verbs on the exporter unit only.
Those two tasks connect with the exporter host's own per-service key, not Semaphore's
inventory key: the drill reads `secret/services/ssh/<service_name>` (the exporter host's
`service_name`, expected `o11y-fault-drill`) from OpenBao before any fault, refuses the run
if the service name or the key is missing, writes the key to a runner-side 0600 file as the
first step of the fault section and wipes it in `always:` after the restore. Exporter mode
therefore also needs `openbao_addr` and the controller AppRole. The drill sets no
`daemon_reload`, which that rule would refuse. The per-service account
and the polkit rule are installed on the nodes by dgx-spark's `drill-access.yml` (not by
agent-cloud; the nodes are outside its inventory), so the mode needs that applied, the
node declared in the private `o11y_fault_drill_exporters` map and as a host of a group
carrying the account as `ansible_user`, and the agreed dgx-spark window (dgx-spark's only
unattended job there runs daily at 04:30 Eastern, so keep the window clear of 04:15 to
05:00 Eastern). The probe-mode sample tasks keep `become: true`; they run on the o11y host.
Evidence and remaining steps: `plan/development/openspec/changes/inference-telemetry-production/tasks.md`, task 2.5.

Dashboard proof (probe mode): the drill also reads the provisioned `inference-fleet-health`
dashboard's "Inference probe serving" panel from the o11y host, refusing before any fault
unless it is exactly one stat panel on `inference_probe_success` with no dashboard
variables and the mappings 0 "not serving" and 1 "serving". During the fault it evaluates
that panel's own expression (read from the provisioned dashboard file) against Prometheus
and requires the drill model to read 0 (not serving) while `/health` stays 200; after the
restore it requires the deployed model to read 1 again. It does not query Grafana's
rendered panel. The expression comes from the dashboard JSON, never from the playbook, and
only the panel title, the model name and the mapped text are printed. The probe must be
deployed and sampled for the panel to have data (`o11y_inference_probe_enabled`). A `drill_restore_only=true` run
reads no dashboard.

Alert identity: Grafana sets an alert's `alertname` label to its rule's title, so the drill
reads that title back from the provisioned rule (refusing a rule without one before any
fault) and a firing alert counts only when that name and the fault's own labels (node, or
this run's model) both match; another rule firing for the same node or model proves
nothing. The Discord receipt is matched within one message against the mode's
`_drill_receipt` pattern, and the final report names the rule uid, the title read back and
the node or model from data. The post-restore resolved check does not filter by
`alertname`: it fails closed (any alert still firing for the node or a drill model blocks
it), and a `drill_restore_only=true` run never reads the rule, so it has no title to match.

### Fresh-volume render proof (task 3.5)

"Dashboards render from provisioning alone" is proven on throwaway state, never by
wiping the production receiver (operator decision 2026-10-04):

```bash
make local-o11y-render-proof     # = scripts/o11y-render-proof.sh
```

It renders `templates/alerts.yml.j2` with the DGX and probe groups on (paused), starts a
uniquely named Grafana on an anonymous empty volume with the committed provisioning, reads
back every dashboard uid and alert-rule uid over the API, and removes the container and
volume on exit. It shares no port, network or volume with a running stack.

## Trace rollout receipts

Both receiver and gateway deploys use the shared trace gate when tracing is
requested. Private receiver inventory must set
`o11y_trace_rollout_enabled: true`, retain `o11y_alerts_enabled: true`, declare
`agentgateway_metrics_address`, and store the four Semaphore task IDs in
`o11y_metrics_receipt_id`, `o11y_alert_delivery_receipt_id`,
`o11y_retention_receipt_id`, and `o11y_cardinality_receipt_id`. It also needs
explicit `o11y_prom_retention`, `o11y_prom_retention_size`,
`o11y_loki_retention`, `o11y_tempo_retention`, and
`o11y_scrape_sample_limit` values. Keep all receipt IDs and live inventory
values in private `site-config`.

Run `Verify o11y Production Budgets (Dev)` against the current receiver. It reads the live
Prometheus, Loki, Tempo, and Alloy settings plus active Prometheus series, then
prints those budget values, series count, current guest root filesystem capacity,
current memory headroom, and the memory of each o11y container. Record the numeric ID
from its successful Semaphore task record as both receipts after
reviewing the result. The check changes no configuration.
Supply the reviewed Dev controller SHA and current deployed receiver SHA as
separate survey values. This lets the evidence workflow verify the existing
receiver before a gated redeploy, with both revisions recorded in Semaphore.

The budget receipt reports current guest root filesystem size/free bytes,
memory headroom, and read-only mount/storage observations for each existing
Prometheus, Loki, Tempo, Grafana, and Pyroscope named volume. Volume names are
derived from destination-specific mounts on the running containers, then
cross-checked against `podman volume inspect`; unresolved or ambiguous mounts
refuse a receipt. Allocated bytes are measured through `podman unshare du` so
rootless volume ownership is read inside Podman's user namespace. The receipt
reports those bytes and backing filesystem total/free bytes without printing
mount paths. A production retention expansion refuses to change config or pull
images unless each resolved volume filesystem has at least 30% free space.
Ordinary deploy and recovery remain available without this expansion gate.
The read-only volume receipt is intentionally limited to rootless Podman until
the Docker listing and mount formats have equivalent tested support.

The receipt also lists every container of the o11y compose project, stopped
ones included, with its memory in MiB (`o11y_container_memory_mib`). It is one
`podman stats --no-stream` reading of podman's raw cgroup byte count. On cgroup
v2 that count is `memory.current` minus `inactive_file` (the working set) with
podman >= 5.6.0 (containers/common v0.64), and the `anon` line of `memory.stat`
with podman <= 5.5 (common v0.63.x) and every 4.x release; neither is strict
resident memory, so read the receipt against the podman version of the host. Only
container names and MiB values are printed. A stopped container, an unreadable
`podman stats` (for example rootless Podman on cgroup v1), a missing reading or
a reading of zero bytes (what `podman stats` reports for a container that exited
after the listing) refuses the receipt instead of issuing a partial one.
Task 1789 (2026-09-28) passed the
retention/sample/cardinality checks but observed only 805,421,056 bytes free on
the 10,464,022,528-byte guest root; that guest observation alone does not prove
where the named volumes live. Record exact volume-backed measurements before
any retention or growth decision. During a retention expansion, a clean first
deploy is allowed only when all five backend containers and corresponding
named volumes are absent, and Podman's `store.volumePath` from
`podman info --format json` is an absolute existing directory whose backing
filesystem meets the same 30% threshold. This measures where Podman will create
the named volumes instead of assuming its storage shares guest `/`. The
read-only budget verifier remains fail-closed on missing, partial, or ambiguous
volume state. This playbook does not resize storage. Full-disk recovery requires
a separately reviewed backup-and-growth workflow. The destructive clean-deploy
playbook rejects any nonbaseline production retention tuple before removing
containers or volumes.

The production target is Prometheus 90d, Loki 45d, and Tempo 1080h
(45d). Keep the current 15d / 7d / 168h tuple until a measured capacity receipt
is available. A normal deploy refuses any production tuple change unless
`o11y_prom_retention_size` is nonzero and private inventory contains a numeric
`o11y_capacity_receipt_id` referencing a separately reviewed successful receipt,
plus a numeric `o11y_backup_restore_receipt_id` reference. The playbook checks only
that the backup/restore reference is a positive integer; it does not inspect an
independent receipt or prove a live isolated restore. Do not treat this source-level
reference guard as retention authorization. Do not create the capacity receipt
until receiver host metrics have at least seven days of CPU/memory and
per-backend stored-byte growth, the forecast meets >=30% free disk, >=25%
memory headroom, and CPU p95 <70%, and any guest filesystem growth is repeatable
with backup before resize. The 30% current backing-filesystem preflight is
limited to production retention expansion; it does not block ordinary deploy
or recovery. Code now includes a private-network receiver-host node_exporter
with no published port, read-only root mount, and bounded CPU, memory,
root-filesystem, and load collectors. Its exact container isolation, metrics
availability, and host-versus-guest root filesystem parity require a passing
Semaphore runtime readback.

`instrument-host-o11y.yml` can attach a reviewed estate target ID to host
exporter series with the inventory boolean `o11y_host_metrics_identity_enabled: true`.
It resolves the existing deployed declaration by exact `inventory_host` and
effective service identity, validates the full declaration through the existing
coverage schema, and refuses before exporter or scrape changes if the binding is
missing or ambiguous. Absent/false preserves legacy labels. The target labels
include `target_id`, `component=node-exporter`, and `metrics_scope=host`; returned
`node_memory_MemAvailable_bytes` must match all three and the host. This host
probe does not rewrite or satisfy an application-specific metrics selector and
does not establish application health or other signal coverage. It is a source
mechanism only; private enrollment and runtime receipts remain separate gates.

In production, `deploy-o11y.yml` installs an idempotent daily rootless-Podman sampler. Local mode
skips the systemd sampler and applies the textfile collector overlay only when the optional
inference probe is enabled. The production sampler
reuses `inspect-o11y-volume-capacity.py`, which refuses incomplete or ambiguous
volume state, and atomically publishes only the five fixed backend names and
stored-byte values to the node-exporter textfile directory. The file includes
`o11y_capacity_sample_timestamp_seconds`; a failed inspection leaves the last
complete file and timestamp unchanged, so old data ages out instead of becoming
fresh evidence. The production textfile collector overlay remains active even
when `o11y_inference_probe_enabled` is false. Probe cleanup still removes only
the probe's unit, timer, environment file, and metric file.

Run `Survey o11y Seven-Day Capacity History (Dev)` with exact reviewed
controller and deployed receiver SHAs. The read-only survey checks distinct
source timestamps spanning at least seven days, a latest sample no older than
26 hours, bounded source gaps, exactly one receiver-host CPU/memory/rootfs
series, and all five backend byte series at each source timestamp. CPU, memory,
rootfs, and source/backend queries use five-minute evaluations over eight days;
each response is capped at 2 MB and each query at 20 seconds. CPU p95 is the p95
of the evaluated five-minute CPU means. A ready
receipt reports observed values for a separate forecast review; it does not
forecast, approve a retention change, or authorize VM/filesystem growth. No
live Semaphore receipt or seven-day history exists yet, so task 5.3 remains
open. The numeric ID remains only a reference, not a forecast or proof.

Read-only Semaphore receipts on 2026-09-28: task 1793 resolved all five
observability volumes to the guest root filesystem and measured 777 MB free
(7.43%); task 1794 passed deploy check mode; task 1796 started the stack but
failed the node-exporter host-PID assertion; task 1797 confirmed the volumes
remained present and retention stayed at 15d / 7d / 168h, with about 736 MB
free. These receipts do not establish why Podman reported the PID mode or
whether guest storage can be expanded safely. The Dev-bound `Diagnose o11y Host
Storage` task is read-only and requires exact controller/receiver revisions; it
reports sanitized exporter PID/mount/network/port state, guest-root device
ancestry, and Podman's volume/graph filesystem capacity. It uses kernel device
numbers to resolve `/dev/mapper` aliases against `lsblk`; ambiguous mappings
fail closed. At that point, no runtime diagnostic receipt had been collected.

Read-only production Semaphore task 1801 reported node-exporter with private
PID isolation, a read-only host-root mount, one private network, and no
published ports. Its diagnostic normalized raw PID readbacks of `None`, empty,
or `private` to `private`. Podman documents a private PID namespace as the
default ([Podman run
reference](https://docs.podman.io/en/latest/markdown/podman-run.1.html)); the
deploy guard accepts only unset, empty, or `private` values and rejects host or
unknown modes. Task 1796 failed at the host-PID assertion while the source
declared host PID; the cause of that declaration/runtime mismatch remains
unresolved. No stale-container or Compose explanation has been established.
Task 1801 also reported
the guest root is ext4 on an LVM-backed
virtual disk and that Podman's volume and graph paths share that filesystem;
free space was 6.88%, below the 30% retention-expansion gate. Exact device
identifiers and capacity values remain in the private Semaphore receipt. No
guest growth occurred. The existing `snapshot-vm.yml` verifies snapshot
creation/presence only; there is no code-managed restore-test workflow or
verified backup/restore receipt, so it does not authorize disk growth.

Use the Dev-bound `Reconcile o11y Backup Job` template to assign the o11y VM to
an existing backup job. Declare its selected ID as `o11y_backup_job_id` in
private inventory after inspection; launch only with the exact reviewed Dev
SHA. Run Semaphore check mode first. The reconciler accepts only an enabled
job with an explicit VMID list, refuses `all`, pool, exclusion, malformed,
missing, duplicate, or concurrently changed job state, and sends only the
updated `vmid` list. It verifies the final membership and preserved job
options. This config change does not run a backup or prove artifact
immutability, retention, or restore success; the separate restore gate still
applies before guest growth.

The Semaphore survey defaults **Inspect backup jobs only** to `true`, so its
first launch is read-only. It verifies the reviewed Dev revision, o11y VM, and
OpenBao access, then lists sanitized candidate IDs, enabled state, selector
type, member count, and declared-VM membership. Inspection ends before job
detail reads or writes. Record the chosen existing job ID on the o11y host in
private inventory, then set inspection to `false` for check mode and the
reviewed apply.

Dev-bound read-only Semaphore task 1802, at controller revision
`5a9d17c7e26778049e1747ee48089985ae16121e`, verified the exact
`o11y/receiver-host` target at `node-exporter:9100` and returned
`node_filesystem_avail_bytes`. Semaphore tasks 1803 and 1804 also returned
`node_cpu_seconds_total` and `node_memory_MemAvailable_bytes` for the same exact
target. These receipts prove presence of the three metric families at that
target, not that their samples describe the host `/` mountpoint or its values.
The host-versus-guest root filesystem comparison remains pending a successful
full deploy. Log delivery, the seven-day capacity forecast, and the
backup/restore prerequisite also remain unproven.

The o11y self-monitoring dashboard requires seven healthy component scrapes and
Tempo span/byte rates. Receiver deployment reads back the provisioned dashboard
and Tempo datasource correlation mappings; a stale four-component dashboard
or missing trace-to-metric/log mapping fails verification. A production UI
click-through confirmed one agentgateway trace opened its same-span Loki log;
trace-to-metrics still needs a functional operator receipt.

## Pyroscope profile pilot

Pyroscope v2.2.0 listens only on the private o11y network and stores profiles
and metastore state in the persistent `pyroscope-data` volume. Its filesystem
retention is seven days with periodic metastore cleanup. The normal deployment
does not remove that volume or any existing observability volume.

Alloy profiling is disabled unless private inventory sets
`o11y_alloy_profile_pilot_enabled: true`. Before enabling it, record successful
Semaphore receipt IDs for the pinned Alloy config check, privacy review, and
measured receiver resource headroom using `o11y_profile_pilot_config_receipt_id`,
`o11y_profile_pilot_privacy_receipt_id`, and
`o11y_profile_pilot_resource_receipt_id`. The deploy refuses an enabled pilot
without all three receipts. The only initial target is Alloy's own
`alloy:12345` pprof endpoint, labeled `service_name=o11y/alloy`, sampled every 60
seconds. Compare CPU, memory, profile ingestion, and retained disk before
adding another producer. Runtime sampling, restart persistence, and measured
resource headroom still require the Dev-bound Semaphore evidence run.

Before any apply, run `Verify o11y Profile Pilot Candidates (Dev)` with the exact
reviewed `agent-cloud` commit SHA. The playbook binds that public SHA through the
existing reviewed-checkout guard and refuses a local-mode receiver, non-Podman
engine, or rootful Podman. It does not verify the private `site-config` revision;
the receipt says `private_revision=unverified` and includes SHA-256 digests of both
rendered candidate configs plus a fixed, non-secret receiver inventory projection.
A separate reviewer with access to site-config can compare the rendered candidates
and projection against the intended private inventory. A supplied private SHA is
not accepted as proof of the inventory revision.
It renders both the disabled and enabled full Alloy configs from that inventory
into receiver tmpfs. A cached `docker.io/grafana/alloy:v1.5.1` image is required;
the check refuses an absent or digest-unpinned local image and never pulls. It
read-only inspects the fixed, running `o11y-alloy` receiver and requires its image
ID to match the cached candidate image ID before calling image parity verified.

Each rendered candidate runs in a short-lived, read-only container with no
network, socket, or persistent volume, bounded CPU, memory, process count, and
tmpfs storage. The verifier reads only the five bounded numeric
`O11Y_SCRAPE_*` values from the running receiver's environment and passes those
values to both candidates. Podman logging is disabled for both temporary
containers. The enabled candidate must expose a healthy
`pyroscope.scrape.alloy_self_profile` component through Alloy's local component
API; a listening HTTP port alone is not accepted. The disabled candidate must
show the shared production `loki.write.default` component and no profile
component through that same API. Socket-dependent container discovery and
scraping are rendered only in local mode. The receipt also records that the
enabled candidate contains only the fixed CPU self-profile target and profile
type set.
Both temporary containers must be absent after checked cleanup; otherwise the
preflight reports `cleanup_failed`. This proves public-revision-bound rendering,
candidate config digests, image parity, and isolated config/component loading. It
does not prove reachability of the live Pyroscope backend, delivery, persistent
storage across restart, or production sampling. Ansible check mode reports
`check_mode_unverified` and skips rendering/runtime validation.

## Receiver disk warning and backup readiness

The provisioned `o11y_receiver_root_disk_low` warning evaluates the exact
`receiver-host` `/` filesystem series and routes through the existing
`agent-cloud-ops` contact. It fires below 10% free for 15 minutes; missing
filesystem samples are treated as alerting. The 2026-09-28 read-only budget
receipt measured 7.06% free, so the threshold is relevant to current conditions.
The rule has a focused render test and deploy readback requires its exact UID to
be active when production alerts are enabled. The 2026-09-29 post-merge drill
verified firing and ops delivery for this low-space event; see the receipt below.

`Survey o11y Backup Readiness (Dev)` is a read-only Proxmox survey. It reads the
single declared production o11y VM from `vm_vmid` and `vm_node` on the sole
`o11y_svc` inventory host; both values must be present in the live inventory.
It reads backup-capable node storage and backup
content listings for that VM using OpenBao-sourced credentials. Its output
contains only status and counts. A listed artifact is a candidate; the survey
does not prove immutability, an isolated restore target, or restore success.
The first production survey attempt, Semaphore task 1828, failed before any
Proxmox request because the Authorization header was templated from play-level
URI defaults before the OpenBao-derived token facts existed. The survey now
attaches that header to each request after credential derivation; this was a
controller-side evaluation-order failure, not evidence of a Proxmox or storage
problem. Credential and request task logging remains suppressed.
The same dynamic play-level header pattern was removed from `snapshot-vm.yml`:
its Proxmox requests now attach Authorization only after the connection facts
are frozen, while retaining the existing certificate setting and `no_log`.

Read-only survey task 1835 succeeded on exact reviewed `dev` SHA
`fb7e5315f4f8d85a6b5b26a4f24d93f4692dbc7a`; the controller SHA and clean
checkout assertions passed. It found three active storage entries that declare
backup content and zero matching backup artifacts for the declared o11y VM.
No storage was selected and no Proxmox state changed. This proves neither
artifact immutability nor isolated restore readiness. The survey source now
adds aggregate PBS-versus-non-PBS storage counts, but task 1835 predates that
output, so its receipt contains no per-backend count.

The 90d Prometheus / 45d Loki / 1080h Tempo target remains blocked. Keep the
current 15d / 7d / 168h retention and 0B Prometheus size cap until the measured
seven-day capacity forecast, nonzero size cap, at least 30% backing-filesystem
headroom, and successful immutable-backup isolated-restore receipt are reviewed.
Follow the official [Proxmox storage reference](https://pve.proxmox.com/pve-docs/pvesm.1.html)
for storage content semantics. Do not grow the guest or change retention until
an immutable backup artifact has been restored and validated on a declared
isolated target, with cleanup recorded.

**Override, 2026-10-02 (Joe).** The guest root is grown ahead of that gate, because
the full 10 GiB root blocked every o11y deploy. `Grow o11y Root (Dev)`
(`grow-o11y-root.yml`) grows the partition, PV and root LV with its ext4 filesystem
online into the 100 GiB disk the VM already has. Retention stays as above. The
backup and isolated-restore gate still governs any retention change.

Production o11y deploy task 1822 succeeded non-destructively on reviewed
`dev` SHA `c0f65d9b4dca84a3c5b2e33f7e876e72ccac8b25` and passed the
host-versus-guest root metric check. Read-only budget task 1823 resolved all
five named volumes to the shared guest-root backing filesystem and measured
7.06% free. The deploy preserved those volumes and they remained mounted and
observed; this is not a historical data-continuity readback for each volume.
Retention remains Prometheus 15d, Loki 7d, and Tempo 168h; the Prometheus size
cap remains 0B. Task 1823 observed 13,088 active Prometheus head series, 87.55%
guest memory headroom, and sample limit 2,000. These are point-in-time readings,
not a seven-day forecast or Loki/Tempo growth trend. Log source, seven-day
baseline, and backup/restore proof remain open.

The corrected non-destructive production deploy, task 1830, succeeded on merged
`dev` SHA `3390557516d05101c60132e0c20e2cc5031a1bcd`. Read-only budget task 1831
observed all five named volumes mounted on guest root with 6.75% free, 13,503
active Prometheus series, and 87.73% guest memory headroom. Retention remains
Prometheus 15d with a 0B size cap, Loki 7d, and Tempo 168h. Mounted-volume
observations do not prove historical data continuity. These are point-in-time
readings, not a seven-day forecast; at the time of task 1831, disk-alert firing
and Discord delivery were still unverified; both were verified by the later
2026-09-29 low-space event described below.

At approximately 2026-09-29 04:56 UTC, the Grafana alert list showed
`o11y_receiver_root_disk_low` firing with a healthy evaluation. Its detail view
confirmed the receiver-root condition while the service-down rule was normal.
Grafana showed one notification routed to the existing ops contact, and
matching Discord delivery was independently verified. This verifies delivery
for the low-space event; it does not prove delivery for other alert classes or
a seven-day capacity forecast.

## Service conformance log receiver

The production service conformance collector sends OTLP/HTTP logs to Alloy on
the declared private `o11y_otlp_bind`, at port `4318` and path `/v1/logs`.
This receiver is separate from the gateway's OTLP/gRPC listener on `4317`.
Site-config allows TCP/4318 only from the controller CIDR. The collector checks
that its URL exactly matches the receiver bind and fails visibly when delivery
fails. Alloy's conformance-specific label hint includes `job`, `service`,
`step`, `status`, and `kind`. Existing per-step records retain their four-label
schema; the fixed completion receipt adds only `kind=run` and has no `service`
or `step`. Per-service dashboard queries require nonempty `service` and `step`
labels, keeping that global clock record out of service state, failure, and
inventory-marker rows. The shared Loki writer also adds `cluster` and
`environment` labels; task identifiers and error details stay in the log body.
This source contract does not prove a live receipt or Loki readback. Local
development keeps the loopback direct-Loki path.

## Proxmox storage metrics

With `o11y_otlp_http_tls_enabled` set, Alloy listens for the Proxmox OpenTelemetry metric plugin on the
TCP port `o11y_otlp_http_tls_port` (default 4319), bound to `o11y_otlp_bind`, over TLS. This listener is
separate from the controller conformance receiver on port 4318, and it does not request a client
certificate. Alloy keeps only the `proxmox_storage_total`, `proxmox_storage_used`, and
`proxmox_storage_avail` gauges, and only for the storages named in `o11y_backup_storages`, then writes
them to Prometheus. The plugin also sends node, QEMU, and LXC metrics; those are dropped before
Prometheus. The plugin cannot authenticate its sender, so a series for an undeclared storage is dropped
rather than trusted. The host firewall's admit-list is the sender control: the Apply Firewall step of the
rollout below admits only the Proxmox nodes to this port.

The enabled rollout needs these inputs, declared in site-config:

- `o11y_otlp_http_tls_server_name`: the DNS name the listener serves. It must end in the site DNS suffix.
- `o11y_backup_storages`: a non-empty list of Proxmox storage IDs whose use is alerted. Each entry is 1 to 64
  characters from letters, digits, dot, underscore, and hyphen, starting with a letter or digit.
- `o11y_backup_storage_warn_percent` (default 80) and `o11y_backup_storage_critical_percent` (default 90):
  the warning fires above the first value for 15 minutes, and the critical fires above the second for
  5 minutes. Each must be a plain number, with the warning above 0 and below the critical, and the critical
  at most 100; the deploy refuses other values.
- One `o11y-otlp-http-server` leaf declared on the step-ca host for this receiver host, with profile
  `server`, reload `none`, the deployment certificate directory, and the server name in its SANs. Issuance
  is the Issue Internal Leaf lane, not this deploy. Declare the leaf and set `o11y_otlp_http_tls_enabled` in the same
  site-config change, because the daily Renew Internal Certs run refuses a declared `o11y-otlp-http-server` leaf while
  the switch is off, and once the switch is on it renews that leaf when due and proves it (by serial, on
  `o11y_otlp_bind`:`o11y_otlp_http_tls_port`).

The deploy refuses bad inputs before any container change. It checks the leaf declaration, the storage list,
the threshold pair, and the port first. It then places the public internal CA bundle beside the leaf, before
it checks the staged leaf, so a refusal for a missing or unsafe leaf comes after the bundle is written. Once
the staged leaf passes, the deploy mounts the leaf read-only and, after the start, checks that the live
receiver publishes the port on the declared bind and answers over the verified TLS name.

Three steps happen outside this deploy, in lane order:

1. Issue Internal Leaf for `o11y-otlp-http-server`.
2. Apply Firewall, admitting the Proxmox nodes to TCP on the listener port, 4319 by default.
3. Deploy o11y.

The Proxmox metric server, which declares this listener as the plugin's destination, is held by
`platform/playbooks/converge-proxmox-metric-server.yml` (Converge Proxmox Metric Server (Dev), AC-1149). Its
order is: deploy this listener first; then trust of the internal CA on each Proxmox node and resolution of the
server name (Bootstrap Proxmox Node Trust (Dev) and Converge Proxmox Node Trust (Dev)); then the firewall admitting the Proxmox nodes on the port; then the converge, dry run
first and the real run with the sha256 the dry run printed. Proxmox runs a connection test on every write, so the
converge fails until the listener answers. Until the converge runs, no storage metrics arrive, and
`o11y_proxmox_storage_metrics_absent` fires once a declared storage has reported nothing for 30 minutes and that
has held for 5 minutes (`templates/alerts.yml.j2`). The rule is not rendered at all while
`o11y_otlp_http_tls_enabled` is off. When it is rendered, it is paused, and no warning arrives, unless
`o11y_alerts_enabled` is true, `local_mode` is off and no `o11y_alert_canary_service` is declared.

To turn the listener off, take the leaf away before its declaration. While an `o11y-otlp-http-server` leaf stays
declared with `o11y_otlp_http_tls_enabled` off, the daily Renew Internal Certs run refuses with "Nothing was
issued" and renews no leaf. Do these steps in order:

1. Run the Issue Internal Leaf lane for `o11y-otlp-http-server` with `leaf_action=remove`, while the leaf is
   still declared. It deletes only what issuance created for that leaf, then the leaf's directory if that is
   empty.
2. In one site-config change, remove the `o11y-otlp-http-server` declaration and set
   `o11y_otlp_http_tls_enabled` off.
3. Deploy o11y. The alert rules are withdrawn when the switch is off.

Run step 2 right after step 1. While the leaf is still declared with the switch on, the daily Renew Internal Certs run issues it again, so if a renewal runs between the two steps, repeat step 1 before step 2.

### Proxmox backup job notifications

The same listener also accepts OTLP logs at `/v1/logs`. Proxmox sends each backup (`vzdump`) notification there as
one log record, through the notification webhook that `platform/playbooks/converge-proxmox-notification-webhook.yml`
(Converge Proxmox Notification Webhook (Dev), AC-1150) converges. The record body is the notification title, and its
attributes are `proxmox_job_id`, `proxmox_hostname`, and `proxmox_severity`. Proxmox sets the severity to `error`
when a backup failed and to `info` otherwise, and it sets a job id only for scheduled runs, so a "Run now" backup
arrives with no job id.

Alloy writes these records to Loki with the labels `service`, `proxmox_severity`, `proxmox_hostname`, and
`proxmox_job_id`. It always sets `service` to `proxmox/backup-jobs`, so a sender cannot choose its own service
label. As for the storage metrics, the host firewall's admit-list is the only sender control.

The `proxmox-backup-jobs` alert group renders only while `o11y_otlp_http_tls_enabled` is on:

- `o11y_proxmox_backup_job_failed` (critical) fires when any job reported `proxmox_severity="error"` in the last
  24 hours, labelled with the job id and node.
- `o11y_proxmox_backup_results_absent` (warning) fires when a declared job has sent no notification within its
  allowed silence. It renders only when `o11y_proxmox_backup_jobs` is non-empty.

`o11y_proxmox_backup_jobs` is an optional site-config list, empty by default. Each entry is
`{id: <proxmox-backup-job-id>, max_silence_hours: <hours>}`. The id follows the same character rule as a storage
ID, and `max_silence_hours` is a whole number from 1 to 744. The deploy refuses other values before any file or
container change. It also refuses a `max_silence_hours` longer than `o11y_loki_retention` (default `7d`, written as a
whole number followed by `h`, `d`, `w` or `y`), because the alert would fire once Loki dropped the last notification. Set the silence a little longer than the job's schedule interval, for example 26 hours for a
daily job. Each declared job must have its `notification-mode` set to `notification-system`, or Proxmox does not
route its result to the webhook. With the switch off, both rules are listed under `deleteRules`; with the list
empty, only the absence rule is.

## Receiver-host journal collector positions volume

The `Deploy o11y Journal Collector (Dev)` workflow runs the collector in its own
Compose project, `o11y-journal`, so the normal `o11y` deploy's
`--remove-orphans` reconciliation cannot stop it. It joins the existing
`o11y_o11y` network and mounts the exact external volume
`o11y_journal-collector-state-v3` at `/alloy-state` with long-syntax
`volume.nocopy: true`. Volume identity remains tied to the receiver project
label `o11y`; the provider and runtime checks require the exact external network,
volume name and labels, collector project/service labels, and live volume mount.
The v1 `journal-collector-state` and v2
`journal-collector-state-v2` volumes remain preserved for separate review. The
new pilot never inspects, mounts, repairs, deletes, or falls back to either volume;
survey, repair, verify, apply, and stop resolve only v3.

During the one-time project transition, apply removes only the old
`o11y-journal-collector` container by its inspected ID after its current project,
network, v3 mount, readable cursor, and volume identity pass the existing gates.
It then verifies the container is absent and the same v3 volume identity remains
before starting the isolated Compose project. Removal never uses `-v`; a failed
transition preserves the volume and refuses startup. Future main o11y deploys
continue using `--remove-orphans` unchanged.

After this playbook reaches Dev, select `stage` with the exact reviewed Dev SHA.
The stage action uses the shared `place-monorepo.yml` task, reads back receiver
`HEAD`, and refuses check mode. That shared task also ensures Podman/Compose and
rootless boot prerequisites. Stage does not start or recreate containers or
inspect, mount, or change either positions volume. Next run
the separate read-only `survey` action. Survey never calls placement; its provider
gate first requires the installed receiver checkout to equal
`expected_repository_sha`, then runs the provider config parser. Run `apply` as a
third, separate action only after reviewing survey evidence. Apply repeats the
same pre-provider SHA gate and retains the idempotent shared placement at the exact
reviewed SHA before its existing positions and collector start gates.
Check mode skips provider runtime reads and reports `check_mode_unverified`; the
`stage` action refuses check mode.

Apply does not require a recent incidental Alloy log before starting. It first
checks the selected standard journal directory and verifies that the pinned
rootless Alloy image can read a journal file. After the isolated collector is
healthy, it writes the fixed, non-sensitive
`agent-cloud-o11y-journal-proof-v1` line to PID 1's stdout in the existing
`o11y-alloy` container. The receiver is not restarted or reloaded. The playbook
captures a fresh Loki lower bound immediately before that write, then requires
the exact `service=o11y/alloy`, `signal=container` stream to return the marker
after that bound. A failed write or receipt enters the existing collector-only
rollback, which preserves the positions volume and all seven receiver
containers. Check mode skips the entire apply block and cannot emit the marker.

Production collector apply task 6873 (2026-10-18) refused during preflight
because the healthy Alloy process had no recent journal entry; no collector
start or receiver mutation occurred. The deterministic marker proof is a source
follow-up to that refusal. It has not been run in production and does not provide
a live journal or dashboard coverage receipt.

Receiver container cohort. The collector reads one `loki.source.journal` component
per receiver container declared in `platform/playbooks/vars/o11y-journal-components.yml`
(`o11y_journal_components`): `o11y_alloy` first, then prometheus, loki, tempo,
pyroscope, grafana and node-exporter. Each source matches `CONTAINER_NAME=<container>`
and labels its entries `service="o11y/<name>"`, `signal="container"` and
`target_id="service:o11y"`. The same list is the template's loop input, the positions
helper's `--components` allowlist and the input to the deploy's validation, so the three
cannot diverge. The deploy refuses before it touches any host unless the list has
`o11y_alloy` first with `o11y-alloy` and `o11y/alloy`, no duplicate component or
container, container names of the form `o11y-<name>`, no `o11y-journal-collector`, and
each service `o11y/<name>`. The same apply first runs the receiver log-content survey
afresh and refuses before any host change unless every declared container is `clear` or
`no_entries` from an uncapped scan (`platform/playbooks/README.md`). `o11y_alloy` remains the delivery proof: its exact
`service="o11y/alloy"` marker gates apply as before. A newly declared source has no
cursor and replays at most its 15-minute `max_age` window, never history. After apply,
a read-only observation queries Loki once per non-alloy source over the last 300 seconds,
filtered by that source's own `service` label, and prints one category per service:
`observed`; `not_yet_observed` (no line in the window yet, expected for a quiet
container); or `query_unverified` (the request failed or returned an unexpected body).
The observation never fails the apply and is a report, not a delivery receipt.

First bootstrap requires the v3 volume to be absent: bounded volume inventory
must prove no exact-name collision, and an all-container query, including stopped
containers, must prove `o11y-journal-collector` absent. An unexpected existing
v3 volume without a valid cursor refuses bootstrap; there is no automatic repair
or cursorless retry. When v3 is absent, the pre-start gate checks at least 16 MiB
free bytes and 128 free inodes on GraphRoot before Compose creates the volume.
The volume filesystem's own counters can be checked only after a volume exists;
pending-volume repair checks both GraphRoot and that existing volume filesystem.
This threshold is separate from the 30% retention headroom gate.

The `stage`, read-only `survey`, and `apply` actions require the installed target
checkout to equal `expected_repository_sha` before they run the installed
`podman-compose config` parser under `no_log`, then require its resolved journal
service to retain the isolated project name, exact external network and volume
names, `/alloy-state` destination, and `nocopy: true`. Survey and apply also
read back the existing network's exact Compose identity. This is a provider-rendered
configuration check. It is not proof
that Podman applied the mount behavior; the operator must verify the actual new
volume identity and runtime mount in the fresh Dev survey before any production
collector start.

`nocopy: true` controls only volume creation. Docker documents it as a long-syntax
volume option in its [Compose service reference](https://docs.docker.com/reference/compose-file/services/);
Podman's [volume documentation](https://docs.podman.io/en/latest/markdown/podman-volume-create.1.html)
says create options do not apply to an existing
volume. The versioned key therefore isolates the fresh start from both preserved
v1 and v2 state. A fresh collector start can replay only Alloy's supported
[`max_age` window](https://grafana.com/docs/alloy/latest/reference/components/loki/loki.source.journal/)
(configured as 15 minutes), not older journal entries. This replay boundary is a
data limitation, not evidence of full history.

Podman may omit false-valued initialization flags from JSON. The helper therefore
uses one fixed `podman volume inspect --format` template, accepts only literal
`false` or `true`, and brackets it with named JSON identity reads. It keeps raw
JSON field presence separate from effective values and refuses unknown template
output, identity mismatch, or a race. A missing Compose volume-key label is
accepted only for the exact expected name and matching project; a conflicting
label refuses. Pending repair compares `CreatedAt`, volume configuration, and
root device/inode across pre-mutation observations; missing or changed creation
identity refuses.

Repair checks free bytes and inodes independently from stable metadata equality.
Pending repair requires the threshold on both GraphRoot and the volume filesystem;
initialized repair requires it on the volume filesystem. Counter changes above
threshold do not invalidate root, child, ACL, or mount evidence, while a below-
threshold reading refuses the repair.

The separate `repair-positions` action is scoped to v3 only and keeps its
initialized-volume behavior:
fresh evidence must prove an unused root with only safe regular direct files has
an owner mismatch that alone blocks collector access; repair changes only root
owner/group, reads it back, and runs the restricted write/rename/delete probe in
the cached Alloy image. A narrow pending exception permits the owner/group change
only for the exact empty, unused `NeedsChown=false` / `NeedsCopyUp=true` state. If
group/other write bits are the only failed guard, the helper may first clear only
those bits with `original_mode & ~0o022`; it preserves read/search bits and refuses
special bits, incomplete owner RWX, malformed mode or any unrelated failed check.
The mode reduction and owner change each use a no-follow directory descriptor
pinned to the same verified device/inode, with a full discovery and exact readback
between them. This branch does not mount a probe container or change contents. It
verifies the empty volume before first mount. After either pending-volume mutation
may have occurred, a failure preserves the volume and returns `uncertain`; no
mode/owner restoration or copied-state deletion is automatic because first-mount
history cannot be proved from a later empty state. A converged rerun reports
`already_correct` without another mutation.

Compose `up` is the only volume creation/initialization action. The pre-apply and
immediate pre-start `verify` gates accept `bootstrap_allowed` only when the v3
volume is absent and bounded inventory proves its expected name unused. They do
not bootstrap an existing pending v3 volume and do not allow a cursorless retry.
An existing v3 volume must pass strict identity, access, layout, and parsed-cursor
checks before it can be started again. A present invalid or unreadable
cursor, unknown cursor presence, or any incomplete evidence refuses. `cursor_checked`
is true only when the safe, bounded file was read completely with stable identity
and its contents were parsed; absent, unsafe, oversized, or unreadable files leave
validity `unverified`. The read-only survey still does not inspect cursor contents.
The apply, immediate pre-mount, and post-start live gates parse positions output in
protected tasks; malformed or non-object JSON becomes fixed `unavailable`, and the
assertions still require normalized `ready`/`bootstrap_allowed` before start and
`ready` after start. The live diagnostic reads only the normalized result. The
immediate pre-start check runs outside rollback handling. After startup, `verify-live` is a
separate strict gate; a lingering
`NeedsCopyUp=true` is not success by itself: require the collector to be present
as the single consumer and mount, with the exact live RW mount,
namespace write/rename/delete, bounded Alloy layout, and a parsed `positions.yml`
entry for `cursor-loki.source.journal.o11y_alloy` with an empty label set and a
valid journal cursor. Also require healthy status, unchanged seven receiver
containers, and a fresh exact-target Loki receipt. An empty image destination
may leave copy-up pending. After start, an absent cursor, a present invalid or
unreadable cursor file, a pending temporary positions file, or any layout outside
the allowlist refuses as incomplete state. An existing v3 volume without a valid
parsed cursor refuses before start; only a proven-missing v3 volume can bootstrap.
Failed-start rollback removes only the pilot container without `-v`. The
positions helper reports `check_mode_unverified` without its
own Podman or filesystem operations; the surrounding playbook may still run
other checks. Survey exceptions produce a bounded unavailable receipt
with fixed reason `survey_failed`.

The positions survey also emits a bounded `pending_repair_diagnostic` derived
from the same conjuncts as the pending repair gate. It classifies owner RWX,
the combined group/other write or special-bit result, each of group write,
other write, setuid, setgid, and sticky independently, and volume and GraphRoot
bytes/inodes; it lists failed checks from a fixed allowlist. Missing mode or
counters are `unverified`; no
paths, ownership IDs, modes, or counter values are emitted. A pending repair
refusal keeps `status=refused` and `reason=pending_volume_unsupported`; its
receipt carries the diagnostic categories and the refusal message lists the
bounded `failed_checks`. This snapshot
does not cover the repair's later identity rechecks and does not authorize a
repair. Check mode and survey exceptions use the same keys with unverified
categories. No additional Podman call, mount, content read, or ownership change
is part of this diagnostic.

The post-start `verify-live` receipt now adds `live_diagnostic`: fixed helper
status/reason and failed metadata categories, exact collector mount destination,
volume name/source/type/RW and configured-user comparisons, the expected seed
file and journal-component counts, and aggregate other-entry counts by kind.
It emits no entry names, paths, IDs, modes, or contents. Host and collector UID
maps remain under `no_log`; the visible receipt reports only availability and
equality. The existing namespace write/rename/delete probe remains part of the
live gate and emits only a fixed failing stage (`identity`, `create`, `write`,
`rename`, or `cleanup`) or `passed`. None of these diagnostics changes the
acceptance predicates.

The read-only positions survey may report top-level entry roles and aggregate
entry kinds, but it does not inspect cursor contents or run a namespace probe.
It compares extra directories against the exact public journal receiver,
configured `otelcol.processor.attributes.journal_labels` attributes processor,
OTLP exporter roles, and the optional exact `remotecfg` service directory.
Only `remotecfg` can extend the accepted layout, and only when descriptor-relative
no-follow checks prove it is the same empty directory (including hidden entries),
owned by namespace `0:0`, owner-RWX, without group/other write or special bits,
ACL-free, mount-clear, and stable across rechecks. Absence is allowed. Every
other extra directory remains refused. Unsafe or unverified `remotecfg` is also
refused. Fixed role/state categories distinguish it from aggregated unknown names,
without exposing names, paths, hashes, contents, numeric identities, or exception
details. A race, symlink substitution, ACL/mount ambiguity, malformed metadata,
or incomplete observation fails closed. This exception does not relax cursor
validation; an existing cursorless v3 volume still refuses start. Its live receipt
marks host/collector UID maps, equality, and
the namespace probe `not_run`. If the collector is absent, mount comparisons are
`unverified`; survey evidence cannot satisfy the live gate.

**Dev collector gate diagnostic (2026-10-09):** User-provided task 3986 check
mode and task 3987 survey precede task 3988, which started the collector and
passed health/readiness but refused the strict live mount/namespace gate and
rolled back safely. Task 3989 found the collector absent and the named volume
preserved with three entries; entry children and cursor evidence were
ambiguous/unavailable. Those receipts do not identify the failed live
predicate. The next action is a reviewed diagnostic survey at a fresh merged
Dev revision; do not apply again until its evidence is reviewed. Task 1.2 stays
open.

**Dev positions extra-directory diagnostic (2026-10-10):** Our read-only
Dev-bound Semaphore API survey task 4009 succeeded at merged Dev SHA
`9bc543d7d0f80be77ddab3983f9db6a983257f06`. It reported
`volume_initialization_pending`, collector absent, zero volume users, three
entries, matching root owner, RWX access, ACL absent, mount clear, sufficient
free space, ambiguous children, and unavailable journal cursor. Its bounded
top-level categories were one seed file, one existing journal component, one
other directory, and zero other files, symlinks, or kinds. This receipt does
not identify the extra directory: live component mounts and namespace fields
were unverified/not run. The follow-up compares only the exact public receiver
and exporter component roles and reports bounded metadata categories; an
unmatched directory remains anonymous. It does not infer queue state, alter
pre-start or verify-live acceptance, mount or write the volume, or authorize
collector apply. Task 1.2 remains open; do not apply until the fresh diagnostic
receipt and remaining live gates are reviewed.

**Dev unknown-directory metadata receipt (2026-10-10):** Our read-only
Dev-bound Semaphore API survey task 4016 succeeded at exact Dev merge
`736af5b16917f28a243b3715d56c76c00bfe7a8a`. Its sanitized receipt reported a
pending-initialization volume, no collector, no valid cursor, and three direct
entries: one seed file, one journal component, and one unmatched directory; the
recognized receiver and exporter directory counts were zero. Volume identity,
capacity, root ownership, and root RWX checks were good. `NeedsCopyUp` was true
and the `NeedsChown` field was missing. The component-layout check failed; the
pending-repair diagnostic listed `children_empty`, `child_count_zero`,
`owner_mismatch`, and `collector_access_blocked` among its failed checks. This is
our API-observed sanitized evidence, not user-provided evidence. The follow-up
reports only aggregate categorical metadata for unmatched direct child
directories. It does not identify the directory or infer queue state. Stop:
keep repair and apply refused while unmatched entries remain or any category is
unverified; collect and review a fresh survey after this change reaches Dev.
Task 1.2 remains unchecked.

The live Dev survey 3925 at reviewed SHA `8050f2768903e09f68285f90c1598cb120006219`
(sanitized receipt supplied for this implementation; not rerun here) reported
the exact empty, unused pending volume with owner mismatch, owner RWX, no ACL or
mount ambiguity, no collector, and sufficient volume/GraphRoot capacity. Group
write was the only present write/special bit; other write and special bits were
absent. This supports the narrow code path but does not authorize a live mutation,
prove repair readback, or close the delivery gate. The earlier live Dev survey
3865 (user-provided evidence; not rerun by this source-only change) reported
Podman client 4.9.3 with server unavailable, exact all/named volume identity,
omitted `NeedsChown` and `NeedsCopyUp` JSON fields, effective `NeedsChown=false`
and `NeedsCopyUp=true`, an empty unused volume with owner mismatch and blocked
access, and no ACL or mount ambiguity. Earlier Dev positions survey 3856
reported `volume_initialization_unverified`, zero
consumers and entries, root owner mismatch, blocked access, no ACL, a clear
mount, and safe direct children. The journal source was available, but access
to the target positions path was denied. The explicit survey adds sanitized
initialization field presence/type, template values, identity comparisons, and
bounded Podman versions. Raw Podman output is never reported.

OpenSpec task 1.2 remains unchecked until the reviewed Semaphore run records the
production runtime and Loki evidence. Unit tests and metadata-only survey results
do not close that task.

**Dev journal pilot follow-up (2026-10-15):** Dev-bound Semaphore tasks 6049
(publisher), 6052 (stage), 6053 (read-only survey), 6054 (apply), and 6056
(post-rollback read-only survey) record the latest attempt. Survey 6053 reported
the v2 volume missing. Apply 6054 failed closed at the live positions
`component_layout` check with `seed_file=1`, `journal_component=1`, and one
unknown safely owned, empty top-level directory. Mount, UID-map, and namespace
access checks matched, and the pilot was healthy. Rollback removed only the
pilot and preserved v2. Survey 6056 reported the collector absent, v2
`volume_initialization_pending`, three entries, and the journal source available.
The receipts do not identify the unknown directory or establish a root cause.

The read-only positions survey now classifies the exact configured
`otelcol.processor.attributes.journal_labels` directory with bounded owner,
access, ACL, mount, and empty/nonempty categories. That directory remains in the
unmatched-directory aggregate and outside the accepted component layout; all
unknown-directory refusals remain active. After this change reaches Dev, the
next step is a fresh read-only survey to determine whether that exact configured
directory accounts for the previously unknown entry. Review any disposition as
a separate decision. Classification does not authorize repair, apply, or a
volume change; task 1.2 remains open.

**Dev journal pilot receipt (2026-10-16):** Dev-bound task 6156 passed collector
health, exact positions mount and namespace access, and unchanged receiver
containers. Its final Loki receipt command failed; rollback removed only the
collector and preserved the positions volume. Independent production Grafana
MCP readback found six entries with the exact `service="o11y/alloy"`,
`signal="container"` labels and an increase in the receiver's accepted-log
counter during that task window. Dev-bound task 6169 at exact SHA
`21450230d7265d4c2649b7a191c79712b8300678` again passed collector health,
exact positions mount/namespace and unchanged-receiver checks, but its Loki
receipt classified as `request_failed`; rollback again removed only the
collector and preserved the positions volume. Independent production Grafana
MCP readback found ten exact-label samples during task 6169's window. These
queries establish stream presence, not a successful playbook receipt or a
sample meeting its post-start timestamp assertion. Follow-up read-only survey
task 6172 reported the collector absent and positions state safe; it did not
start the collector or authorize another apply.

Read-only Dev-bound task 6170 succeeded for `expected_service=o11y/alloy` and
`expected_log_signal=container`, with metrics and traces disabled. That workflow
queries Loki with the Grafana-container `wget -q -O -` argument form and a
15-minute window. The protected stderr from task 6169 was not retained, so the
exact reason its receipt request failed is unknown; attributing it to wget's
`-T` option is an inference. The source fix uses Grafana's in-container BusyBox
`timeout -s KILL 8` around the proven wget form, with an outer 12-second host
timeout. Before promoting collector config, preflight requires a successful
JSON `status` but allows an empty result, protects response bodies, and reports
only fixed categories. The in-container deadline kills stalled wget before a
later retry; preflight refusal leaves the live config untouched. After config
promotion and the other gates, the playbook captures a fresh nanosecond
timestamp immediately before collector start. Post-start delivery still
requires the exact labels and a sample at or after that timestamp. Polling uses
36 retries (37 total attempts) with five-second delays and individually bounded
requests. The tagged Grafana 11.4.0 Dockerfile uses Alpine 3.19.1; BusyBox's
`timeout -s KILL SECS PROG ARGS` syntax is present in its [1.36 source](https://github.com/mirror/busybox/blob/1_36_stable/coreutils/timeout.c).
A future apply executes the full timeout/wget/JSON capability check before
promotion, so missing capability refuses safely.
After review and merge, require exact-SHA stage, a separate read-only cursor
survey, a separately launched apply, and a successful exact post-start Loki
receipt. No retry or volume recovery is authorized by these source changes;
OpenSpec task 1.2 remains open.

**Dev receiver-host journal acceptance (2026-10-16):** PR #682 head
`8e32c3dbe0da05e58e303a2aab7c5647fa7780fa` passed independent review/fixes and
green final-head CI, then merged to `dev` as
`dbd06dd74b73f61e9cf464123729eb653fdb3af7`. At that exact merge SHA, stage
task 6182 and separate read-only cursor survey 6183 succeeded. The survey found
a valid cursor, absent collector, no volume users, sufficient space, no failed
live checks, `NeedsChown=false`, and `NeedsCopyUp=true`. Non-destructive apply
6184 succeeded 07:22:52–07:25:04 UTC: preflight passed; collector health,
exact mount fields, UID-map equality, namespace write/rename probe, unchanged
seven receiver containers, and all task results passed. A fresh exact
`{service="o11y/alloy",signal="container"}` Loki receipt succeeded after one
retry. Independent read-only Grafana MCP readback found six exact-label samples
in 07:23:56–07:25:56 UTC. Post-apply read-only survey 6185 found the collector
present, one volume user, valid cursor, no failed or unverified live checks,
and `NeedsCopyUp=true`. These receipts complete OpenSpec 1.2f.2 only; parent
1.2 remains open for private ingress and seven-day baseline acceptance. The
baseline starts at 07:25:04 UTC; the earliest full seven-day window ends
2026-10-23 07:25:04 UTC, subject to completeness and representativeness.

**Gateway controlled verification limit (2026-10-16):** Dev-bound task 6186
completed 100 anonymous `401` requests to `/v1/models`, then its exact
`signal=access-log` Loki check failed; the trace check did not run. Independent
read-only Loki inspection found approximately 100 unlabelled
`service=agentgateway` INFO records in 07:20–07:40 UTC (99 matched 401
`/v1/models`) and 14 `signal=span` records. Tempo search found 14 agentgateway
traces started 07:28:31–07:30:28 UTC. The current gateway template's OTLP
access fields include service and identity/path but no `signal`; Alloy's label
hints are `service,signal`. This is a gateway-owned dependency. Do not treat
these results as proof that each canary request correlated to a trace or as
completion of OpenSpec task 1.4.

**Expected-target survey (2026-10-16):** Read-only Dev-bound task 6189 at
`dbd06dd74b73f61e9cf464123729eb653fdb3af7` returned
`status=observed`, `reason=exact_match`, expected=11, active=11, matched=11,
missing=0, unexpected=0, unhealthy=0. This is point-in-time target matching;
it does not establish the seven-day baseline, loaded budget acceptance, alert
delivery, or recovery. No retention change, VM growth, or PBS allocation is
authorized by these receipts.
