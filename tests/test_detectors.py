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


def test_windows_after_chequered_flag_are_dropped():
    rc = pd.DataFrame(
        [
            {"date": _ts(0), "category": "Flag", "flag": "YELLOW", "scope": "Sector", "sector": 3},
            {
                "date": _ts(30),
                "category": "Flag",
                "flag": "CHEQUERED",
                "scope": "Track",
                "sector": None,
            },
            # vuelta de enfriamiento: no es carrera
            {
                "date": _ts(60),
                "category": "Flag",
                "flag": "DOUBLE YELLOW",
                "scope": "Sector",
                "sector": 4,
            },
        ]
    )
    w = flags.yellow_windows(rc, session_end=_ts(600))
    assert list(w["sector"]) == [3]
    assert w.iloc[0]["end"] == _ts(30)


def test_overtake_ignores_passing_a_crashed_car():
    windows = pd.DataFrame([{"sector": 3, "level": "YELLOW", "start": _ts(0), "end": _ts(300)}])
    rows = [
        {"date": _ts(0), "driver_number": 55, "position": 4},
        {"date": _ts(0), "driver_number": 63, "position": 5},
        {"date": _ts(0), "driver_number": 1, "position": 6},
        {"date": _ts(0), "driver_number": 14, "position": 7},
        # 55 se accidenta: todos lo pasan y cae al fondo en segundos
        {"date": _ts(10), "driver_number": 63, "position": 4},
        {"date": _ts(10), "driver_number": 55, "position": 5},
        {"date": _ts(12), "driver_number": 1, "position": 5},
        {"date": _ts(12), "driver_number": 55, "position": 6},
        {"date": _ts(14), "driver_number": 14, "position": 6},
        {"date": _ts(14), "driver_number": 55, "position": 7},
    ]
    assert overtakes.detect(pd.DataFrame(rows), windows).empty


def _tel_two_cars(gainer_offset_before, gainer_offset_after):
    """Dos autos sobre la vuelta 3: el 7 a velocidad constante y el 8 que cambia de offset."""
    rows = []
    for i in range(0, 41):
        t = _ts(i)
        rows.append({"driver_number": 7, "date": t, "lap_number": 3, "lap_frac": 0.30 + 0.01 * i})
        off = gainer_offset_before if i < 20 else gainer_offset_after
        rows.append(
            {"driver_number": 8, "date": t, "lap_number": 3, "lap_frac": 0.30 + 0.01 * i + off}
        )
    return pd.DataFrame(rows)


def _gain_of_8_over_7():
    return pd.DataFrame(
        [
            {"date": _ts(0), "driver_number": 7, "position": 3},
            {"date": _ts(0), "driver_number": 8, "position": 4},
            {"date": _ts(25), "driver_number": 8, "position": 3},
            {"date": _ts(25), "driver_number": 7, "position": 4},
        ]
    )


WIN = pd.DataFrame([{"sector": 5, "level": "YELLOW", "start": _ts(0), "end": _ts(60)}])


def test_overtake_confirmed_by_location_inside_yellow_sector():
    ranges = {4: (0.0, 0.45), 5: (0.45, 0.6), 6: (0.6, 1.0)}
    tel = _tel_two_cars(-0.005, +0.005)  # 8 pasa a 7 en el segundo 20, en lap_frac ~0.5
    c = overtakes.detect(_gain_of_8_over_7(), WIN, tel=tel, ranges=ranges)
    assert len(c) == 1
    ev = c.iloc[0]["evidence"]
    assert ev["location_confirmed"] is True and ev["pass_sector"] == 5
    assert c.iloc[0]["severity"] == "media"


def test_overtake_outside_yellow_sector_is_legal():
    ranges = {4: (0.0, 0.45), 5: (0.45, 0.6), 6: (0.6, 1.0)}
    win = pd.DataFrame([{"sector": 6, "level": "YELLOW", "start": _ts(0), "end": _ts(60)}])
    tel = _tel_two_cars(-0.005, +0.005)  # el cruce es en el sector 5, la amarilla en el 6
    assert overtakes.detect(_gain_of_8_over_7(), win, tel=tel, ranges=ranges).empty


def test_position_feed_shuffle_without_real_pass_is_dropped():
    ranges = {4: (0.0, 0.45), 5: (0.45, 0.6), 6: (0.6, 1.0)}
    tel = _tel_two_cars(-0.005, -0.005)  # el 8 nunca queda adelante
    assert overtakes.detect(_gain_of_8_over_7(), WIN, tel=tel, ranges=ranges).empty


