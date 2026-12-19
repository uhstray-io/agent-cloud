## Purpose

Provides AI-assisted drafting of social posts for the instance's brands, with a person's approval in front of every generated post the pipeline schedules or publishes (scheduling by hand is Open Question 8). Activepieces flows generate and check drafts through the inference gateway, hand them to the publishing service as drafts, and schedule a draft only after a person has approved that exact revision. The publishing service keeps scheduling and publishing, as the `platform/postiz-publishing` capability describes. In this capability, "scheduled" and "published" mean scheduled or published by the pipeline (the flows and the handoff); scheduling by hand in the publishing interface is outside it (plan 28 Open Question 8).

## ADDED Requirements

### Requirement: Drafts need no approval; scheduling and publishing need a recorded approval

Generation MAY create a draft without an approval. No flow and no handoff SHALL schedule or publish a post a flow generated unless a recorded approval names the approver and the revision of that post. The handoff's schedule step SHALL stay disabled in production until a status change conditional on the approved revision's hash is shown on the pinned publishing service, and once enabled it SHALL schedule only through that conditional change. A member scheduling a generated draft by hand in the publishing interface is outside this requirement until plan 28 Open Question 8 is decided.

An approval SHALL apply only to the revision it names, identified by its draft and a per-draft revision number, never by content alone. A revision covers the post's text, its attached media, its target account, its publish time and its platform settings, so a change to any of them, a replaced image or a moved publish time included, creates a new revision, and that revision MUST NOT be scheduled or published on the strength of the earlier approval.

#### Scenario: Draft created without approval

- **WHEN** a generation run produces a post for a brand
- **THEN** the post exists as a draft, and no approval is needed for it to exist

#### Scenario: Schedule refused without a recorded approval

- **WHEN** a handoff attempts to schedule a draft and no approval naming the draft's current revision is recorded
- **THEN** the draft stays a draft, nothing is scheduled, and the refusal is recorded

#### Scenario: Approval of one revision does not schedule the next revision

- **GIVEN** revision 1 of a draft has a recorded approval
- **WHEN** the draft is edited to revision 2 and a handoff attempts to schedule it
- **THEN** revision 2 is not scheduled until it has its own recorded approval

#### Scenario: Image changed after approval is not published

- **GIVEN** a post's text and image were approved together
- **WHEN** the image is replaced and a handoff attempts to schedule the post
- **THEN** the post is not scheduled until the new revision has its own recorded approval

#### Scenario: Post edited in the publishing service after approval is not scheduled

- **GIVEN** a revision was approved
- **WHEN** the post as the publishing service holds it no longer matches that revision, read back just before the schedule
- **THEN** the post is not scheduled, and the mismatch is recorded

#### Scenario: Edit to a scheduled revision is refused

- **GIVEN** a revision's post is already scheduled
- **WHEN** a flow edits that post's text, media, target account, publish time or platform settings
- **THEN** the edit is refused and the scheduled post is left unchanged

#### Scenario: Publish time changed after approval is not scheduled

- **GIVEN** a post was approved for one publish time
- **WHEN** its publish time is changed and a handoff attempts to schedule it
- **THEN** the post is not scheduled until the new revision has its own recorded approval

### Requirement: Flows never publish immediately

No flow SHALL create a post of any type other than draft, so none publishes immediately or at a scheduled time on creation. Every post a flow creates is a draft, and a flow gets a post scheduled only through the status change that follows a recorded approval.

#### Scenario: Flow definition requests immediate publication

- **WHEN** a flow definition is checked before it is applied and the definition creates a post of type schedule or now (any type other than draft)
- **THEN** the check fails and the flow is not applied

#### Scenario: Generated draft is not published at creation

- **WHEN** a generation run completes and creates a post
- **THEN** the post is in draft state and has been neither scheduled nor published

#### Scenario: Static check over the committed flow definitions

- **WHEN** the repository's tests run over the committed flow definitions
- **THEN** a definition that creates a post of any type other than draft, calls the schedule step without a recorded approval (an approval step or form) before it, or calls the publishing service's host from any step other than the handoff, fails the check

### Requirement: Handoff to the publishing service is exactly once

A handoff SHALL keep at most one live publishing-service post per draft: a new revision replaces the post of the revision it supersedes only while that post is still a draft; an edit to a revision whose post is scheduled is refused, so a scheduled post is never replaced. It SHALL schedule each approved revision at most once. Its create and schedule records SHALL be keyed by the draft and the revision number. A retried handoff MUST NOT create another post and MUST NOT match a pending create to a listed post automatically: a pending record with no post identifier stays pending for a person, who attaches the post by hand or marks the record abandoned. A record a person marks abandoned closes its draft for good: the content returns only as a new draft with its own revision and approval. Every create-post call SHALL go through the handoff, which MUST refuse a call past the publishing service's hourly create-post ceiling.

