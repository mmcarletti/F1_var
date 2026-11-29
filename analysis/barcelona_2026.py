"""Barcelona 2026 (sesión 11307): la amarilla del sector 10 pasada por el proceso de F1_var.

Uso:
    f1var ingest --session-key 11307 --out data/raw
    python analysis/barcelona_2026.py data/raw/11307 > barcelona_2026.json

1. Todas las pasadas por el sector 10 con la amarilla simple (13:58:31 UTC) y antes del virtual
   safety car (13:59:03), cada una comparada con las vueltas limpias del propio piloto, solo en el
   tramo en que podía reaccionar (bandera + 1 s) y con el tiempo de aviso que tuvo.
2. Revisión ciega: cada auto con una etiqueta neutra ("Auto A"...).
3. Una regla de revisión fija, decidida antes de ver identidades, aplicada igual a todos.
4. Lo que decidió la FIA y cómo queda la clasificación en cada escenario.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pandas as pd
import requests

from f1var import flags, track
from f1var.blind import blind_mapping
from f1var.detectors.yellow_flags import (
    _overlaps_any,
    _sector_pos,
    reactable_comparison,
    zone_passages,
)
from f1var.openf1 import fetch

SECTOR = 10
FLAG_AT = pd.Timestamp("2026-06-14T13:58:31Z")
VSC_AT = pd.Timestamp("2026-06-14T13:59:03Z")
BLIND_SALT = "barcelona-2026-sector-10"

# Regla de revisión, fija y pública. Decide a quién se revisa, no quién recibe sanción.
RULE = {
    "reaction_s": 1.0,  # lo que pasa antes de 1 s de bandera no se le puede exigir
    "min_reactable_share": 0.5,  # con menos de medio sector para reaccionar: bandera sorpresiva
    "max_own_laps_faster_pct": 50.0,  # se revisa si en ese tramo fue más rápido que su mediana
}

# Lo que decidieron los comisarios (race_control; la sanción a COL fue después de la carrera).
FIA = {
    43: ("sancionado", "10 s después de la carrera · infracción con amarilla (13:58:53 UTC)"),
    44: ("revisado", "Anotado y revisado, sin más investigación (13:58:31 UTC)"),
}
TOP = ["GAS", "COL", "LAW", "LIN", "BOR", "SAI"]  # del 7° al 12° en pista


def main(session_dir: Path) -> dict:
    rd = lambda n: pd.read_parquet(session_dir / f"{n}.parquet")  # noqa: E731
    drivers = rd("drivers").set_index("driver_number")
    names = drivers["name_acronym"].to_dict()
    sessions, rc = rd("sessions"), rd("race_control")
    windows = flags.yellow_windows(rc, sessions["date_end"].iloc[0])
    ranges, _ = track.sector_ranges("Catalunya", 16)
    tel = track.build_telemetry(rd("car_data"), rd("location"), rd("laps"))

    passages = zone_passages(tel, *ranges[SECTOR])
    clean = passages[~_overlaps_any(passages, windows)]
    hit = passages[(passages["start"] <= VSC_AT) & (passages["end"] >= FLAG_AT)].sort_values(
        "start"
    )
    labels = blind_mapping(hit["driver_number"], BLIND_SALT)

    cars = []
    lo, hi = ranges[SECTOR]
    for p in hit.itertuples():
        clean_laps = clean.loc[clean["driver_number"] == p.driver_number, "lap_number"].tolist()
        cmp = reactable_comparison(
            tel,
            clean_laps,
            int(p.driver_number),
            int(p.lap_number),
            lo,
            hi,
            FLAG_AT,
            p.start,
            RULE["reaction_s"],
        )
        # Distribución de sus vueltas limpias en el mismo tramo, respecto de su mediana
        mine = tel[tel["driver_number"] == p.driver_number]
        pos, width = _sector_pos(mine["lap_frac"], lo, hi)
        p0 = (cmp["reactable_from_lap_frac"] - lo) % 1.0
        seg = mine[(pos >= p0) & (pos <= width) & mine["lap_number"].isin(clean_laps)]
        refs = seg.groupby("lap_number")["speed"].mean()
        med = float(refs.median())
        surprise = cmp["reactable_share"] < RULE["min_reactable_share"]
        if surprise:
            status = "sorpresiva"
        elif cmp["own_laps_faster_pct"] < RULE["max_own_laps_faster_pct"]:
            status = "revisar"
        else:
            status = "no revisar"
        prev = passages[
            (passages["driver_number"] == p.driver_number)
            & (passages["lap_number"] == p.lap_number - 1)
        ]
        outcome, detail = FIA.get(
            int(p.driver_number), ("no anotado", "Sin mensaje de los comisarios")
        )
        cars.append(
            {
                "blind": labels[int(p.driver_number)],
                "driver": names[int(p.driver_number)],
                "team": drivers.loc[p.driver_number, "team_name"],
                "lap": int(p.lap_number),
                "entered": p.start.strftime("%H:%M:%S"),
                "warning_s": cmp["warning_s"],
                "reactable_share": cmp["reactable_share"],
                "speed_kmh": cmp["speed_kmh"],
                "own_median_kmh": cmp["reference_speed_kmh"],
                "vs_own_median_pct": cmp["reduction_pct"],
                "own_laps_faster_pct": cmp["own_laps_faster_pct"],
                "full_sector_vs_median_pct": round(
                    float(
                        (
                            ref_full := clean.loc[
                                clean["driver_number"] == p.driver_number, "mean_speed"
                            ].median()
                        )
                        - p.mean_speed
                    )
                    / ref_full
                    * 100,
                    2,
                ),
                "vs_previous_lap_pct": round(
                    float(
                        (prev["mean_speed"].iloc[0] - p.mean_speed)
                        / prev["mean_speed"].iloc[0]
                        * 100
                    ),
                    2,
                )
                if len(prev)
                else None,
                "clean_laps_vs_median_pct": [round((med - v) / med * 100, 2) for v in refs],
                "status": status,
                "rule_review": status == "revisar",
                "fia": outcome,
                "fia_detail": detail,
            }
        )

    # Clasificación: orden en pista e intervalos finales (OpenF1), del 7° al 12°
    iv = fetch("intervals", requests.Session(), session_key=int(sessions["session_key"].iloc[0]))
    last = iv.sort_values("date").groupby("driver_number").tail(1)
    last["drv"] = last["driver_number"].map(names)
    gap, track_order = 0.0, []
    for drv in TOP:
        interval = float(last.loc[last["drv"] == drv, "interval"].iloc[0])
        gap = 0.0 if not track_order else gap + interval
        track_order.append({"driver": drv, "gap_to_p7_s": round(gap, 3)})

    def classify(penalized: set[str]) -> list[str]:
        timed = [
            (r["gap_to_p7_s"] + (10 if r["driver"] in penalized else 0), r["driver"])
            for r in track_order
        ]
        return [d for _, d in sorted(timed)]

    reviewed = {c["driver"] for c in cars if c["rule_review"]}
    return {
        "session_key": 11307,
        "sector": SECTOR,
        "flag_at": "13:58:31",
        "vsc_at": "13:59:03",
        "rule": RULE,
        "cars": cars,
        "track_order": track_order,
        "scenarios": {
            "en_pista": [r["driver"] for r in track_order],
            "fia": classify({"COL"}),
            "regla_uniforme_todos_sancionados": classify(reviewed),
        },
        "reviewed_by_rule": sorted(reviewed),
    }


if __name__ == "__main__":
    print(json.dumps(main(Path(sys.argv[1])), ensure_ascii=False, indent=1))
