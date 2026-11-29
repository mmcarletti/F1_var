"""Detector: desaceleración insuficiente bajo bandera amarilla.

Compara cada paso por la zona con amarilla contra los pasos "limpios" del mismo piloto por esa
misma zona (mediana de velocidad media). Los umbrales NO son los oficiales de la FIA (no son
públicos); son configurables y quedan registrados en cada candidato.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass

import pandas as pd

from f1var.detectors import CANDIDATE_COLUMNS


@dataclass(frozen=True)
class YellowThresholds:
    single_pct: float = 2.0  # reducción mínima de velocidad esperada con amarilla simple
    double_pct: float = 5.0  # ídem con doble amarilla
    lift_throttle: float = 90.0  # acelerador mínimo por debajo de esto = "levantó"
    min_reference_laps: int = 3
    min_flag_coverage: float = 0.5  # por debajo, la pasada casi no vio la bandera: severidad baja


def zone_passages(tel: pd.DataFrame, lo: float, hi: float) -> pd.DataFrame:
    frac = tel["lap_frac"]
    if hi > 1:  # sector que cruza la línea de control
        zone = tel[(frac >= lo) | (frac <= hi - 1)]
    else:
        zone = tel[(frac >= lo) & (frac <= hi)]
    return (
        zone.groupby(["driver_number", "lap_number"])
        .agg(
            start=("date", "min"),
            end=("date", "max"),
            mean_speed=("speed", "mean"),
            min_throttle=("throttle", "min"),
            max_brake=("brake", "max"),
            samples=("speed", "size"),
        )
        .reset_index()
    )


def _overlaps_any(passages: pd.DataFrame, windows: pd.DataFrame) -> pd.Series:
    mask = pd.Series(False, index=passages.index)
    for w in windows.itertuples(index=False):
        mask |= (passages["start"] <= w.end) & (passages["end"] >= w.start)
    return mask


def detect(
    tel: pd.DataFrame,
    windows: pd.DataFrame,
    ranges: dict[int, tuple[float, float]],
    thresholds: YellowThresholds | None = None,
    approx_zones: bool = False,
) -> pd.DataFrame:
    thresholds = thresholds or YellowThresholds()
    rows: list[dict] = []
    if tel.empty or windows.empty:
        return pd.DataFrame(columns=CANDIDATE_COLUMNS)

    for w in windows.itertuples(index=False):
        if w.sector not in ranges:
            continue
        lo, hi = ranges[w.sector]
        passages = zone_passages(tel, lo, hi)
        if passages.empty:
            continue
        flagged = passages[(passages["start"] <= w.end) & (passages["end"] >= w.start)]
        clean = passages[~_overlaps_any(passages, windows)]
        required = thresholds.double_pct if w.level == "DOUBLE YELLOW" else thresholds.single_pct

        for p in flagged.itertuples(index=False):
            ref = clean.loc[clean["driver_number"] == p.driver_number, "mean_speed"]
            if len(ref) < thresholds.min_reference_laps:
                continue
            ref_speed = float(ref.median())
            # Qué parte de sus propias vueltas limpias fue más rápida que esta pasada: 50 % es su
            # ritmo normal; cerca de 0 %, pasó con amarilla más rápido que casi siempre. Es más
            # robusto que un umbral fijo, porque la variación normal entre vueltas ya es de 2-3 %.
            own_faster_pct = float((ref > p.mean_speed).mean() * 100)
            reduction_pct = (ref_speed - p.mean_speed) / ref_speed * 100
            lifted = bool(p.min_throttle < thresholds.lift_throttle or p.max_brake > 0)
            if reduction_pct >= required:
                continue
            duration = (p.end - p.start).total_seconds()
            overlap = (min(p.end, w.end) - max(p.start, w.start)).total_seconds()
            coverage = max(overlap, 0.0) / duration if duration > 0 else 1.0
            if coverage < thresholds.min_flag_coverage:
                severity = "baja"
            else:
                severity = "media" if lifted else "alta"
            rows.append(
                {
                    "type": "yellow_flag_slowing",
                    "severity": severity,
                    "driver_number": int(p.driver_number),
                    "lap_number": int(p.lap_number),
                    "date": p.start,
                    "sector": int(w.sector),
                    "level": w.level,
                    "evidence": {
                        "mean_speed_kmh": round(float(p.mean_speed), 1),
                        "reference_speed_kmh": round(ref_speed, 1),
                        "reduction_pct": round(reduction_pct, 2),
                        "required_reduction_pct": required,
                        "lifted": lifted,
                        "min_throttle": float(p.min_throttle),
                        "max_brake": float(p.max_brake),
                        "reference_laps": int(len(ref)),
                        "own_laps_faster_pct": round(own_faster_pct, 1),
                        "flag_coverage": round(coverage, 2),
                        "zone_lap_frac": [lo, hi],
                        "zone_is_approximate": approx_zones,
                        "thresholds": asdict(thresholds),
                    },
                    "rule_note": (
                        "Posible falta de desaceleración bajo bandera amarilla. "
                        "Umbral configurable, no oficial: requiere revisión humana."
                    ),
                }
            )
    return pd.DataFrame(rows, columns=CANDIDATE_COLUMNS)
