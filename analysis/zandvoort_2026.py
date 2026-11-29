"""Datos de los gráficos del informe para Zandvoort 2026 (sesión 11353).

Uso:
    f1var ingest --session-key 11353 --out data/raw
    python analysis/zandvoort_2026.py data/raw/11353 > zandvoort_2026.json

Produce tres conjuntos:
- candidates: los candidatos del detector, cada uno con lo que decidió la FIA.
- lap54_sector5: reducción de velocidad de cada pasada por el sector 5 con la amarilla de la
  vuelta 54 (14:44 UTC; la FIA la comunicó en la 66), medida como el detector: solo en el tramo
  en que podía reaccionar (bandera + 1 s), con el tiempo de aviso de cada auto.
- lap1_positions: posición (feed de cronometraje) de los seis autos involucrados en la vuelta 1,
  con las ventanas de doble amarilla y la hora de la infracción según la FIA. Se usa el feed y
  no la distancia por ubicación: restar fracciones de vuelta de dos autos tiene un error de
  10 a 20 m, porque el ruido de GPS se acumula distinto en cada uno.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pandas as pd

from f1var import flags, track
from f1var.cli import run_detectors
from f1var.detectors.yellow_flags import (
    YellowThresholds,
    _overlaps_any,
    reactable_comparison,
    zone_passages,
)

UTC = "2026-08-23T{}Z"

# Lo que decidieron los comisarios (mensajes de race_control, horas convertidas a UTC).
FIA = {
    (41, "lap1"): ("sancionado", "Drive-through · infracción con amarilla"),
    (43, "lap1"): ("sancionado", "Drive-through · infracción con amarilla"),
    (31, "lap1"): ("revisado", "Revisado, sin más investigación"),
    (43, "lap54"): ("sancionado", "10 s · infracción con amarilla"),
    (30, "lap54"): ("sancionado", "10 s · infracción con amarilla"),
}
LAP1_PAIRS = [(41, 10), (43, 22), (31, 23)]  # (quien pasa, a quién)
LAP1_FIA_TIME = {41: "13:04:49", 43: "13:04:50", 31: "13:04:54"}


def _ts(hms: str) -> pd.Timestamp:
    return pd.Timestamp(UTC.format(hms))


def main(session_dir: Path) -> dict:
    rd = lambda n: pd.read_parquet(session_dir / f"{n}.parquet")  # noqa: E731
    names = rd("drivers").set_index("driver_number")["name_acronym"].to_dict()
    sessions, rc, laps = rd("sessions"), rd("race_control"), rd("laps")
    windows = flags.yellow_windows(rc, sessions["date_end"].iloc[0])
    ranges, _ = track.sector_ranges("Zandvoort", 18)
    tel = track.build_telemetry(rd("car_data"), rd("location"), laps)

    # 1. candidatos y decisión de la FIA
    cands = []
    for c in run_detectors(session_dir).itertuples(index=False):
        moment = (
            "lap1" if c.date < _ts("13:10:00") else ("lap54" if c.date > _ts("14:40:00") else "")
        )
        outcome, detail = FIA.get(
            (int(c.driver_number), moment), ("no investigado", "Sin mensaje de los comisarios")
        )
        ev = c.evidence
        cands.append(
            {
                "time": c.date.strftime("%H:%M:%S"),
                "driver": names[int(c.driver_number)],
                "type": "sobrepaso" if c.type.startswith("overtake") else "no redujo",
                "severity": c.severity,
                "sector": int(c.sector),
                "level": c.level,
                "passed": names.get(ev.get("passed_driver")),
                "reduction_pct": ev.get("reduction_pct"),
                "outcome": outcome,
                "fia": detail,
            }
        )

    # 2. vuelta 54: todas las pasadas por el sector 5 que coincidieron con la amarilla
    lo, hi = ranges[5]
    passages = zone_passages(tel, lo, hi)
    clean = passages[~_overlaps_any(passages, windows)]
    w5 = windows[(windows["sector"] == 5) & (windows["start"] >= _ts("14:40:00"))]
    lap54 = []
    thresholds = YellowThresholds()
    for w in w5.itertuples():
        hit = passages[(passages["start"] <= w.end) & (passages["end"] >= w.start)]
        for p in hit.itertuples():
            clean_laps = clean.loc[clean["driver_number"] == p.driver_number, "lap_number"].tolist()
            cmp = reactable_comparison(
                tel,
                clean_laps,
                int(p.driver_number),
                int(p.lap_number),
                lo,
                hi,
                w.start,
                p.start,
                thresholds.reaction_s,
            )
            reactable = cmp["reactable_share"] > 0
            lap54.append(
                {
                    "driver": names[int(p.driver_number)],
                    "level": w.level,
                    "start": p.start.strftime("%H:%M:%S"),
                    "warning_s": cmp["warning_s"],
                    "reactable_share": cmp["reactable_share"],
                    "surprise": reactable
                    and cmp["reactable_share"] < thresholds.min_reactable_share,
                    "reduction_pct": cmp.get("reduction_pct"),
                    "own_laps_faster_pct": cmp.get("own_laps_faster_pct"),
                    "mean_kmh": cmp.get("speed_kmh"),
                    "ref_kmh": cmp.get("reference_speed_kmh"),
                    "outcome": FIA.get((int(p.driver_number), "lap54"), ("no investigado",))[0],
                }
            )

    # 3. vuelta 1: posiciones de los autos involucrados según el feed de cronometraje
    t0, t1 = _ts("13:04:40"), _ts("13:05:15")
    pos = rd("position").sort_values("date")
    involved = [d for pair in LAP1_PAIRS for d in pair]
    lap1 = []
    for drv in involved:
        mine = pos[pos["driver_number"] == drv]
        before = mine[mine["date"] <= t0].tail(1)
        during = mine[(mine["date"] > t0) & (mine["date"] <= t1)]
        steps = [[0.0, int(before["position"].iloc[0])]] if len(before) else []
        steps += [
            [round((r.date - t0).total_seconds(), 2), int(r.position)] for r in during.itertuples()
        ]
        gainer = drv in LAP1_FIA_TIME
        lap1.append(
            {
                "driver": names[drv],
                "role": FIA[(drv, "lap1")][0] if gainer else "superado",
                "fia_time": LAP1_FIA_TIME.get(drv),
                "steps": steps,
            }
        )
    wl1 = windows[(windows["start"] <= t1) & (windows["end"] >= t0)]
    lap1_windows = [
        {
            "sector": int(w.sector),
            "level": w.level,
            "from_s": round((max(w.start, t0) - t0).total_seconds(), 1),
            "to_s": round((min(w.end, t1) - t0).total_seconds(), 1),
        }
        for w in wl1.itertuples()
    ]
    return {
        "session_key": 11353,
        "candidates": cands,
        "lap54_sector5": {
            "required_single": thresholds.single_pct,
            "required_double": thresholds.double_pct,
            "rows": lap54,
        },
        "lap1_positions": {
            "t0": "13:04:40",
            "pairs": [[names[a], names[b]] for a, b in LAP1_PAIRS],
            "series": lap1,
            "windows": lap1_windows,
        },
    }


if __name__ == "__main__":
    print(json.dumps(main(Path(sys.argv[1])), ensure_ascii=False, indent=1))
