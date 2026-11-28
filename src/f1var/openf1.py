"""Cliente mínimo para la API pública de OpenF1 (https://openf1.org).

Los datos históricos (2023 en adelante) son gratuitos, salvo mientras hay una sesión en vivo:
en ese lapso OpenF1 restringe TODA la API (también las sesiones pasadas) a usuarios con key.
"""

from __future__ import annotations

import time
from collections import deque
from collections.abc import Iterable

import pandas as pd
import requests

BASE_URL = "https://api.openf1.org/v1"
DATE_COLUMNS = ("date", "date_start", "date_end")


class OpenF1Unavailable(RuntimeError):
    """OpenF1 rechazó el pedido (p. ej. 401 durante una sesión en vivo)."""


class RateLimiter:
    """Ventana deslizante: como mucho `per_minute` pedidos por minuto y `per_second` por segundo."""

    def __init__(self, per_second: int = 3, per_minute: int = 30) -> None:
        self.per_second, self.per_minute = per_second, per_minute
        self._sent: deque[float] = deque()

    def wait(self) -> None:
        while True:
            now = time.monotonic()
            while self._sent and now - self._sent[0] >= 60:
                self._sent.popleft()
            last_second = sum(1 for t in self._sent if now - t < 1)
            if len(self._sent) < self.per_minute and last_second < self.per_second:
                self._sent.append(now)
                return
            oldest = self._sent[0] if len(self._sent) >= self.per_minute else self._sent[-1]
            horizon = 60 if len(self._sent) >= self.per_minute else 1
            time.sleep(max(oldest + horizon - now, 0.05))


_DEFAULT_LIMITER = RateLimiter()


def to_frame(records: Iterable[dict]) -> pd.DataFrame:
    """Convierte la respuesta JSON en DataFrame y parsea las columnas de fecha a UTC."""
    df = pd.DataFrame(list(records))
    for col in DATE_COLUMNS:
        if col in df.columns:
            df[col] = pd.to_datetime(df[col], utc=True, format="ISO8601")
    return df


def _retry_after(resp: requests.Response, attempt: int) -> float:
    try:
        return max(float(resp.headers.get("Retry-After", "")), 1.0)
    except ValueError:
        return min(2 ** (attempt + 1), 60)


def fetch(
    endpoint: str,
    http: requests.Session | None = None,
    retries: int = 5,
    limiter: RateLimiter | None = _DEFAULT_LIMITER,
    **params,
) -> pd.DataFrame:
    """GET /v1/<endpoint> respetando el rate limit, con reintentos ante 429 y errores 5xx."""
    http = http or requests.Session()
    url = f"{BASE_URL}/{endpoint}"
    for attempt in range(retries):
        if limiter:
            limiter.wait()
        resp = http.get(url, params=params, timeout=60)
        if resp.status_code == 404:
            return pd.DataFrame()
        if resp.status_code in (401, 403):
            try:
                detail = resp.json().get("detail", resp.text)
            except ValueError:
                detail = resp.text
            raise OpenF1Unavailable(f"OpenF1 {endpoint} -> {resp.status_code}: {detail}")
        if resp.status_code == 429 or resp.status_code >= 500:
            time.sleep(_retry_after(resp, attempt))
            continue
        resp.raise_for_status()
        return to_frame(resp.json())
    raise RuntimeError(f"OpenF1 {endpoint} falló tras {retries} intentos: {params}")
