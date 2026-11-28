"""Reconstruye las ventanas de bandera amarilla a partir de los mensajes de dirección de carrera."""

from __future__ import annotations

import pandas as pd

YELLOW_FLAGS = ("YELLOW", "DOUBLE YELLOW")
SECTOR_CLEAR = ("CLEAR", "GREEN")
TRACK_RESET = ("CLEAR", "GREEN", "RED", "CHEQUERED")
WINDOW_COLUMNS = ["sector", "level", "start", "end"]


def _text(value) -> str:
    return value.upper().strip() if isinstance(value, str) else ""


def yellow_windows(race_control: pd.DataFrame, session_end=None) -> pd.DataFrame:
    """Devuelve una fila por intervalo [start, end] con amarilla activa en un sector.

    - Una amarilla que pasa a doble amarilla cierra el intervalo anterior y abre uno nuevo.
    - CLEAR/GREEN del sector cierran ese sector; CLEAR/GREEN/RED/CHEQUERED de pista cierran todos.
    """
    if race_control.empty:
        return pd.DataFrame(columns=WINDOW_COLUMNS)
    rc = race_control[race_control["category"].map(_text) == "FLAG"].sort_values("date")
    open_: dict[int, tuple[pd.Timestamp, str]] = {}
    rows: list[dict] = []

    def close(sector: int, at: pd.Timestamp) -> None:
        start, level = open_.pop(sector)
        rows.append({"sector": sector, "level": level, "start": start, "end": at})

    for r in rc.itertuples(index=False):
        flag, scope = _text(r.flag), _text(r.scope)
        if scope == "SECTOR" and pd.notna(r.sector):
            sector = int(r.sector)
            if flag in YELLOW_FLAGS:
                if sector in open_:
                    if open_[sector][1] == flag:
                        continue
                    close(sector, r.date)
                open_[sector] = (r.date, flag)
            elif flag in SECTOR_CLEAR and sector in open_:
                close(sector, r.date)
        elif scope == "TRACK" and flag in TRACK_RESET:
            for sector in list(open_):
                close(sector, r.date)

    end = session_end if session_end is not None else race_control["date"].max()
    chequered = _chequered_at(rc)
    if chequered is not None:
        end = min(end, chequered)
    for sector in list(open_):
        close(sector, end)
    windows = pd.DataFrame(rows, columns=WINDOW_COLUMNS)
    if chequered is not None and not windows.empty:
        # Lo que pasa después de la bandera a cuadros (vuelta de enfriamiento) no es carrera.
        windows = windows[windows["start"] < chequered].copy()
        windows["end"] = windows["end"].clip(upper=chequered)
    return windows.reset_index(drop=True)


def _chequered_at(flag_rows: pd.DataFrame):
    hits = flag_rows.loc[flag_rows["flag"].map(_text) == "CHEQUERED", "date"]
    return hits.min() if not hits.empty else None
