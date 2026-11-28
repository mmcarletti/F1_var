"""Descarga los datos de una sesión de OpenF1 a Parquet (local y, opcionalmente, S3)."""

from __future__ import annotations

import time
from pathlib import Path

import pandas as pd
import requests

from f1var.openf1 import fetch

SESSION_ENDPOINTS = ("sessions", "drivers", "laps", "race_control", "position", "pit")
PER_DRIVER_ENDPOINTS = ("car_data", "location")


def _write(df: pd.DataFrame, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    df.to_parquet(path, index=False)


def ingest_session(session_key: int, out_dir: Path, pause_s: float = 0.4) -> Path:
    """Baja todos los endpoints necesarios para los detectores. Devuelve el directorio."""
    dest = out_dir / str(session_key)
    http = requests.Session()
    frames: dict[str, pd.DataFrame] = {}

    for ep in SESSION_ENDPOINTS:
        frames[ep] = fetch(ep, http, session_key=session_key)
        _write(frames[ep], dest / f"{ep}.parquet")
        time.sleep(pause_s)

    if frames["drivers"].empty:
        raise ValueError(f"La sesión {session_key} no tiene pilotos en OpenF1")
    drivers = sorted(frames["drivers"]["driver_number"].dropna().astype(int).unique())

    # car_data y location son muy pesados: se piden piloto por piloto.
    for ep in PER_DRIVER_ENDPOINTS:
        parts = []
        for drv in drivers:
            parts.append(fetch(ep, http, session_key=session_key, driver_number=drv))
            time.sleep(pause_s)
        _write(pd.concat(parts, ignore_index=True), dest / f"{ep}.parquet")

    return dest


def upload_to_s3(local_dir: Path, s3_uri: str) -> None:
    """Sube el directorio de la sesión a s3://bucket/prefix/<session_key>/."""
    import boto3  # dependencia opcional: pip install f1var[aws]

    if not s3_uri.startswith("s3://"):
        raise ValueError("s3_uri debe empezar con s3://")
    bucket, _, prefix = s3_uri[5:].partition("/")
    s3 = boto3.client("s3")
    for file in local_dir.glob("*.parquet"):
        key = "/".join(p for p in (prefix.strip("/"), local_dir.name, file.name) if p)
        s3.upload_file(str(file), bucket, key)
