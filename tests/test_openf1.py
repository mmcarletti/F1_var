import pytest

from f1var import openf1


class FakeResponse:
    def __init__(self, status, payload=None, headers=None):
        self.status_code, self._payload, self.headers = status, payload, headers or {}
        self.text = str(payload)

    def json(self):
        return self._payload

    def raise_for_status(self):
        if self.status_code >= 400:
            raise RuntimeError(self.status_code)


class FakeSession:
    def __init__(self, responses):
        self.responses, self.calls = list(responses), 0

    def get(self, url, params=None, timeout=None):
        self.calls += 1
        return self.responses.pop(0)


def test_fetch_401_raises_clear_error():
    http = FakeSession([FakeResponse(401, {"detail": "Live F1 session in progress."})])
    with pytest.raises(openf1.OpenF1Unavailable, match="Live F1 session"):
        openf1.fetch("sessions", http, limiter=None, session_key=1)


def test_fetch_retries_429_using_retry_after(monkeypatch):
    slept = []
    monkeypatch.setattr(openf1.time, "sleep", slept.append)
    http = FakeSession(
        [
            FakeResponse(429, headers={"Retry-After": "7"}),
            FakeResponse(200, [{"date": "2024-07-01T12:00:00.123+00:00", "position": 3}]),
        ]
    )
    df = openf1.fetch("position", http, limiter=None, session_key=1)
    assert slept == [7.0]
    assert str(df["date"].dt.tz) == "UTC"


def test_rate_limiter_caps_requests_per_minute(monkeypatch):
    clock = [0.0]
    monkeypatch.setattr(openf1.time, "monotonic", lambda: clock[0])
    monkeypatch.setattr(openf1.time, "sleep", lambda s: clock.__setitem__(0, clock[0] + s))
    limiter = openf1.RateLimiter(per_second=3, per_minute=30)
    for _ in range(31):
        limiter.wait()
    # 30 entran en el primer minuto; el 31 tiene que esperar a que venza el primero.
    assert clock[0] >= 60


def test_marshal_sector_ranges_from_lengths():
    from f1var.circuits import marshal_sector_ranges

    # Cuadrado de 400 de perímetro: los marcadores en 0, 100 y 300.
    info = {
        "x": [0, 100, 100, 0],
        "y": [0, 0, 100, 100],
        "marshalSectors": [
            {"number": 2, "length": 100},
            {"number": 1, "length": 0},
            {"number": 3, "length": 300},
        ],
    }
    assert marshal_sector_ranges(info) == {1: [0.0, 0.25], 2: [0.25, 0.75], 3: [0.75, 1.0]}


def test_marshal_sector_wraps_when_first_marker_is_before_the_line():
    from f1var.circuits import marshal_sector_ranges

    # Bakú: el sector 1 arranca antes de la línea, así que cruza de 0,9 a 0,25.
    info = {
        "x": [0, 100, 100, 0],
        "y": [0, 0, 100, 100],
        "marshalSectors": [
            {"number": 2, "length": 100},
            {"number": 3, "length": 200},
            {"number": 1, "length": 360},
        ],
    }
    assert marshal_sector_ranges(info) == {2: [0.25, 0.5], 3: [0.5, 0.9], 1: [0.9, 1.25]}


def test_zone_passages_handles_sector_crossing_the_line():
    import pandas as pd

    from f1var.detectors.yellow_flags import zone_passages

    tel = pd.DataFrame(
        {
            "driver_number": [1] * 4,
            "lap_number": [2] * 4,
            "date": pd.to_datetime([f"2024-01-01T00:00:0{i}Z" for i in range(4)]),
            "lap_frac": [0.05, 0.5, 0.95, 0.2],
            "speed": [100.0, 300.0, 120.0, 140.0],
            "throttle": [100] * 4,
            "brake": [0] * 4,
        }
    )
    p = zone_passages(tel, 0.9, 1.1)  # [0.9, 1] + [0, 0.1]
    assert p.iloc[0]["samples"] == 2 and p.iloc[0]["mean_speed"] == 110.0
