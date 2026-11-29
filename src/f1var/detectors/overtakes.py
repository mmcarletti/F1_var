"""Detector: posible sobrepaso bajo bandera amarilla.

1. Busca ganancias de posición (`position`) mientras hay alguna amarilla activa.
2. Descarta las que se explican por una parada en boxes del auto superado, o porque ese auto se
   accidentó o se detuvo (pierde varias posiciones de golpe).
3. Si hay telemetría (`tel`, con `lap_number` y `lap_frac`), confirma con la ubicación: compara
   el avance de los dos autos (vuelta + fracción de vuelta) antes y después del cambio.
   - Si el que ganó la posición nunca quedó adelante, es un reacomodo del feed: se descarta.
   - Si lo pasó, busca dónde se cruzaron. Fuera de un sector con amarilla es un sobrepaso legal y
     se descarta; dentro, queda confirmado con severidad media.
   Sin telemetría, el candidato queda con severidad baja y `location_confirmed: false`.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from f1var.detectors import CANDIDATE_COLUMNS


def _progress(tel: pd.DataFrame, driver: int) -> pd.DataFrame:
    d = tel.loc[tel["driver_number"] == driver, ["date", "lap_number", "lap_frac"]]
    d = d.dropna().sort_values("date")
    return d.assign(progress=d["lap_number"] + d["lap_frac"])[["date", "progress", "lap_frac"]]


def _sector_of(frac: float, ranges: dict[int, tuple[float, float]]) -> int | None:
    for sector, (lo, hi) in ranges.items():
        if lo <= frac <= hi or (hi > 1 and (frac >= lo or frac <= hi - 1)):
            return sector
    return None


def gap_series(
    tel: pd.DataFrame, gainer: int, passed: int, lo: pd.Timestamp, hi: pd.Timestamp
) -> pd.DataFrame:
    """Avance de `gainer` y de `passed` en los instantes de las muestras de `gainer`.

    El avance de `passed` se interpola en esos instantes en vez de tomar su muestra más cercana:
    las dos series no están sincronizadas y, a 250 km/h, medio segundo de desfase son 35 m.
    """
    g, p = _progress(tel, gainer), _progress(tel, passed)
    g = g[(g["date"] >= lo) & (g["date"] <= hi)]
    if g.empty or len(p) < 2:
        return pd.DataFrame(columns=["date", "progress", "lap_frac", "p_progress"])
    tp = p["date"].astype("int64").to_numpy()
    tg = g["date"].astype("int64").to_numpy()
    inside = (tg >= tp[0]) & (tg <= tp[-1])
    g = g[inside].copy()
    g["p_progress"] = np.interp(tg[inside], tp, p["progress"].to_numpy())
    return g


def locate_pass(
    tel: pd.DataFrame,
    gainer: int,
    passed: int,
    at: pd.Timestamp,
    ranges: dict[int, tuple[float, float]],
    before_s: float = 30.0,
    after_s: float = 10.0,
) -> dict | None:
    """Dónde pasó `gainer` a `passed` cerca de `at`. None si no hay datos para decidirlo.

    Devuelve {"passed": False} si en la ubicación no hubo sobrepaso, o
    {"passed": True, "lap_frac": f, "sector": s, "date": t} con el punto del cruce.
    """
    lo, hi = at - pd.Timedelta(seconds=before_s), at + pd.Timedelta(seconds=after_s)
    both = gap_series(tel, gainer, passed, lo, hi)
    if len(both) < 2:
        return None
    ahead = both["progress"] > both["p_progress"]
    if not ahead.iloc[-1]:
        return {"passed": False}  # nunca quedó adelante: reacomodo del feed de posiciones
    if ahead.all():
        return {"passed": False}  # ya iba adelante: no hubo sobrepaso en este intervalo
    cross = both[ahead & ~ahead.shift(fill_value=True)].iloc[-1]
    frac = float(cross["lap_frac"])
    return {
        "passed": True,
        "lap_frac": round(frac, 4),
        "sector": _sector_of(frac, ranges),
        "date": cross["date"],
    }


def detect(
    position: pd.DataFrame,
    windows: pd.DataFrame,
    pit: pd.DataFrame | None = None,
    tel: pd.DataFrame | None = None,
    ranges: dict[int, tuple[float, float]] | None = None,
    match_window_s: float = 5.0,
    pit_tolerance_s: float = 60.0,
    incident_drop: int = 3,
    incident_window_s: float = 60.0,
    trust_sector_map: bool = True,
) -> pd.DataFrame:
    """`trust_sector_map=False` cuando el mapa de sectores es de otro año: un cruce fuera del
    sector con amarilla no se descarta, queda como candidato de severidad baja."""
    if position.empty or windows.empty:
        return pd.DataFrame(columns=CANDIDATE_COLUMNS)

    use_location = tel is not None and not tel.empty and bool(ranges)
    pos = position.sort_values("date").copy()
    pos["prev"] = pos.groupby("driver_number")["position"].shift()
    gains = pos[pos["position"] < pos["prev"]]
    rows: list[dict] = []

    for g in gains.itertuples(index=False):
        active = windows[(windows["start"] <= g.date) & (windows["end"] >= g.date)]
        if active.empty:
            continue
        near = pos[(pos["date"] - g.date).abs() <= pd.Timedelta(seconds=match_window_s)]
        # Una ganancia de k posiciones supera a k autos: los que estaban entre la posición nueva
        # y la anterior y perdieron posición (Colapinto en Zandvoort 2026: Verstappen y Tsunoda).
        losers = near[
            (near["prev"] >= g.position)
            & (near["prev"] < g.prev)
            & (near["position"] > near["prev"])
            & (near["driver_number"] != g.driver_number)
        ]
        passed_list = list(dict.fromkeys(int(d) for d in losers["driver_number"])) or [None]
        for passed in passed_list:
            row = _evaluate(
                g,
                passed,
                active,
                pos,
                pit,
                tel if use_location else None,
                ranges,
                pit_tolerance_s,
                incident_drop,
                incident_window_s,
                trust_sector_map,
            )
            if row is not None:
                rows.append(row)
    return pd.DataFrame(_drop_unmatched_duplicates(rows), columns=CANDIDATE_COLUMNS)


def _drop_unmatched_duplicates(rows: list[dict], within_s: float = 10.0) -> list[dict]:
    """Quita la ganancia sin auto superado identificado si el mismo piloto tiene, a menos de
    `within_s`, otra con auto superado: es el mismo sobrepaso visto en dos actualizaciones."""
    keep = []
    for r in rows:
        if r["evidence"]["passed_driver"] is None and any(
            o is not r
            and o["driver_number"] == r["driver_number"]
            and o["evidence"]["passed_driver"] is not None
            and abs((o["date"] - r["date"]).total_seconds()) <= within_s
            for o in rows
        ):
            continue
        keep.append(r)
    return keep


def _evaluate(
    g,
    passed,
    active,
    pos,
    pit,
    tel,
    ranges,
    pit_tolerance_s,
    incident_drop,
    incident_window_s,
    trust_sector_map,
) -> dict | None:
    """Candidato para la ganancia `g` sobre el auto `passed`, o None si se descarta."""
    if pit is not None and not pit.empty and passed is not None:
        pits = pit[pit["driver_number"] == passed]
        if ((pits["date"] - g.date).abs() <= pd.Timedelta(seconds=pit_tolerance_s)).any():
            return None

    # Si el auto "superado" pierde varias posiciones en poco tiempo, no fue un sobrepaso:
    # se accidentó o se detuvo y los demás lo pasaron (Bakú 2024, Sainz y Pérez, vuelta 50).
    if passed is not None:
        span = pd.Timedelta(seconds=incident_window_s)
        around = pos[
            (pos["driver_number"] == passed)
            & (pos["date"] >= g.date - span)
            & (pos["date"] <= g.date + span)
        ]
        if not around.empty and around["position"].max() - around["position"].min() >= (
            incident_drop
        ):
            return None

    yellow_sectors = sorted(int(s) for s in active["sector"])
    top = active.sort_values("level").iloc[-1]  # prioriza doble amarilla
    evidence = {
        "from_position": int(g.prev),
        "to_position": int(g.position),
        "passed_driver": passed,
        "active_yellow_sectors": yellow_sectors,
        "location_confirmed": False,
    }
    severity, sector, level = "baja", int(top["sector"]), top["level"]
    note = (
        "Ganancia de posición con amarilla activa. Falta confirmar que ocurrió "
        "dentro del sector con bandera (ubicación/video)."
    )

    if tel is not None and passed is not None:
        where = locate_pass(tel, int(g.driver_number), passed, g.date, ranges)
        if where is not None:
            if not where["passed"]:
                return None  # sin sobrepaso real: reacomodo del feed de posiciones
            evidence.update(
                pass_lap_frac=where["lap_frac"],
                pass_sector=where["sector"],
                pass_at=str(where["date"]),
            )
            if where["sector"] in yellow_sectors:
                sector = where["sector"]
                level = active.loc[active["sector"] == sector, "level"].sort_values().iloc[-1]
                severity = "media"
                evidence["location_confirmed"] = True
                note = (
                    "Sobrepaso confirmado con la ubicación dentro de un sector con amarilla. "
                    "Falta revisar el video (p. ej. si el otro auto estaba lento o con problemas)."
                )
            elif trust_sector_map:
                return None  # sobrepaso legal, fuera de la zona con bandera
            else:
                evidence["pass_outside_yellow_per_map"] = True
                note = (
                    "Sobrepaso real con amarilla activa, fuera del sector con bandera según un "
                    "mapa de sectores de otro año: el límite de la zona es dudoso. Revisar video."
                )

    return {
        "type": "overtake_under_yellow",
        "severity": severity,
        "driver_number": int(g.driver_number),
        "lap_number": None,
        "date": g.date,
        "sector": sector,
        "level": level,
        "evidence": evidence,
        "rule_note": note,
    }