#### Scenario: Retried handoff creates no second post

- **GIVEN** a handoff created a publishing-service post for a draft and then failed before it recorded the result
- **WHEN** the handoff is retried
- **THEN** no second post is created for that draft, and the record stays pending for a person

#### Scenario: Pending create is not matched automatically

- **GIVEN** a handoff recorded a pending create with no post identifier, and the publishing service lists a post with the same content
- **WHEN** the handoff is retried
- **THEN** no post is created, the listed post is not attached to the record, and the record stays pending for a person to attach the post by hand or mark the record abandoned

#### Scenario: Retried schedule creates no second schedule

- **GIVEN** an approved revision has already been scheduled
- **WHEN** the schedule step runs again for the same revision
- **THEN** the publishing service holds exactly one schedule for that revision

#### Scenario: Create past the hourly budget is refused

- **GIVEN** the create-post calls in the current hour have reached the publishing service's ceiling
- **WHEN** a brief run or a scheduled run reaches the handoff
- **THEN** the handoff refuses the create-post call and records why, and no call reaches the publishing service

### Requirement: Guardrail checks run before approval

A draft MUST pass the deterministic guardrail checks before it is offered for approval. A draft that fails a check MUST be returned with the reason for the failure and MUST NOT reach the approval step.

The checks cover the length limit of each target platform, a list of banned terms declared for the brand, links whose host is an allowed domain, and hostnames under a declared internal zone and credential-shaped strings.

#### Scenario: Failing draft returned with its reason

- **WHEN** a draft exceeds the length limit of its target platform
- **THEN** the draft is returned with the failing check named, and it does not reach the approval step

#### Scenario: Draft naming an internal hostname is refused

- **WHEN** a draft contains a hostname under one of the platform's declared internal zones
- **THEN** the draft is refused and does not reach the approval step

#### Scenario: Passing draft reaches the approval step

- **WHEN** a draft passes every guardrail check
- **THEN** it is offered for approval, and the guardrail step does not schedule it

#### Scenario: Schedule refused without a passing guardrail verdict

- **WHEN** a handoff attempts to schedule a revision that has no passing guardrail verdict for its hash
- **THEN** the revision is not scheduled, and the refusal is recorded

#### Scenario: Applied guardrail differs from the module

- **WHEN** the apply playbook reads back an applied flow whose inlined guardrail does not match the repository module
- **THEN** the run fails and names the flow

### Requirement: Generated images are filtered before display

A generated image MUST have a passing AC-800 filter verdict bound to the exact image bytes, identified by their SHA-256 digest, before the image is shown for brand approval or attached to a post. An unsafe image, unavailable filter result, failed verdict, or verdict whose digest does not match the image MUST be withheld. Replacing or modifying the image requires a new verdict. The filter verdict MUST NOT count as human publication approval: scheduling or publishing still requires a separate approval for the exact post revision, including its image. AC-800 MUST withhold sexual content and graphic violence. Only a designated reviewer MAY inspect an otherwise safe image with third-party marks until they clear its exact digest. The selected model's own license MUST explicitly permit commercial use without a usage or revenue threshold. Aggregate evaluation evidence passed to DGXSPARK-16 MUST contain clean/withheld and false-positive/false-negative counts with denominators and MUST NOT contain sensitive samples.

#### Scenario: Passing exact image bytes may be displayed

- **GIVEN** the filter returned a passing verdict for an image's SHA-256 digest
- **WHEN** those exact image bytes are displayed or attached to a post
- **THEN** the image may be shown, and its later scheduling or publication still requires separate human approval for that post revision

#### Scenario: Third-party mark requires human review

- **GIVEN** an otherwise safe image contains a third-party mark
- **WHEN** the image is submitted for brand approval
- **THEN** only the designated mark reviewer may see it until the reviewer clears those exact bytes
- **AND** a denial or missing review keeps it out of brand approval and attachment

#### Scenario: Prohibited content takes precedence over marks

- **WHEN** sexual content or graphic violence is detected, including on an image with a third-party mark
- **THEN** the image is withheld and mark review cannot release it

#### Scenario: Changed image bytes are withheld

- **GIVEN** an image has a passing filter verdict
- **WHEN** the image bytes change before brand approval or attachment
- **THEN** the image is withheld until a passing verdict is returned for the new bytes

#### Scenario: Unsafe or unavailable image is withheld

- **WHEN** the filter reports unsafe content, fails, or returns no verdict
- **THEN** the generated image is not displayed or attached, and the run records a withheld result without exposing the image

