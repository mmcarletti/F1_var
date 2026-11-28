"""Modo de revisión ciega: reemplaza pilotos por etiquetas neutras ("Auto A", "Auto B").

El mapeo real se guarda aparte (en el registro de auditoría sellado) y se revela recién
cuando el comisario registra su decisión.
"""

from __future__ import annotations

import hashlib
import string

import pandas as pd


def _label(i: int) -> str:
    letters = string.ascii_uppercase
    return "Auto " + (letters[i] if i < 26 else letters[i // 26 - 1] + letters[i % 26])


def blind_mapping(driver_numbers, salt: str) -> dict[int, str]:
    """Mapeo determinístico por sesión: el orden depende del salt, no del número ni del equipo."""
    unique = sorted({int(d) for d in driver_numbers if pd.notna(d)})
    order = sorted(unique, key=lambda d: hashlib.sha256(f"{salt}:{d}".encode()).hexdigest())
    return {d: _label(i) for i, d in enumerate(order)}


def blind_candidates(df: pd.DataFrame, salt: str) -> tuple[pd.DataFrame, dict[int, str]]:
    passed = [e.get("passed_driver") for e in df.get("evidence", []) if isinstance(e, dict)]
    mapping = blind_mapping(list(df.get("driver_number", [])) + passed, salt)
    out = df.copy()
    out["driver_number"] = out["driver_number"].map(mapping)

    def _blind_evidence(e):
        if isinstance(e, dict) and e.get("passed_driver") is not None:
            return {**e, "passed_driver": mapping[int(e["passed_driver"])]}
        return e

    if "evidence" in out:
        out["evidence"] = out["evidence"].map(_blind_evidence)
    return out.rename(columns={"driver_number": "car"}), mapping
