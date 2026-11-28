"""Genera config/circuits/<circuito>.yaml con el mapeo real de los sectores de comisarios.

Fuente: la API de circuitos de MultiViewer (la misma que usa FastF1 en `get_circuit_info()`).
Cada marshal sector trae `length`, la distancia en decímetros desde la línea de control medida
sobre la polilínea del circuito (`x`, `y`). La fracción de vuelta de cada límite es
length / largo total de la polilínea, que es lo que usa `track.sector_ranges`.

Los `circuit_key` son los del livetiming de F1, los mismos que devuelve OpenF1 en sessions.
"""

from __future__ import annotations

from pathlib import Path

import numpy as np
import requests
import yaml

MULTIVIEWER_URL = "https://api.multiviewer.app/api/v1/circuits/{key}/{year}"


def fetch_circuit(circuit_key: int, year: int) -> dict:
    resp = requests.get(
        MULTIVIEWER_URL.format(key=circuit_key, year=year),
        headers={"User-Agent": "f1var"},
        timeout=30,
    )
    resp.raise_for_status()
    return resp.json()


def marshal_sector_ranges(info: dict) -> dict[int, list[float]]:
    """{sector: [lap_frac_inicio, lap_frac_fin]} a partir de la respuesta de MultiViewer."""
    x, y = np.asarray(info["x"], float), np.asarray(info["y"], float)
    total = float(np.hypot(np.diff(x), np.diff(y)).sum() + np.hypot(x[-1] - x[0], y[-1] - y[0]))
    sectors = sorted(info["marshalSectors"], key=lambda m: m["length"])
    starts = [min(m["length"] / total, 1.0) for m in sectors]
    # El último sector termina donde empieza el primero, una vuelta después. Si el primer
    # marcador no está en la línea (Bakú: el sector 1 arranca en 0,9915), el último sector
    # cruza la línea y su fin queda > 1: [0.9915, 1.031] = [0.9915, 1] + [0, 0.031].
    ends = starts[1:] + [starts[0] + 1.0]
    return {
        int(m["number"]): [round(s, 4), round(e, 4)]
        for m, s, e in zip(sectors, starts, ends, strict=True)
    }


def write_circuit_yaml(info: dict, name: str, config_dir: Path) -> Path:
    ranges = marshal_sector_ranges(info)
    path = config_dir / f"{name.lower().replace(' ', '_')}.yaml"
    header = (
        f"# {info.get('circuitName')} ({info.get('year')}), circuit_key {info.get('circuitKey')}.\n"
        "# Generado con `f1var circuit` desde la API de circuitos de MultiViewer.\n"
        "# lap_frac 0 = línea de control. Cada sector va desde su marcador hasta el siguiente.\n"
        "# Si la FIA cambia los sectores de un año a otro, regenerar con el año correcto.\n"
    )
    body = {
        "circuit_key": int(info["circuitKey"]),
        "year": int(info["year"]),
        "source": "api.multiviewer.app",
        "marshal_sectors": ranges,
    }
    config_dir.mkdir(parents=True, exist_ok=True)
    path.write_text(header + yaml.safe_dump(body, sort_keys=False, default_flow_style=None))
    return path
