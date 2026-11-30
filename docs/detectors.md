# Data and detectors

## Data

### OpenF1

A public API with data from 2023 onwards. `f1var ingest --session-key N` downloads a session to
`data/raw/N/*.parquet`:

- `sessions`, `drivers`, `laps`, `race_control`, `position` and `pit`, in one go.
- `car_data` and `location`, driver by driver, because they're heavy.

Details:

- All timestamps are normalized to UTC (`pd.to_datetime(..., utc=True)`).
- The client (`openf1.RateLimiter`) caps requests at 3 per second and 30 per minute and honors
  `Retry-After` on a 429. OpenF1 doesn't report its limits in the headers, so this is a
  conservative limit. A full race (46 requests) downloads in about 3 minutes.
- **While a live session is running, OpenF1 closes its whole API, including historical data,** to
  anyone without a key, and responds with a 401. The client reports it with `OpenF1Unavailable`.

### Marshal sectors

Yellow flags are shown per marshal sector (Melbourne has 20), but OpenF1 doesn't say where each one
is. `f1var circuit --circuit-key K --year Y --name <circuit_short_name>` takes them from the
MultiViewer circuits API, the same one FastF1 uses in `get_circuit_info()`.

- Each sector comes with `length`: the distance from the control line, in decimeters, measured
  along the track polyline. This was validated with Melbourne 2024 by projecting each marker onto
  the polyline.
- It's stored as a lap fraction (0 to 1) in `config/circuits/<circuit>.yaml`. Each sector runs from
  its marker to the next one. If the first marker isn't on the line, the last sector crosses it and
  its end is greater than 1: in Baku, sector 1 is `[0.9915, 1.031]`, that is
  `[0.9915, 1] + [0, 0.031]`.
- **MultiViewer doesn't have every year.** If it doesn't have the one requested, it silently
  returns the latest it has; `f1var circuit` warns about it and the YAML records the real year
  (Baku: 2022 for 2024; Barcelona: 2023 for 2026; Zandvoort: 2021 for 2026).
- Without that file, the lap is split into equal parts and the evidence is flagged with
  `zone_is_approximate: true`.
- The `circuit_key` values are F1 live timing's, the same ones OpenF1 returns.

## Detectors

The thresholds are not the FIA's official ones, which aren't public. They're configurable, and
every candidate stores the ones that were used.

Severity values are stored in Spanish in the code: `alta` (high), `media` (medium) and `baja`
(low).

### Not slowing down enough under yellow (v1)

`src/f1var/flags.py`, `src/f1var/track.py`, `src/f1var/detectors/yellow_flags.py`.

1. **Flag windows** from `race_control`. `YELLOW` or `DOUBLE YELLOW` open a sector (a change from
   yellow to double yellow closes the previous window and opens a new one); the sector's `CLEAR`
   or `GREEN` close it; a track-wide flag (`CLEAR`, `GREEN`, `RED`, `CHEQUERED`) closes them all.
   Anything after the chequered flag (the cool-down lap) is discarded.
2. **Position within the lap.** Each `location` sample is assigned to its lap and gets a
   `lap_frac`: the distance covered in the lap over that lap's total. It's matched with speed,
   throttle and brake from `car_data` by time (500 ms tolerance).
3. **Comparison.** For each pass through the flagged sector, the mean speed is compared with the
   median of the same driver's clean passes through the same sector (at least 3).
4. **Warning time and reactable stretch.** `warning_s` is how many seconds the flag had been on
   when the car entered the sector (negative if it came on with the car already inside). Speed is
   measured only over the stretch where the driver could react: from the moment the flag has been
   on for 1 s (`reaction_s`) to the end of the sector, against the same stretch in their clean
   laps. `own_laps_faster_pct` says what share of those laps was faster (50% = their normal pace).
   The whole-sector reduction is kept in `full_sector_reduction_pct`.
5. **Candidate** if the reduction over the reactable stretch is under 2% with a single yellow or
   under 5% with a double yellow. Severity **high** (`alta`) if, on top of that, the driver didn't
   lift (minimum throttle ≥ 90) or brake; **medium** (`media`) if they lifted or braked. If less
   than half of the sector was left to react (`reactable_share < 0.5`), it's a **surprise flag**:
   severity **low** (`baja`) and `surprise_flag: true`, because it can't be judged by the same
   standard. If the car left the sector before it could react, there's no candidate.

### Overtaking under yellow (v2)

`src/f1var/detectors/overtakes.py`.

