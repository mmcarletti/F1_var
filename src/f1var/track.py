"""Geometría de pista: posición relativa en la vuelta y zonas de sectores de comisarios."""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd
import yaml

CONFIG_DIR = Path(__file__).resolve().parents[2] / "config" / "circuits"


def add_lap_fraction(location: pd.DataFrame, laps: pd.DataFrame) -> pd.DataFrame:
    """Agrega lap_number y lap_frac (0..1, distancia recorrida en la vuelta / total)."""
    out = []
    for drv, loc in location.groupby("driver_number"):
        loc = loc.sort_values("date")
        dl = (
            laps.loc[laps["driver_number"] == drv, ["date_start", "lap_number"]]
            .dropna()
            .sort_values("date_start")
        )
        if dl.empty:
            continue
        loc = pd.merge_asof(loc, dl, left_on="date", right_on="date_start", direction="backward")
        loc = loc.dropna(subset=["lap_number"]).reset_index(drop=True)
        step = np.hypot(loc["x"].diff(), loc["y"].diff()).fillna(0.0)
        step[loc["lap_number"].ne(loc["lap_number"].shift())] = 0.0
        loc["dist"] = step.groupby(loc["lap_number"]).cumsum()
        total = loc.groupby("lap_number")["dist"].transform("max").replace(0, np.nan)
        loc["lap_frac"] = loc["dist"] / total
        out.append(loc.drop(columns=["date_start"]))
    if not out:
        return location.iloc[0:0].assign(lap_number=pd.Series(dtype=float), lap_frac=[])
    return pd.concat(out, ignore_index=True)


def build_telemetry(
    car_data: pd.DataFrame, location: pd.DataFrame, laps: pd.DataFrame
) -> pd.DataFrame:
    """Une posición (x, y) con velocidad/acelerador/freno por cercanía temporal."""
    loc = add_lap_fraction(location, laps)
    parts = []
    for drv, part in loc.groupby("driver_number"):
        car = car_data.loc[
            car_data["driver_number"] == drv, ["date", "speed", "throttle", "brake"]
        ].sort_values("date")
        merged = pd.merge_asof(
            part.sort_values("date"),
            car,
            on="date",
            direction="nearest",
            tolerance=pd.Timedelta("500ms"),
        )
        parts.append(merged)
    if not parts:
        return pd.DataFrame()
    return pd.concat(parts, ignore_index=True).dropna(subset=["speed", "lap_frac"])


def _circuit_path(circuit: str, config_dir: Path) -> Path:
    return config_dir / f"{circuit.lower().replace(' ', '_')}.yaml"


def sector_map_year(circuit: str | None, config_dir: Path = CONFIG_DIR) -> int | None:
    """Año del mapa de sectores de comisarios (MultiViewer puede devolver uno viejo)."""
    if not circuit or not _circuit_path(circuit, config_dir).exists():
        return None
    year = yaml.safe_load(_circuit_path(circuit, config_dir).read_text()).get("year")
    return int(year) if year is not None else None


def sector_ranges(
    circuit: str | None, n_sectors: int, config_dir: Path = CONFIG_DIR
) -> tuple[dict[int, tuple[float, float]], bool]:
    """Rangos (lap_frac) de cada sector de comisarios.

    Si existe config/circuits/<circuito>.yaml se usa ese mapeo (exacto). Si no, se reparte
    la vuelta en partes iguales y se devuelve approx=True para que quede marcado en la evidencia.
    """
    if circuit:
        path = _circuit_path(circuit, config_dir)
        if path.exists():
            data = yaml.safe_load(path.read_text())
            sectors = data["marshal_sectors"]
            return {int(k): (float(v[0]), float(v[1])) for k, v in sectors.items()}, False
    width = 1.0 / max(n_sectors, 1)
    return {i + 1: (i * width, (i + 1) * width) for i in range(n_sectors)}, True
