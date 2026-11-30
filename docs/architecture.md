# Architecture

Technical part of the documentation (see the [index](README.md)). This document separates three
things that are easy to mix up: **what exists today**, **what's missing to complete phase 1**
(the retroactive audit) and **the future vision**. It starts with the project's central question:
who decides on a penalty.

## 1. Who decides on a penalty

**No AWS service decides. A human steward always decides.**

The software only does three things:

1. **Detects candidates.** The detectors (`src/f1var/detectors/`) are Python rules with
   configurable thresholds, not a model that "judges". A candidate says, for example: "car 44 went
   through sector 7 under a double yellow 1.2% slower than on its clean laps, and the threshold is
   5%". The thresholds are not the FIA's official ones (those aren't public) and are recorded in
   each candidate's evidence.
2. **Assembles the evidence.** Telemetry, the flag window, reference laps and, in the future, the
   video clip and similar past cases.
3. **Logs everything.** What was proposed, what was dismissed, who decided, what and why.

Even if AI is added in the future (Bedrock to summarize a clip or SageMaker to detect track
limits), its output is **more evidence or a draft**, never the decision. The decision has an
identified human author and a written justification.

### How it's enforced (not just by convention)

Today the rule "the system proposes, a human decides" holds because the output is a CSV and the
decision doesn't exist in the system. Once there's a review flow, the rule is enforced with IAM:

- The detectors' role can **create** cases in DynamoDB, but a `dynamodb:Attributes` condition
  prevents it from writing the decision fields (`decision`, `decided_by`, `justification`,
  `decided_at`).
- Only an authenticated steward (Cognito) can write those fields, through an API that fills in
  `decided_by` with their identity, not with a value sent by the client.
- Every change to the table goes through the stream into an immutable record (S3 Object Lock): if
  someone edits a decision, the previous version remains.

![Who decides: detectors propose, the steward reviews blind and decides, and every step goes into the immutable log](img/who-decides.svg)

## 2. What exists today

![Current state: local compute, the bootstrap applied in AWS, and the dev environment and audit Lambda in main but not applied yet](img/current-state.svg)

**What runs and where:**

- **All compute is local.** `f1var ingest` downloads a race from OpenF1 to Parquet;
  `f1var detect` produces the candidates in a CSV (and optionally in the data lake);
  `f1var circuit` builds the marshal sector mapping. None of this runs in AWS.
- **AWS today is only the base infrastructure (applied):** the Terraform state, the roles GitHub
  Actions uses through OIDC, the permissions boundary and the budget. None of these resources is
  billed by the hour.
- **`infra/envs/dev`** (data lake, catalog, Athena, cases table, audit bucket and audit Lambda) is
  in `main` but not applied yet: the apply runs from GitHub Actions, with manual approval in the
  `dev` environment, once the repo variables are set. Nothing in it runs 24/7 either: you pay for
  storage, per GB scanned in Athena and per request in DynamoDB and Lambda.

### Infrastructure security

- **GitHub Actions has no AWS keys.** It authenticates through OIDC and each role only accepts
  tokens from this repo: `plan` for PRs and `main`; `apply` only for the `dev` environment, which
  requires approval.
- **The apply role can't escalate to admin.** It can only create `f1var-*` roles that carry the
  `f1var-workload-boundary` permissions boundary (data and compute services, no IAM or
  Organizations). It also has explicit denies: it can't modify the boundary or the GitHub roles,
  remove boundaries or use IAM Identity Center (applied; verified with
  `iam simulate-principal-policy`). It also can't bypass the audit log's retention
  (`s3:BypassGovernanceRetention`; in main, not applied yet).
- **`allowed_account_ids`:** Terraform refuses to run in any account other than the configured
  one (set through a variable, never in the code).
- **The budget measures gross cost**, without credits, so real usage shows up even when the bill
  is zero.

## 3. What's missing to complete phase 1 (retroactive audit)

Phase 1 answers, with historical data: which clear candidates were never investigated? Did similar
cases get different penalties?

![Phase 1: FIA decisions, the OpenF1 season and candidates go to the data lake; Athena cross-checks them; cases to review go to DynamoDB and from there to the audit log](img/phase-1.svg)

**Pending pieces:**

1. **Ingesting a full season into S3**, partitioned by year and session, with tables in the Glue
   catalog. The candidates already have their path: `f1var detect --lake s3://<lake>` writes them
   to `candidates/year=<year>/<session_key>.parquet`, and the Glue `candidates` table exposes them
   to Athena with partition projection (in main, not applied yet).
2. **The audit Lambda** (`src/f1var/audit.py`, `infra/envs/dev/audit.tf`; in main, not applied
   yet): it consumes the DynamoDB stream and writes every change to the Object Lock bucket,
   hash-chained. Until it's applied, the stream keeps changes for 24 h and then they're lost. See
   section 5.