1. Looks for position gains in `position` while any yellow flag is active.
2. Identifies each car that was passed: the cars that were between the new and the previous
   position and lost a place within ±5 s (gaining two places means passing two cars). The pair is
   discarded if:
   - that car entered the pits within 60 s, or
   - that car moved 3 or more places within ±60 s: it crashed or stopped and the others went past
     it. In Baku 2024 this removed 14 false positives from the Sainz and Pérez crash.
3. **Confirms with car location.** It compares both cars' progress (lap + `lap_frac`) from 30 s
   before to 10 s after the position change:
   - if the car that gained the place never got ahead, it's a reshuffle in the position feed and
     it's discarded;
   - if it did pass, it takes the crossing point. Inside a sector with a yellow flag, the candidate
     gets severity **medium**, `location_confirmed: true`, `pass_sector` and `pass_lap_frac`.
     Outside, it's a legal overtake and it's discarded, **unless the sector map is from another
     year**: then the edge of the zone is uncertain and it stays with severity **low** and
     `pass_outside_yellow_per_map: true`.
4. Without telemetry, it stays with severity **low** and `location_confirmed: false`.
5. If the same driver has a gain with no identified passed car and another, identified one less
   than 10 s apart, only the identified one is kept.

### What a candidate stores

Illustrative example, not a real case:

```text
type          yellow_flag_slowing
severity      alta              # high
car           Car C             # blind mode
lap · sector  23 · 7 · DOUBLE YELLOW
evidence
  mean_speed_kmh         271.4
  reference_speed_kmh    274.7   # median of 31 clean passes
  reduction_pct          1.2     # required: 5.0
  own_laps_faster_pct    16.1    # share of the driver's clean laps that were faster
  warning_s              14.3    # seconds the flag had been on
  reactable_share        0.97
  surprise_flag          false
  lifted                 false   # minimum throttle 99, no braking
  zone_lap_frac          [0.412, 0.455]
  zone_is_approximate    false
  thresholds             {single_pct: 2.0, double_pct: 5.0, reaction_s: 1.0, ...}
rule_note     (stored in Spanish) Configurable, unofficial threshold: requires human review.
```

## Candidates in the data lake

`f1var detect --session-dir data/raw/N --lake <destination>` also writes the candidates as Parquet
to `<destination>/candidates/year=<year>/<session_key>.parquet`. The destination can be a local
folder or `s3://bucket/prefix`. In Athena they're queried through the Glue `candidates` table.

- **One file per session.** Running `detect` again on the same session replaces it, so the lake
  doesn't accumulate duplicates.
- **Real driver numbers**, even with `--blind-salt`: the cross-check against FIA decisions and the
  audit log need the identity. Blind mode applies only to the CSV for reviewers.
- **Deterministic `case_id`:** a hash of session, type, driver, lap, sector and time. The same
  candidate gets the same id on every run. It's not in the blind CSV, because with 20 drivers the
  hash can be reversed by trying them all.
- **`evidence` as JSON text:** in Athena, `json_extract_scalar(evidence, '$.reduction_pct')`.
- It also stores `detector_version` and `generated_at`, to know which version and thresholds each
  candidate came from.

## Blind review

`f1var detect --blind-salt <salt>` replaces driver numbers with "Auto A", "Auto B", etc. ("Car A",
"Car B"), also inside the evidence (the passed car in an overtake). The order depends on a hash
with the salt, not on the number or the team. The real mapping is stored separately, in
`<output>.mapping.json`, and isn't shared with reviewers.

## Known limitations

- **Rain.** Reference laps change too much; a wet race needs a different comparison criterion.
- **Lap 1.** OpenF1 sometimes doesn't report the first lap's `date_start` (in Baku 2024, for 2 of
  20 drivers); those samples are left out of the comparison.
- **A fixed threshold is fragile.** In Barcelona 2026, under the same yellow flag, a 2% threshold
  over the whole sector flags 5 of 9 cars, because normal lap-to-lap variation is already 2 to 3%.
  Comparing each car with its own laps, over the reactable stretch (`own_laps_faster_pct`),
  separates the two cases that stand out. Pending improvement: also compare each pass with the
  other cars under the same flag.
- **"Lifted or braked" doesn't account for corners.** In a heavy braking zone, braking is normal;
  it should be compared with the same driver's clean laps.
