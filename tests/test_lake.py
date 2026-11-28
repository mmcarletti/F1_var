import json
from datetime import UTC, datetime

import pandas as pd
from test_detectors import synthetic_session

from f1var import cli, flags, lake, track
from f1var.detectors import yellow_flags

GENERATED = datetime(2026, 11, 28, 12, 0, tzinfo=UTC)


def _candidates():
    car, loc, laps, rc = synthetic_session({1: 1.0, 44: 0.85})
    tel = track.build_telemetry(car, loc, laps)
    return yellow_flags.detect(tel, flags.yellow_windows(rc), {2: (0.25, 0.5)})


def test_lake_frame_has_stable_ids_and_json_evidence():
    cands = _candidates()
    a = lake.to_lake_frame(cands, 9999, "Test Ring", GENERATED)
    b = lake.to_lake_frame(cands, 9999, "Test Ring", GENERATED)
    assert list(a.columns) == lake.LAKE_COLUMNS
    assert a["case_id"].tolist() == b["case_id"].tolist()  # mismo candidato, mismo id
    assert lake.to_lake_frame(cands, 1234, "Test Ring", GENERATED)["case_id"][0] != a["case_id"][0]
    assert a.loc[0, "driver_number"] == 1  # número real, no "Auto A"
    assert json.loads(a.loc[0, "evidence"])["lifted"] is False
    assert str(a["date"].dt.tz) == "UTC"


def test_write_local_partitioned_by_year_and_replaces_on_rerun(tmp_path):
    frame = lake.to_lake_frame(_candidates(), 9999, "Test Ring", GENERATED)
    path = lake.write_candidates(frame, str(tmp_path), 2024, 9999)
    assert path == str(tmp_path / "candidates/year=2024/9999.parquet")
    lake.write_candidates(frame, str(tmp_path), 2024, 9999)  # rerun: reemplaza, no duplica
    back = pd.read_parquet(path)
    assert len(back) == len(frame)
    assert back["case_id"].tolist() == frame["case_id"].tolist()


def test_session_info_falls_back_to_date_start():
    sessions = pd.DataFrame(
        [
            {
                "session_key": 9999,
                "circuit_short_name": "Test Ring",
                "date_start": pd.Timestamp("2024-06-01T13:00:00Z"),
            }
        ]
    )
    assert lake.session_info(sessions) == (9999, 2024, "Test Ring")


def test_cli_detect_writes_lake_with_real_numbers_even_when_blind(tmp_path):
    car, loc, laps, rc = synthetic_session({1: 1.0, 44: 0.85})
    session = tmp_path / "9999"
    session.mkdir()
    for name, df in {"car_data": car, "location": loc, "laps": laps, "race_control": rc}.items():
        df.to_parquet(session / f"{name}.parquet")
    pd.DataFrame(
        [
            {
                "session_key": 9999,
                "year": 2024,
                "circuit_short_name": "Test Ring",
                "date_end": pd.Timestamp("2024-06-01T14:00:00Z"),
            }
        ]
    ).to_parquet(session / "sessions.parquet")

    out = tmp_path / "candidates.csv"
    cli.main(
        [
            "detect",
            "--session-dir",
            str(session),
            "--out",
            str(out),
            "--blind-salt",
            "s",
            "--lake",
            str(tmp_path / "lake"),
        ]
    )

    stored = pd.read_parquet(tmp_path / "lake/candidates/year=2024/9999.parquet")
    assert list(stored.columns) == lake.LAKE_COLUMNS
    assert stored["driver_number"].dropna().isin([1, 44]).all()
    blind_csv = pd.read_csv(out)
    assert "case_id" not in blind_csv.columns
