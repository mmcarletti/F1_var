# Transparency and fairness principles

The goal isn't to assume there is bias, but to **be able to measure it**. If it exists, the
system shows it with data; if it doesn't, it shows that too, and that strengthens trust in the
decisions.

## 1. The system proposes, a human decides
Every candidate comes with evidence and a suggestion. The decision and its justification always
belong to a steward and are recorded.

## 2. Blind review
During review the steward sees "Car A vs Car B": hidden number, anonymous telemetry and video with
the livery dimmed. The identity is revealed only when the decision is recorded. If the decision
changes after seeing who it is, that change goes into the log.

## 3. Consistency with precedent
Each case is described with comparable variables (type, advantage gained, consequence, session,
repeat offense). If a penalty departs significantly from similar cases, a written justification
is required.

## 4. Log what wasn't investigated, too
Every dismissed candidate stays in the log, with who dismissed it and why. Omissions are where
bias hides most easily.

## 5. Immutable record
Candidates, views, decisions and justifications are written to S3 with Object Lock (WORM) and
hash-chained. Nobody can rewrite history.

## 6. Public portal
Every decision is published with a summary of the evidence, what the system suggested and, if the
steward departed from it, the difference and the justification.

## 7. Properly normalized fairness metrics
- Investigation rate **given a candidate**, by team and driver (not absolute penalty counts).
- Severity **given a similar case**.
- Time to decision.
- Breakdown by stewards' panel (they rotate every GP).
- Always with confidence intervals: with few cases, it's easy to see bias that is just noise.

## 8. Audit the model itself
Computer vision can have biases of its own (each livery's contrast against the white line, more
TV coverage for some teams). Accuracy is measured per livery and per coverage before trusting a
detector.
