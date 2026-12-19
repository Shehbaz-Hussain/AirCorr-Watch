"""Unit checks for AirCorr Watch risk_engine.py (no network needed)."""

import config
import risk_engine


def test_wetness_and_coating() -> None:
    wet_rec = {"ts": "2026-12-19T12:00", "T": 20.0, "RH": 85.0, "dew": 17.5, "precip": 0.0, "wind": 5.0, "so2": 20.0, "pm25": 40.0}
    w = risk_engine.evaluate_wetness(wet_rec, config)
    assert w["wet"] is True, f"Expected wet=True, got {w}"

    bad_rh = {"ts": "2026-12-19T13:00", "T": 20.0, "RH": 105.0, "dew": 17.0, "precip": 0.0, "wind": 5.0}
    v = risk_engine.validate_hour(bad_rh, config)
    assert v["has_bad_weather"] is True, f"Expected bad weather flag, got {v}"

    coat_ok, reasons = risk_engine.check_coating_hour(wet_rec, config)
    assert coat_ok is False and any("dew_margin" in r for r in reasons), f"Unexpected coating check: {coat_ok}, {reasons}"


def test_dry_window() -> None:
    records = [
        {"ts": f"2026-12-19T{h:02d}:00", "T": 25.0, "RH": 50.0, "dew": 14.0, "precip": 0.0, "wind": 5.0}
        for h in range(10, 16)
    ]
    windows = risk_engine.plan_windows(records, "coating", config)
    assert len(windows) == 1 and windows[0]["hours"] == 6, f"Unexpected windows: {windows}"


if __name__ == "__main__":
    test_wetness_and_coating()
    test_dry_window()
    print("ALL ENGINE TESTS PASSED")
