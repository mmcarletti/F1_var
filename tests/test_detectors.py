import numpy as np
import pandas as pd

from f1var import flags, track
from f1var.blind import blind_candidates
from f1var.detectors import overtakes, yellow_flags

T0 = pd.Timestamp("2024-06-01T13:00:00Z")
LAP_S = 90  # duración de cada vuelta sintética


def _ts(seconds: float) -> pd.Timestamp:
    return T0 + pd.Timedelta(seconds=seconds)


def synthetic_session(slowing: dict[int, float], laps: int = 6, yellow_lap: int = 5):
    """Dos autos dando vueltas en un círculo. En `yellow_lap` hay amarilla en el sector 2.

    slowing[driver] = factor de velocidad en la zona amarilla (1.0 = no levanta).
    """
    loc_rows, car_rows, lap_rows = [], [], []
    for drv, factor in slowing.items():
        for lap in range(1, laps + 1):
            start = (lap - 1) * LAP_S
            lap_rows.append({"driver_number": drv, "lap_number": lap, "date_start": _ts(start)})
            for i in range(LAP_S * 4):  # 4 Hz
                frac = i / (LAP_S * 4)
                t = start + i / 4
                in_zone = 0.25 <= frac <= 0.5 and lap == yellow_lap
                speed = 250.0 * (factor if in_zone else 1.0)
                throttle = 100.0 if not in_zone or factor >= 1.0 else 40.0
                angle = 2 * np.pi * frac
                loc_rows.append(
                    {
                        "driver_number": drv,
                        "date": _ts(t),
                        "x": 1000 * np.cos(angle),
                        "y": 1000 * np.sin(angle),
                    }
                )
                car_rows.append(
                    {
                        "driver_number": drv,
                        "date": _ts(t),
                        "speed": speed,
                        "throttle": throttle,
                        "brake": 0,
                    }
                )
    yellow_start = (yellow_lap - 1) * LAP_S + 10
    rc = pd.DataFrame(
        [
            {
                "date": _ts(yellow_start),
                "category": "Flag",
                "flag": "YELLOW",
                "scope": "Sector",
                "sector": 2,
            },
            {
                "date": _ts(yellow_lap * LAP_S - 10),
                "category": "Flag",
                "flag": "CLEAR",
                "scope": "Sector",
                "sector": 2,
            },
        ]
    )
    return pd.DataFrame(car_rows), pd.DataFrame(loc_rows), pd.DataFrame(lap_rows), rc


def test_yellow_windows_upgrade_and_track_clear():
    rc = pd.DataFrame(
        [
            {"date": _ts(0), "category": "Flag", "flag": "YELLOW", "scope": "Sector", "sector": 4},
            {
                "date": _ts(5),
                "category": "Flag",
                "flag": "DOUBLE YELLOW",
                "scope": "Sector",
                "sector": 4,
            },
            {"date": _ts(8), "category": "Flag", "flag": "YELLOW", "scope": "Sector", "sector": 7},
            {
                "date": _ts(20),
                "category": "Flag",
                "flag": "GREEN",
                "scope": "Track",
                "sector": None,
            },
        ]
    )
    w = flags.yellow_windows(rc)
    assert list(w["level"]) == ["YELLOW", "DOUBLE YELLOW", "YELLOW"]
    assert (w.loc[w["sector"] == 7, "end"] == _ts(20)).all()


def test_lap_fraction_on_circle():
    car, loc, laps, _ = synthetic_session({1: 1.0}, laps=2)
    out = track.add_lap_fraction(loc, laps)
    assert out["lap_frac"].between(0, 1).all()
    mid = out[(out["lap_number"] == 1)].iloc[len(out) // 4]
    assert abs(mid["lap_frac"] - 0.5) < 0.02


def test_yellow_detector_flags_only_driver_who_did_not_slow():
    car, loc, laps, rc = synthetic_session({1: 1.0, 44: 0.85})
    tel = track.build_telemetry(car, loc, laps)
    windows = flags.yellow_windows(rc)
    ranges = {2: (0.25, 0.5)}
    cands = yellow_flags.detect(tel, windows, ranges)
    assert list(cands["driver_number"]) == [1]
    ev = cands.iloc[0]["evidence"]
    assert ev["reduction_pct"] < 1 and ev["lifted"] is False
    assert cands.iloc[0]["severity"] == "alta"


def test_overtake_under_yellow_ignores_pit_stops():
    windows = pd.DataFrame([{"sector": 3, "level": "YELLOW", "start": _ts(100), "end": _ts(200)}])
    position = pd.DataFrame(
        [
            {"date": _ts(0), "driver_number": 1, "position": 2},
            {"date": _ts(0), "driver_number": 16, "position": 1},
            {"date": _ts(0), "driver_number": 4, "position": 3},
            {"date": _ts(150), "driver_number": 1, "position": 1},  # pasa a 16 con amarilla
            {"date": _ts(150), "driver_number": 16, "position": 2},
            {"date": _ts(300), "driver_number": 4, "position": 2},  # fuera de la ventana
            {"date": _ts(300), "driver_number": 16, "position": 3},
        ]
    )
    cands = overtakes.detect(position, windows)
    assert list(cands["driver_number"]) == [1]
    assert cands.iloc[0]["evidence"]["passed_driver"] == 16

    pit = pd.DataFrame([{"date": _ts(140), "driver_number": 16}])
    assert overtakes.detect(position, windows, pit).empty


def test_blind_mode_hides_driver_numbers():
    df = pd.DataFrame(
        [
            {"driver_number": 1, "evidence": {"passed_driver": 16}},
            {"driver_number": 44, "evidence": {}},
        ]
    )
    blinded, mapping = blind_candidates(df, salt="gp-2024-x")
    assert "driver_number" not in blinded
    assert set(blinded["car"]) <= set(mapping.values())
    assert blinded.iloc[0]["evidence"]["passed_driver"].startswith("Auto ")
    assert blind_candidates(df, salt="gp-2024-x")[1] == mapping  # determinístico