def test_multi_position_gain_evaluates_each_passed_car():
    # 8 gana dos posiciones: supera a 5 (que se accidenta y cae al fondo) y a 6 (sobrepaso real)
    windows = pd.DataFrame([{"sector": 3, "level": "YELLOW", "start": _ts(0), "end": _ts(60)}])
    rows = [
        {"date": _ts(0), "driver_number": 5, "position": 1},
        {"date": _ts(0), "driver_number": 6, "position": 2},
        {"date": _ts(0), "driver_number": 8, "position": 3},
        {"date": _ts(0), "driver_number": 9, "position": 4},
        {"date": _ts(0), "driver_number": 10, "position": 5},
        {"date": _ts(10), "driver_number": 8, "position": 1},
        {"date": _ts(10), "driver_number": 5, "position": 2},
        {"date": _ts(10), "driver_number": 6, "position": 3},
        {"date": _ts(12), "driver_number": 5, "position": 5},
    ]
    c = overtakes.detect(pd.DataFrame(rows), windows)
    assert [e["passed_driver"] for e in c["evidence"]] == [6]


def test_untrusted_sector_map_keeps_pass_outside_yellow_as_low():
    ranges = {4: (0.0, 0.45), 5: (0.45, 0.6), 6: (0.6, 1.0)}
    win = pd.DataFrame([{"sector": 6, "level": "YELLOW", "start": _ts(0), "end": _ts(60)}])
    tel = _tel_two_cars(-0.005, +0.005)  # cruce en el sector 5, amarilla en el 6
    c = overtakes.detect(_gain_of_8_over_7(), win, tel=tel, ranges=ranges, trust_sector_map=False)
    assert len(c) == 1 and c.iloc[0]["severity"] == "baja"
    assert c.iloc[0]["evidence"]["pass_outside_yellow_per_map"] is True


def test_passage_mostly_before_the_flag_is_low_severity():
    car, loc, laps, rc = synthetic_session({1: 1.0, 44: 0.85})
    tel = track.build_telemetry(car, loc, laps)
    windows = flags.yellow_windows(rc)
    ranges = {2: (0.25, 0.5)}
    # la bandera aparece casi al final de la pasada del auto 1 por el sector
    first = yellow_flags.detect(tel, windows, ranges).iloc[0]
    passage_end = pd.Timestamp(first["date"]) + pd.Timedelta(seconds=LAP_S * 0.25)
    late = windows.assign(start=passage_end - pd.Timedelta(seconds=2))
    c = yellow_flags.detect(tel, late, ranges)
    assert c.iloc[0]["evidence"]["flag_coverage"] < 0.5
    assert c.iloc[0]["severity"] == "baja"


def test_evidence_ranks_passage_against_own_clean_laps():
    car, loc, laps, rc = synthetic_session({1: 1.0, 44: 0.85})
    tel = track.build_telemetry(car, loc, laps)
    c = yellow_flags.detect(tel, flags.yellow_windows(rc), {2: (0.25, 0.5)})
    pct = c.iloc[0]["evidence"]["own_laps_faster_pct"]
    assert 0 <= pct <= 100


def test_surprise_flag_when_flag_appears_with_car_inside_the_sector():
    car, loc, laps, rc = synthetic_session({1: 1.0, 44: 0.85})
    tel = track.build_telemetry(car, loc, laps)
    windows = flags.yellow_windows(rc)
    ranges = {2: (0.25, 0.5)}
    first = yellow_flags.detect(tel, windows, ranges).iloc[0]
    # La bandera se enciende con el auto 1 a tres cuartos del sector
    late = windows.assign(start=pd.Timestamp(first["date"]) + pd.Timedelta(seconds=LAP_S * 0.18))
    ev = yellow_flags.detect(tel, late, ranges).iloc[0]["evidence"]
    assert ev["warning_s"] < 0
    assert ev["surprise_flag"] is True and ev["reactable_share"] < 0.5


def test_warning_time_and_full_reactable_sector_when_flag_was_already_on():
    car, loc, laps, rc = synthetic_session({1: 1.0, 44: 0.85})
    tel = track.build_telemetry(car, loc, laps)
    c = yellow_flags.detect(tel, flags.yellow_windows(rc), {2: (0.25, 0.5)})
    ev = c.iloc[0]["evidence"]
    assert ev["warning_s"] > 0
    assert ev["surprise_flag"] is False and ev["reactable_share"] > 0.9
