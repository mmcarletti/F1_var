"""Escritura de candidatos al data lake (Parquet particionado por año) para consultarlos en Athena.

Layout: <destino>/candidates/year=<año>/<session_key>.parquet

- Un archivo por sesión: volver a correr `detect` sobre la misma sesión lo reemplaza, así el
  lake no acumula duplicados.
- Siempre con los números de piloto reales. El modo ciego es para quien revisa; el cruce con
  las decisiones de la FIA y la auditoría necesitan la identidad.
- `case_id` es determinístico (hash de sesión, tipo, piloto, vuelta, sector y momento), así el
  mismo candidato tiene el mismo id en el lake, en la tabla de casos y en la auditoría. No va
  en el CSV ciego: con 20 pilotos, el hash se revierte probando todos.
"""

from __future__ import annotations

import hashlib
import json
import tempfile
from datetime import UTC, datetime
from pathlib import Path

import pandas as pd

from f1var import __version__

LAKE_COLUMNS = [
    "case_id",
    "session_key",
    "circuit",
    "type",
    "severity",
    "driver_number",
    "lap_number",
    "date",
    "sector",
    "level",
    "evidence",
    "rule_note",
    "detector_version",
    "generated_at",
]


def case_id(session_key: int, row) -> str:
    lap = "" if pd.isna(row["lap_number"]) else int(row["lap_number"])
    parts = [
        session_key,
        row["type"],
        int(row["driver_number"]),
        lap,
        int(row["sector"]),
        pd.Timestamp(row["date"]).isoformat(),
    ]
    return hashlib.sha256("|".join(map(str, parts)).encode()).hexdigest()[:16]


def session_info(sessions: pd.DataFrame) -> tuple[int, int, str | None]:
    """(session_key, año, circuito) desde sessions.parquet."""
    if sessions.empty:
        raise ValueError("sessions.parquet vacío: no se puede ubicar la sesión en el lake")
    row = sessions.iloc[0]
    year = row.get("year")
    if year is None or pd.isna(year):
        year = pd.Timestamp(row["date_start"]).year
    return int(row["session_key"]), int(year), row.get("circuit_short_name")


def to_lake_frame(
    candidates: pd.DataFrame,
    session_key: int,
    circuit: str | None,
    generated_at: datetime | None = None,
) -> pd.DataFrame:
    """Normaliza los candidatos al esquema de la tabla de Athena."""
    generated_at = generated_at or datetime.now(UTC)
    if candidates.empty:
        return pd.DataFrame(columns=LAKE_COLUMNS)
    df = candidates.copy()
    df["case_id"] = [case_id(session_key, r) for _, r in df.iterrows()]
    df["session_key"] = session_key
    df["circuit"] = circuit
    df["driver_number"] = df["driver_number"].astype("Int64")
    df["lap_number"] = pd.to_numeric(df["lap_number"], errors="coerce").astype("Int64")
    df["sector"] = df["sector"].astype("Int64")
    df["date"] = pd.to_datetime(df["date"], utc=True)
    df["evidence"] = df["evidence"].map(lambda e: json.dumps(e, default=str, sort_keys=True))
    df["detector_version"] = __version__
    df["generated_at"] = pd.Timestamp(generated_at).tz_convert("UTC")
    return df[LAKE_COLUMNS].reset_index(drop=True)


def lake_key(year: int, session_key: int) -> str:
    return f"candidates/year={year}/{session_key}.parquet"


def write_candidates(df: pd.DataFrame, dest: str, year: int, session_key: int) -> str:
    """Escribe en una carpeta local o en s3://bucket/prefijo. Devuelve la ruta final."""
    key = lake_key(year, session_key)
    # Athena lee timestamps de Parquet en micro/milisegundos, no en nanosegundos.
    opts = {"index": False, "coerce_timestamps": "us", "allow_truncated_timestamps": True}

    if not dest.startswith("s3://"):
        path = Path(dest) / key
        path.parent.mkdir(parents=True, exist_ok=True)
        df.to_parquet(path, **opts)
        return str(path)

    import boto3  # dependencia opcional: pip install f1var[aws]

    bucket, _, prefix = dest[5:].partition("/")
    s3_key = "/".join(p for p in (prefix.strip("/"), key) if p)
    with tempfile.TemporaryDirectory() as tmp:
        local = Path(tmp) / "candidates.parquet"
        df.to_parquet(local, **opts)
        boto3.client("s3").upload_file(str(local), bucket, s3_key)
    return f"s3://{bucket}/{s3_key}"
