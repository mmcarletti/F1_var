"""Cliente mínimo para la API pública de OpenF1 (https://openf1.org).

Los datos históricos (2023 en adelante) son gratuitos; el tiempo real requiere suscripción.
"""

from __future__ import annotations

import time
from collections.abc import Iterable

import pandas as pd
import requests

BASE_URL = "https://api.openf1.org/v1"
DATE_COLUMNS = ("date", "date_start", "date_end")


def to_frame(records: Iterable[dict]) -> pd.DataFrame:
    """Convierte la respuesta JSON en DataFrame y parsea las columnas de fecha a UTC."""
    df = pd.DataFrame(list(records))
    for col in DATE_COLUMNS:
        if col in df.columns:
            df[col] = pd.to_datetime(df[col], utc=True, format="ISO8601")
    return df


def fetch(
    endpoint: str,
    http: requests.Session | None = None,
    retries: int = 4,
    **params,
) -> pd.DataFrame:
    """GET /v1/<endpoint> con reintentos ante rate limit (429) y errores 5xx."""
    http = http or requests.Session()
    url = f"{BASE_URL}/{endpoint}"
    for attempt in range(retries):
        resp = http.get(url, params=params, timeout=60)
        if resp.status_code == 404:
            return pd.DataFrame()
        if resp.status_code == 429 or resp.status_code >= 500:
            time.sleep(2**attempt)
            continue
        resp.raise_for_status()
        return to_frame(resp.json())
    raise RuntimeError(f"OpenF1 {endpoint} falló tras {retries} intentos: {params}")