3. **Extracting the FIA decisions** (each GP's PDF documents) into a queryable table.
4. **The cross-check**, with the metrics in `docs/transparency.md`: investigation rate given a
   candidate and severity given a similar case, with confidence intervals.

## 4. Future vision (phases 2 to 4)

None of this exists yet. It's a direction, not a commitment.

![Vision for phases 2 to 4: Kinesis, Flink, EventBridge, Step Functions, SageMaker, Bedrock, DynamoDB and a stewards panel behind Cognito](img/future.svg)

- **Phase 2, live replay:** re-emit historical sessions to Kinesis at real speed and run the rules
  in Flink. It's the way to test real time without paying for live data.
- **Phase 3, video:** track limits and contact with computer vision. Before trusting a detector,
  its accuracy has to be measured per livery and per TV coverage (see `docs/transparency.md`,
  point 8).
- **Phase 4, precedent:** the regulations and previous decisions in a Knowledge Base, to suggest
  penalties based on precedent and to measure consistency.

Bedrock and SageMaker produce **evidence and drafts**. The decision still follows the flow in
section 1.

### How real time would work

Today the system works in batch: the race ends, we download all the data, run the detectors and
get the list of candidates. That works for auditing, but not for helping the stewards during the
race. For that, the data has to be processed as it arrives, second by second: position, speed and
flags for 20 cars.

The pieces, in the order the data flows through them:

1. **Kinesis Data Streams, the "conveyor belt".** It receives the continuous flow of race data and
   keeps it, in order, for a few hours. Everything downstream reads from it. In phase 2 we wouldn't
   use live data (OpenF1 charges for it): we'd replay a past race, like Barcelona, at real speed,
   as if it were happening.
2. **Managed Service for Apache Flink, the "real-time detector".** Flink processes data streams
   with memory. It's what `f1var detect` does today, but live: "the yellow came on in sector 10 →
   follow every car that enters → measure its speed over the reactable stretch → compare it with
   its previous laps". The key is that it remembers the context: which flags are active, each
   driver's normal pace and where each car is. When something meets the rule, it emits a
   "candidate" event.
3. **EventBridge, the "doorbell".** It receives that event and notifies whoever needs it. It keeps
   the pieces decoupled: the detector doesn't need to know what happens next.
4. **Step Functions, the "case file builder".** A workflow that, for each candidate, gathers
   everything needed to decide: it cuts the ±5 s video clip, asks **SageMaker** (computer vision)
   to analyze it (for example, whether the car went off track) and asks **Bedrock** (generative
   AI) for a summary and the most similar precedents. Everything is stored in the cases table
   (**DynamoDB**).
5. **The stewards panel, behind Cognito.** The steward sees the case file in blind mode, decides
   and justifies. That decision, like any change, goes into the audit log (section 5).

**With a real case**, the Barcelona yellow flag would look like this live: at 13:58:31 the flag
comes on → the detector starts measuring the cars entering the sector → at 13:58:52 it flags that
Colapinto went through faster than his normal pace → within seconds the steward has the case file
with telemetry, the clip and precedents → and decides. Because the same rule measures every car,
Lawson shows up on the screen 2 seconds later.

Two caveats:

- **Flink may be more than this needs.** It's 20 cars and a few samples per second, a small
  volume. Flink shines with millions of events, and it's billed by the hour while it's running. A
  simpler, cheaper option is Kinesis plus a **Lambda** that processes each batch of data and keeps
  the state (active flags, each car's pace) in DynamoDB: it only runs when data arrives and costs
  almost nothing between races. The plan is to start there and move to Flink only if it falls
  short.
- **Live, the rule changes slightly.** Today each driver's "normal pace" comes from their clean laps
  over the whole race. Live, mid-race, only the laps already driven exist. That's why the
  simulation should run both ways (after the race and as a live replay) and compare them.

## 5. Hash-chained audit log

![Audit log: the Lambda reads HEAD, writes each event as an immutable object and moves HEAD with a conditional write](img/audit-chain.svg)

- **Each event is an immutable object** with the case's old and new image, the stream's
  `event_id` and the hash of the previous record. The object's name is its own hash (SHA-256 of
  the canonical JSON).
- **`chain/HEAD` points to the latest record.** It's moved with an S3 conditional write: if two
  invocations write at the same time (two stream shards), one loses, re-reads HEAD and retries.
  The chain never forks; whatever the losing attempt wrote is left as an orphan.
- **`f1var audit-verify --bucket <audit_bucket>`** walks the chain back to the first record and
  reports a missing link, an altered record or a broken sequence. It reports orphans and
  duplicates separately.
- **At-least-once guarantee:** a failed batch is retried until it expires in the stream (24 h).
  Stopping is better than skipping events. If the Lambda fails after moving HEAD, an event may
  appear twice; the verifier flags it by `event_id`.
- **Least privilege:** the role only reads the table's stream, reads and writes under `chain/` and
  writes its own logs. It has no `DeleteObject` or `BypassGovernanceRetention`, and it carries the
  boundary.
- **Known limitation:** in dev the bucket uses Object Lock in GOVERNANCE mode. The apply role has
  an explicit deny on `s3:BypassGovernanceRetention`, but an account admin can still bypass the
  retention. Production should use COMPLIANCE mode, which nobody can lift, not even the account
  owner.

## Costs

- **Today:** practically zero (Terraform state and the budget).
- **Phase 1:** S3, Athena per GB scanned, on-demand DynamoDB and an event-driven Lambda. With the
  10 GB per-query cap and the lifecycle rule on Athena results, the risk of a surprise bill is
  low.
- **Phases 2 to 4:** this is where the cost is (Kinesis and Flink are billed by the hour; GPU
  endpoints and Bedrock, per use). Project rule: nothing running 24/7, asynchronous endpoints that
  scale to zero, and Kinesis/Flink switched on only during a replay.