### Requirement: Each draft targets exactly one mapped account of its brand

A draft MUST name exactly one target account. A handoff MUST refuse a target integration that the declared brand mapping does not assign to the draft's brand, before it creates any post. Posting the same content to another account MUST be a separate draft that names that account, with its own revision and its own recorded approval, and the handoff MUST NOT schedule it without that approval.

#### Scenario: Target integration not mapped to the brand is refused

- **WHEN** a handoff names a publishing-service integration that the declared brand mapping does not assign to the draft's brand
- **THEN** the handoff is refused before any post is created

#### Scenario: A draft names exactly one target

- **WHEN** a draft is created
- **THEN** it names one target account, and a draft that names no target or more than one target is refused

#### Scenario: Fan-out to another account requires its own approval

- **WHEN** the content of an approved draft is to be posted to a second account
- **THEN** a separate draft names the second account, and the handoff schedules it only with its own recorded approval

### Requirement: Flows and connections are declared as code and applied by playbook

Flow definitions and connections SHALL be declared in the repository and applied by a playbook that reads credentials from the secret store. A re-run of the apply MUST converge: when the declarations are unchanged, the re-run MUST report no change. The apply MUST remove a connection or flow it created that the declaration no longer lists, and MUST NOT delete a flow it does not own. Flow definitions MUST NOT contain a credential value.

#### Scenario: Re-run of the apply playbook converges

- **GIVEN** the flows and connections were applied from declarations that have not changed
- **WHEN** the apply playbook runs again
- **THEN** it reports no change

#### Scenario: Owned connection or flow dropped from the declaration is removed

- **GIVEN** the apply playbook created a connection or a flow that the declaration no longer lists
- **WHEN** the apply playbook runs
- **THEN** that connection or flow is removed, and nothing it does not own is touched

#### Scenario: Unowned flow is never deleted

- **GIVEN** a flow exists in Activepieces that the repository does not declare and that the apply playbook did not create
- **WHEN** the apply playbook runs
- **THEN** that flow is left in place

#### Scenario: Flow definition holds no credential value

- **WHEN** the committed flow definitions are inspected
- **THEN** they refer to connections by name and contain no literal credential value

#### Scenario: Connection credential written from the secret store

- **WHEN** the connections are applied
- **THEN** each connection's credential is read from the secret store during the run and written into the connection, and the value is not printed

### Requirement: A kill switch stops content flows

Each flow that creates a draft or schedules a post MUST have its own kill switch, and one playbook action MUST throw all of them. While they are thrown no draft SHALL be created and no post SHALL be scheduled.

#### Scenario: Thrown kill switch stops drafting and scheduling

- **GIVEN** the kill switch is thrown
- **WHEN** a brief arrives or a scheduled generation fires
- **THEN** no draft is created and no post is scheduled

#### Scenario: Released kill switch resumes flows

- **WHEN** the kill switch is released
- **THEN** the next brief produces a draft as before

### Requirement: Generation reaches the model only through the inference gateway under its own identity

Text generation MUST reach the model only through the inference gateway, authenticated as the client identity `activepieces`. A flow MUST NOT call a model provider or an inference backend directly.

#### Scenario: Generation calls the gateway under the activepieces identity

- **WHEN** a generation step calls the model
- **THEN** the request is authenticated with the client key for the `activepieces` identity and is served through the gateway

#### Scenario: Reply outside the requested schema is not drafted

- **WHEN** the model's reply does not match the structured output schema that the flow requested
- **THEN** no draft is created from that reply, and the run is recorded as failed

### Requirement: A failed content flow run raises an alert

A content flow run that ends in failure MUST raise an alert through the platform's existing observability alert route. A run that completes without failure MUST NOT raise a failure alert.

#### Scenario: Failed run raises an alert

- **WHEN** a content flow run ends in failure
- **THEN** an alert is raised through the platform's observability alert route

#### Scenario: Successful run raises no alert

- **WHEN** a content flow run completes without failure
- **THEN** no failure alert is raised for that run

### Requirement: Brand profiles follow the schema and hold no brand value in the repository

Every brand profile SHALL validate against the brand-profile schema, and every field in a profile MUST name the source it was taken from. The repository MUST hold only the schema and a placeholder example; brand values MUST live in the private configuration repository.

#### Scenario: Profile missing a source for a field is refused

- **WHEN** a brand profile is validated and one of its fields names no source
- **THEN** validation fails and the profile is not used to build a prompt

#### Scenario: Repository example holds placeholders only

- **WHEN** the placeholder example in the repository is validated
- **THEN** it passes the schema and contains no value belonging to a real brand
