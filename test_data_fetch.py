
"""Regression tests for AirCorr Watch data fetching and SQLite recovery."""

import os
import tempfile
import unittest
from unittest.mock import patch

import data_fetch


class TestForecastRecovery(unittest.TestCase):

    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.db_path = os.path.join(
            self.temp_dir.name,
            "test_aircorr.db",
        )

        self.cached_forecast_timestamp = "2026-12-19T12:00:00+05:00"

        # Seed SQLite with an earlier successful live forecast.
        cached_bundle = {
            "city": "Lahore",
            "fetched_at": "2026-12-19T22:00:00+05:00",
            "snapshot_timestamp": "2026-12-19T22:00:00+05:00",
            "is_stale": False,
            "source_status": {
                "history": "ok",
                "forecast": "ok",
                "air_quality": "ok",
            },
            "forecast_records": [
                {
                    "ts": self.cached_forecast_timestamp,
                    "T": 20.0,
                    "RH": 55.0,
                    "dew": 10.0,
                    "precip": 0.0,
                    "wind": 8.0,
                    "gust": 12.0,
                    "pm25": 15.0,
                }
            ],
        }

        data_fetch.save_snapshot(
            "Lahore",
            cached_bundle,
            db_path=self.db_path,
        )

    def tearDown(self):
        self.temp_dir.cleanup()

    def test_load_latest_successful_forecast(self):
        """A previously successful live forecast must be retrievable."""

        snapshot = data_fetch.load_latest_forecast_snapshot(
            "Lahore",
            db_path=self.db_path,
        )

        self.assertIsNotNone(snapshot)
        self.assertEqual(
            snapshot["source_status"]["forecast"],
            "ok",
        )
        self.assertEqual(
            snapshot["forecast_records"][0]["ts"],
            self.cached_forecast_timestamp,
        )

    def test_recover_forecast_and_preserve_fresh_data(self):
        """Recover old forecast while retaining fresh history and AQ."""

        fresh_history_timestamp = "2026-12-20T01:00:00+05:00"

        history_map = {
            fresh_history_timestamp: {
                "T": 18.0,
                "RH": 70.0,
                "dew": 12.0,
                "precip": 0.0,
                "wind": 5.0,
                "gust": 7.0,
            }
        }

        # No fresh forecast: simulate the API quota failure.
        forecast_map = {}

        # Fresh AQ data at the cached forecast timestamp.
        aq_map = {
            self.cached_forecast_timestamp: {
                "pm10": 30.0,
                "pm25": 42.0,
                "so2": 2.0,
                "no2": 5.0,
                "o3": 10.0,
            }
        }

        source_status = {
            "history": "ok",
            "forecast": "error",
            "air_quality": "ok",
        }

        errors = [
            "forecast: Daily API request limit exceeded"
        ]

        with (
            patch.object(
                data_fetch,
                "_fetch_open_meteo_all",
                return_value=(
                    history_map,
                    forecast_map,
                    aq_map,
                    source_status,
                    errors,
                ),
            ),
            patch.object(
                data_fetch,
                "fetch_waqi_optional",
                return_value={"available": False},
            ),
        ):
            bundle = data_fetch.get_city_data(
                "Lahore",
                use_cache_fallback=True,
                db_path=self.db_path,
            )

        # The recovered forecast must be marked stale.
        self.assertTrue(bundle["is_stale"])
        self.assertTrue(bundle["forecast_is_stale"])
        self.assertEqual(
            bundle["source_status"]["forecast"],
            "stale_cache",
        )

        # The original forecast timestamp must be preserved.
        self.assertEqual(
            bundle["forecast_snapshot_timestamp"],
            "2026-12-19T22:00:00+05:00",
        )

        self.assertEqual(
            bundle["forecast_records"][0]["ts"],
            self.cached_forecast_timestamp,
        )

        # Cached forecast weather must be combined with fresh AQ.
        recovered = bundle["forecast_records"][0]
        self.assertEqual(recovered["T"], 20.0)
        self.assertEqual(recovered["pm25"], 42.0)

        # Fresh history must remain available.
        self.assertEqual(
            bundle["history_records"][0]["ts"],
            fresh_history_timestamp,
        )
        self.assertEqual(
            bundle["history_records"][0]["T"],
            18.0,
        )

        # Combined records must contain both data periods.
        combined_timestamps = {
            record["ts"]
            for record in bundle["combined_records"]
        }

        self.assertIn(
            fresh_history_timestamp,
            combined_timestamps,
        )
        self.assertIn(
            self.cached_forecast_timestamp,
            combined_timestamps,
        )

    def test_recovered_forecast_is_not_reused_as_live(self):
        """Repeated failures must not promote stale forecasts to live."""

        history_map = {}
        forecast_map = {}
        aq_map = {}

        source_status = {
            "history": "error",
            "forecast": "error",
            "air_quality": "error",
        }

        errors = ["forecast: simulated failure"]

        with (
            patch.object(
                data_fetch,
                "_fetch_open_meteo_all",
                return_value=(
                    history_map,
                    forecast_map,
                    aq_map,
                    source_status,
                    errors,
                ),
            ),
            patch.object(
                data_fetch,
                "fetch_waqi_optional",
                return_value={"available": False},
            ),
        ):
            # First recovery saves a stale snapshot.
            first = data_fetch.get_city_data(
                "Lahore",
                db_path=self.db_path,
            )

            # Second recovery must still find the original live snapshot.
            second = data_fetch.get_city_data(
                "Lahore",
                db_path=self.db_path,
            )

        self.assertTrue(first["forecast_is_stale"])
        self.assertTrue(second["forecast_is_stale"])

        self.assertEqual(
            second["forecast_records"][0]["ts"],
            self.cached_forecast_timestamp,
        )

    def test_no_forecast_when_no_valid_cache_exists(self):
        """Without a valid cached forecast, no forecast is fabricated."""

        with tempfile.TemporaryDirectory() as empty_dir:
            empty_db = os.path.join(
                empty_dir,
                "empty.db",
            )

            history_map = {
                "2026-12-20T01:00:00+05:00": {
                    "T": 18.0,
                    "RH": 70.0,
                    "dew": 12.0,
                    "precip": 0.0,
                    "wind": 5.0,
                    "gust": 7.0,
                }
            }

            with (
                patch.object(
                    data_fetch,
                    "_fetch_open_meteo_all",
                    return_value=(
                        history_map,
                        {},
                        {},
                        {
                            "history": "ok",
                            "forecast": "error",
                            "air_quality": "error",
                        },
                        ["forecast: simulated failure"],
                    ),
                ),
                patch.object(
                    data_fetch,
                    "fetch_waqi_optional",
                    return_value={"available": False},
                ),
            ):
                bundle = data_fetch.get_city_data(
                    "Lahore",
                    db_path=empty_db,
                )

        self.assertEqual(bundle["forecast_records"], [])
        self.assertFalse(bundle["forecast_is_stale"])
        self.assertEqual(
            bundle["source_status"]["forecast"],
            "error",
        )
        self.assertTrue(bundle["history_records"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
