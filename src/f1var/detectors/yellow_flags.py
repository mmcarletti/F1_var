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
    reaction_s: float = 1.0  # tiempo de reacción: lo que pasa antes no se le puede exigir
    min_reactable_share: float = 0.5  # menos de la mitad del sector para reaccionar: sorpresiva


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


def _sector_pos(frac: pd.Series, lo: float, hi: float) -> tuple[pd.Series, float]:
    """Posición dentro del sector (0 = inicio) y ancho del sector (cruza la línea si hace falta)."""
    return (frac - lo) % 1.0, hi - lo


def reactable_comparison(
    tel: pd.DataFrame,
    clean_laps: list[int],
    driver: int,
    lap: int,
    lo: float,
    hi: float,
    flag_start: pd.Timestamp,
    passage_start: pd.Timestamp,
    reaction_s: float = 1.0,
) -> dict:
    """Compara la pasada con amarilla solo en el tramo en que el piloto podía reaccionar.

    El tramo reaccionable va desde que la bandera lleva `reaction_s` mostrada (o desde la entrada
    al sector, si la bandera ya estaba) hasta el final del sector. Se compara contra ese mismo
    tramo en las vueltas limpias del piloto. Si la bandera se encendió con el auto ya adentro del
    sector, el tramo es más corto y la comparación, más justa que medir el sector entero.
    """
    mine = tel[tel["driver_number"] == driver]
    pos, width = _sector_pos(mine["lap_frac"], lo, hi)
    mine = mine.assign(pos=pos)[pos <= width]
    me = mine[mine["lap_number"] == lap].sort_values("date")
    t_ok = flag_start + pd.Timedelta(seconds=reaction_s)
    seg = me[me["date"] >= t_ok]
    out = {"warning_s": round((passage_start - flag_start).total_seconds(), 1)}
    if seg.empty or not clean_laps:
        return {**out, "reactable_share": 0.0}
    p0 = float(seg["pos"].min())
    speed = float(seg["speed"].mean())
    refs = (
        mine[mine["lap_number"].isin(clean_laps) & (mine["pos"] >= p0)]
        .groupby("lap_number")["speed"]
        .mean()
    )
    if refs.empty:
        return {**out, "reactable_share": 0.0}
    ref = float(refs.median())
    return {
        **out,
        "reactable_share": round((width - p0) / width, 2),
        "reactable_from_lap_frac": round((lo + p0) % 1.0, 4),
        "speed_kmh": round(speed, 1),
        "reference_speed_kmh": round(ref, 1),
        "reduction_pct": round((ref - speed) / ref * 100, 2),
        # Qué parte de sus propias vueltas limpias fue más rápida en ese mismo tramo: 50 % es su
        # ritmo normal; cerca de 0 %, pasó con amarilla más rápido que casi siempre. Es más robusto
        # que un umbral fijo, porque la variación normal entre vueltas ya es de 2-3 %.
        "own_laps_faster_pct": round(float((refs > speed).mean() * 100), 1),
        "reference_laps": int(len(refs)),
    }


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
            clean_laps = clean.loc[clean["driver_number"] == p.driver_number, "lap_number"].tolist()
            if len(clean_laps) < thresholds.min_reference_laps:
                continue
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
            cmp["warning_s"] = round((p.start - w.start).total_seconds(), 1)
            if cmp["reactable_share"] == 0.0:
                continue  # salió del sector antes de poder reaccionar: no se le puede exigir nada
            if cmp["reduction_pct"] >= required:
                continue
            ref_full = float(
                clean.loc[clean["driver_number"] == p.driver_number, "mean_speed"].median()
            )
            lifted = bool(p.min_throttle < thresholds.lift_throttle or p.max_brake > 0)
            duration = (p.end - p.start).total_seconds()
            overlap = (min(p.end, w.end) - max(p.start, w.start)).total_seconds()
            coverage = max(overlap, 0.0) / duration if duration > 0 else 1.0
            surprise = cmp["reactable_share"] < thresholds.min_reactable_share
            if surprise:
                severity = "baja"
                note = (
                    "Bandera sorpresiva: se encendió con el auto ya en el sector y quedó menos de "
                    "la mitad para reaccionar. No se compara con la misma vara: criterio humano."
                )
            else:
                severity = "media" if lifted else "alta"
                note = (
                    "Posible falta de desaceleración bajo bandera amarilla, medida en el tramo en "
                    "que podía reaccionar. Umbral configurable, no oficial: "
                    "requiere revisión humana."
                )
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
                        "mean_speed_kmh": cmp["speed_kmh"],
                        "reference_speed_kmh": cmp["reference_speed_kmh"],
                        "reduction_pct": cmp["reduction_pct"],
                        "required_reduction_pct": required,
                        "own_laps_faster_pct": cmp["own_laps_faster_pct"],
                        "warning_s": cmp["warning_s"],
                        "reactable_share": cmp["reactable_share"],
                        "surprise_flag": surprise,
                        "full_sector_reduction_pct": round(
                            (ref_full - p.mean_speed) / ref_full * 100, 2
                        ),
                        "flag_coverage": round(coverage, 2),
                        "lifted": lifted,
                        "min_throttle": float(p.min_throttle),
                        "max_brake": float(p.max_brake),
                        "reference_laps": cmp["reference_laps"],
                        "zone_lap_frac": [lo, hi],
                        "zone_is_approximate": approx_zones,
                        "thresholds": asdict(thresholds),
                    },
                    "rule_note": note,
                }
            )
    return pd.DataFrame(rows, columns=CANDIDATE_COLUMNS)