- **The distance between two cars has a 10 to 20 m error.** Each car's position within the lap
  comes from adding up the distances between its own location samples and normalizing by its lap
  length; the noise accumulates differently for each car. It's enough to tell whether an overtake
  happened, but not to place the crossing to the meter: a crossing less than ~20 m from a sector
  boundary can land on the other side. Pending improvement: project all positions onto the same
  reference track (MultiViewer's, which already defines the sectors).
- **VSC and safety car.** Laps under VSC count as clean passes if they don't overlap a sector
  yellow, and they lower the reference speed (the detector becomes more lenient).

## Validation with real data

### Barcelona 2026: same flag, one penalty

Session 11307, lap 40, yellow flag in sector 10 (turn 9) at 13:58:31 UTC. Nine cars went through
the sector under the flag before the virtual safety car (13:59:03). The stewards penalized
Colapinto with 10 s after the race (he dropped from P8 to P10) and reviewed Hamilton without
penalizing him. With F1_var's rule (`analysis/barcelona_2026.py`):

- **Colapinto:** 18.6 s of warning; over the reactable stretch he was 2.4% faster than his normal
  pace (only 12% of his clean laps were faster). Sent to review: matches the FIA.
- **Hamilton:** he was 1.5 s inside the sector when the flag came on (18% of the sector left to
  react): a surprise flag, left to human judgment. Matches the FIA.
- **Lawson:** 21 s of warning, 2 s behind Colapinto, 0.5% faster than his normal pace (36%). Sent
  to review; the FIA didn't note him. He was the one who inherited P8.
- **The other six** (Gasly, Russell, Antonelli, Norris, Verstappen, Bearman): slower than their
  normal pace (72 to 98%).

With the same penalty for Colapinto and Lawson, P8 to P10 would have been Lindblad, Colapinto,
Lawson. A fixed 2% threshold over the whole sector flags 5 of the 9; comparing them with their own
laps, over the reactable stretch, separates the two cases.

### Zandvoort 2026: all 4 penalized drivers found

Session 11353, 72 laps, 73 sector yellows. The stewards penalized four yellow flag infringements
and reviewed a fifth without a penalty. The detector produces 9 candidates:

- **Lap 1, turn 14.** Verstappen stopped and dropped from P7 to P22 in 10 seconds.
  - **Lindblad** (drive-through): detected, passes Gasly.
  - **Colapinto** (drive-through): detected, passes Tsunoda.
  - **Ocon** (no penalty): detected, passes Albon.

  All three as low-severity overtakes: car location confirms the pass under a double yellow on
  track, but according to the sector map (from 2021) slightly after the flagged zone.
- **Lap 54, sector 5** (the FIA announced it on lap 66; laps are the leader's).
  - **Lawson** (10 s): entered 0.7 s before the flag; over the stretch where he could react (52%
    of the sector) he was 1.3% faster than on his clean laps.
  - **Colapinto** (10 s): entered 0.1 s after; over the reactable stretch (70%) he was 1.5%
    faster.

  Both with medium severity. Lawson is just above the surprise-flag limit.
- **Not investigated by the FIA:** Sainz (lap 3, slowed 1.6% with 0.8 s of warning, medium) and
  three low-severity overtakes outside the zone according to the map (Bortoleto, Pérez and
  Antonelli).
- **Albon** is no longer a candidate: he entered 3.3 s before the flag and left the sector before
  he could react.

What this race taught us:

- **The flag is shown before the message.** The FIA timestamps the lap 1 infringements at
  13:04:49 UTC; the first double-yellow message in `race_control` is at 13:04:56. The times in
  parentheses in the stewards' messages are local time.
- **A yellow flag infringement isn't always about not slowing down.** On lap 1 everyone was 25%
  slower than on a clean lap; the infringement was overtaking.
- **The sector map matters.** With a map from another year, dismissing an overtake a few hundred
  meters from the flag as legal is too confident.

### Baku 2024: from 17 candidates to 4

Session 9598, dry, 51 laps. Of 20 yellow flag windows, 7 were before the start and 8 after the
chequered flag; 4 are left during the race.

- **v0: 17 candidates.** 15 were "overtakes" on Sainz and Pérez after their crash on lap 50: the
  others went past crashed cars.
- **v3: 4 candidates.**
  - **Bearman and Hamilton, lap 50, sector 3, single yellow,** with 34 s of warning: over the
    reactable stretch they slowed 1.7% and 1.6% (2% threshold), medium severity.
  - **Hamilton and Bearman passing Hülkenberg:** low severity. Car location puts the crossing at
    12:34:19, at lap fraction 0.253, about 180 m after the double-yellow zone, with a 2022 sector
    map.

  None of them appears in the stewards' messages during the race. Virtual safety car
  infringements (deployed at 12:34:38) by Hülkenberg, Verstappen, Ocon and Gasly do appear, to be
  investigated after the race. What was decided afterwards is in the FIA documents, which we
  haven't cross-checked yet.
