"""Detector: posible sobrepaso bajo bandera amarilla.

Usa los cambios de posición de OpenF1 mientras hay alguna amarilla activa y descarta los que
se explican por una parada en boxes. Los datos de posición no dicen DÓNDE fue el sobrepaso,
así que cada candidato queda con confianza baja hasta confirmarlo con ubicación o video.
"""

from __future__ import annotations

import pandas as pd

from f1var.detectors import CANDIDATE_COLUMNS


def detect(
    position: pd.DataFrame,
    windows: pd.DataFrame,
    pit: pd.DataFrame | None = None,
    match_window_s: float = 5.0,
    pit_tolerance_s: float = 60.0,
) -> pd.DataFrame:
    if position.empty or windows.empty:
        return pd.DataFrame(columns=CANDIDATE_COLUMNS)

    pos = position.sort_values("date").copy()
    pos["prev"] = pos.groupby("driver_number")["position"].shift()
    gains = pos[pos["position"] < pos["prev"]]
    rows: list[dict] = []

    for g in gains.itertuples(index=False):
        active = windows[(windows["start"] <= g.date) & (windows["end"] >= g.date)]
        if active.empty:
            continue
        near = pos[(pos["date"] - g.date).abs() <= pd.Timedelta(seconds=match_window_s)]
        losers = near[(near["prev"] == g.position) & (near["position"] > near["prev"])]
        passed = int(losers["driver_number"].iloc[0]) if len(losers) else None

        if pit is not None and not pit.empty and passed is not None:
            pits = pit[pit["driver_number"] == passed]
            if ((pits["date"] - g.date).abs() <= pd.Timedelta(seconds=pit_tolerance_s)).any():
                continue

        top = active.sort_values("level").iloc[-1]  # prioriza doble amarilla
        rows.append(
            {
                "type": "overtake_under_yellow",
                "severity": "baja",
                "driver_number": int(g.driver_number),
                "lap_number": None,
                "date": g.date,
                "sector": int(top["sector"]),
                "level": top["level"],
                "evidence": {
                    "from_position": int(g.prev),
                    "to_position": int(g.position),
                    "passed_driver": passed,
                    "active_yellow_sectors": sorted(int(s) for s in active["sector"]),
                    "location_confirmed": False,
                },
                "rule_note": (
                    "Ganancia de posición con amarilla activa. Falta confirmar que ocurrió "
                    "dentro del sector con bandera (ubicación/video)."
                ),
            }
        )
    return pd.DataFrame(rows, columns=CANDIDATE_COLUMNS)
