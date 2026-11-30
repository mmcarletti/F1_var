# Overview

> **The system proposes, a human decides.**

## What it is

At every Grand Prix, the stewards decide whether a driver deserves a penalty: for not slowing
down enough under a yellow flag, for overtaking when it wasn't allowed, for leaving the track to
gain time. Those decisions are heavily debated, and it's hard to know whether they are consistent
across races, teams and drivers.

F1_var looks at each race's public data and flags the moments that deserve a review. It doesn't
replace the stewards: it saves them the search and has everything ready for them to decide, in a
format that can be audited later.

The first stage is a **retroactive audit**: running the detectors over past seasons and
comparing what they find with the decisions the FIA published. That shows which clear cases were
never investigated and which similar cases got different penalties.

## Who decides on a penalty

**A steward. No service, model or automatic rule decides.**

The software finds candidates, assembles the evidence and logs everything. A decision always has
a named human author and a written justification. If artificial intelligence is added in the
future (to summarize a video or detect a track-limits violation), what it produces is evidence or
a draft, never the verdict.

![Who decides: detectors propose, the steward reviews blind and decides, and every step goes into the immutable log](img/who-decides.svg)

Once the review flow exists, this rule will be enforced with permissions: the code that detects
cannot write the decision fields. The details are in
[Architecture](architecture.md#1-who-decides-on-a-penalty).

## How it works

1. **Detect.** Rules over telemetry and flags flag suspicious moments, for example a car that went
   through a double yellow at almost the same speed as on a normal lap.
2. **Assemble the evidence.** Speed, throttle, brake, the flag window and the same driver's clean
   laps for comparison. Later on, the video clip and similar past cases.
3. **Review blind.** The steward sees "Car A" and "Car B", with no number or team. The identity
   appears only once the decision is recorded.
4. **Log it forever.** Candidates, dismissals, decisions and justifications are stored in a record
   that can't be deleted or edited.

## What exists today

- Detectors for not slowing down under yellow (v1) and overtaking under yellow (v2), validated
  with real 2024 and 2026 races (Baku, Zandvoort and Barcelona). See
  [Data and detectors](detectors.md).
- Blind review mode.
- The base of the AWS infrastructure (account, permissions, budget). The data lake, the cases
  table and the audit log are in the repo but not deployed yet.

The principles behind all of this are in [Transparency and fairness](transparency.md).
