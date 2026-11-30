# F1_var

A "VAR" for Formula 1 penalties: it detects possible infringements from data and video, puts
them in front of the stewards with all the evidence, and keeps a public, immutable record of
every decision.

The goal is **transparency and fairness**: similar cases should get similar decisions,
regardless of team or driver, and that should be measurable.

> The system **proposes, it doesn't penalize**. Every decision is made by a human and comes
> with a justification.

## What it detects

| Detector | Data | Status |
|---|---|---|
| Not slowing down enough under a yellow / double yellow flag | OpenF1: race_control, car_data, location, laps | ✅ v1: warning time, reactable part of the sector, each car against its own laps |
| Overtaking under yellow | OpenF1: position, pit, location | ✅ v2: confirmed with car location |
| Track limits | Position + computer vision | 🔜 |
| Minor contact | Proximity + telemetry + radio + video | 🔜 |

It also includes a **blind review mode**: drivers are shown as "Car A / Car B" and the real
mapping is sealed separately until the decision is recorded.

## Real-data cases

- **Barcelona GP 2026, sector 10.** Nine cars went through the same yellow flag and only Colapinto
  was penalized (10 s). With a fixed rule, blind review and each car compared against its own
  laps, the system also sends Lawson to review, who went through 2 s behind with more warning, and
  leaves Hamilton to human judgment because the flag came on with him already inside the sector.
  Reproducible with [`analysis/barcelona_2026.py`](analysis/barcelona_2026.py).
- **Dutch GP 2026, Zandvoort.** Of 4 drivers penalized for yellow flag infringements, the detector
  found all 4. Reproducible with [`analysis/zandvoort_2026.py`](analysis/zandvoort_2026.py).

The details of each case and the limitations of the method are in
[`docs/detectors.md`](docs/detectors.md).

## Architecture

**The data pipeline on AWS.** Public OpenF1 data and FIA decisions land in an S3 data lake;
Athena cross-checks candidates against stewards' decisions. Serverless, scaling to zero between
races.

![The data pipeline: OpenF1 data and FIA decisions go to an S3 data lake, Athena cross-checks candidates against stewards' decisions, cases go to DynamoDB and from there to the audit log](docs/img/phase-1.svg)

**The system proposes, a human decides.** Detectors propose candidates with evidence; stewards
review them blind and justify every decision, and every step goes into the immutable log.

![Who decides: detectors propose a candidate, the steward reviews it blind, decides and justifies, and every step goes into the immutable log](docs/img/who-decides.svg)

**An audit log that can't be rewritten.** Every change to a case is hash-chained into S3 with
Object Lock. Altering or deleting any record breaks the chain, and `f1var audit-verify` detects
it.

![Audit log: the Lambda reads the latest hash, writes each event as an immutable object and moves the pointer with a conditional write; audit-verify walks the chain](docs/img/audit-chain.svg)

**Where it's going: real time.** Kinesis streams the race data, live rules detect candidates,
Step Functions builds each case file, and SageMaker and Bedrock add evidence and precedents. The
decision stays human. For the volume of an F1 race (20 cars, a few samples per second), the first
version will be Kinesis plus a Lambda that keeps its state in DynamoDB: it only runs when data
arrives and costs almost nothing between races. Managed Flink is the option if that falls short.
More in [How real time would work](docs/architecture.md#how-real-time-would-work).

![Vision: Kinesis, Flink, EventBridge, Step Functions, SageMaker, Bedrock, DynamoDB and a stewards panel behind Cognito](docs/img/future.svg)

The diagrams are generated with `python docs/img/build_diagrams.py`.

## Layout

```
src/f1var/
  openf1.py          OpenF1 API client
  ingest.py          downloads sessions to Parquet (local / S3)
  flags.py           yellow flag windows from race_control
  track.py           position within the lap and marshal sector zones
  detectors/         detectors (yellow flags, overtakes)
  blind.py           blind review
  lake.py            candidates to the data lake (Parquet by year)
  audit.py           hash-chained audit log (DynamoDB stream -> S3 Object Lock)
  cli.py             the `f1var` command
analysis/            reproducible analyses of real races
config/circuits/     marshal sector mapping per circuit
infra/bootstrap/     remote state, GitHub -> AWS OIDC, roles, budget (applied once)
infra/envs/dev/      data lake, Athena, cases table, WORM audit log
docs/                two-layer documentation (see docs/README.md)
```

## Local usage

```bash
python -m venv .venv && source .venv/bin/activate   # on Windows: .venv\Scripts\activate
pip install -e ".[dev,aws]"

# 1. Pick a session: https://api.openf1.org/v1/sessions?year=2026&session_name=Race
f1var ingest --session-key <SESSION_KEY> --out data/raw

# 2. Map the circuit's marshal sectors (circuit_key and circuit_short_name come from the session)
f1var circuit --circuit-key <CIRCUIT_KEY> --year <YEAR> --name <CIRCUIT_SHORT_NAME>

# 3. Run the detectors
f1var detect --session-dir data/raw/<SESSION_KEY> --out candidates.csv

# 3b. Same, in blind mode, also writing the candidates to the data lake
f1var detect --session-dir data/raw/<SESSION_KEY> --out candidates.csv --blind-salt "gp-x" --lake data/lake
```

Tests: `pytest -q` · Lint: `ruff check .`

Note: while a live F1 session is running, OpenF1 restricts its whole API (including past
sessions) to authenticated users; if ingestion fails with a 401, wait until the session ends.

## AWS infrastructure

No long-lived keys: GitHub Actions authenticates through **OIDC**.

1. **Bootstrap (once, from your machine):**
   ```bash
   cd infra/bootstrap
   cp terraform.tfvars.example terraform.tfvars   # fill in budget_email
   terraform init && terraform apply
   ```
2. In GitHub → *Settings → Secrets and variables → Actions → Variables*, add the outputs:
   `TF_STATE_BUCKET`, `AWS_PLAN_ROLE_ARN`, `AWS_APPLY_ROLE_ARN` and `AWS_ACCOUNT_ID`
   (the last one makes Terraform refuse to apply to any other account).
3. In *Settings → Environments*, create `dev` with **required reviewers**.
4. From then on, every PR that touches `infra/` runs `plan`, and merging to `main` runs `apply`
   (after approval in the environment).

The apply role can only create roles that carry a permissions boundary, so it can't escalate to
admin. The bootstrap also creates a monthly budget with alerts at 50/80/100%, measured
**without credits**, so real usage shows up even when the bill is zero.

## Caveats

- The slowdown thresholds **are not the FIA's official ones** (those aren't public); they are
  configurable and recorded in the evidence of every candidate.
- Without `config/circuits/<circuit>.yaml`, marshal sector zones are approximated by splitting
  the lap into equal parts, and the candidate is flagged as approximate. The public sector maps
  may be from an earlier season; `f1var circuit` warns when that happens.
- F1 broadcast footage is copyrighted: for video work, use your own material or footage from
  simulators.

See the [documentation](docs/README.md): an [overview](docs/overview.md) for
everyone, and the technical part in [data and detectors](docs/detectors.md) and
[architecture](docs/architecture.md).
