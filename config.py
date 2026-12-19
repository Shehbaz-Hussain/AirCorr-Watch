"""Configuration and explicit assumptions for AirCorr Watch.

Every threshold in this file is documented as either a screening assumption,
an adjustable engineer assumption, or a default to replace with datasheet values.
Do NOT insert invented ISO/ASTM coefficients or corrosion rates.
"""

from datetime import timedelta, timezone
import os
from typing import Any, Dict, List, Optional, Tuple

# Timezone: Pakistan Standard Time (Asia/Karachi) is permanently UTC+05:00 (no DST).
# Using a fixed offset avoids missing tzdata issues in Pydroid 3 on Android.
TIMEZONE_NAME = "Asia/Karachi"
PKT_OFFSET_HOURS = 5
PKT = timezone(timedelta(hours=PKT_OFFSET_HOURS), name="PKT")

# Approximate city coordinates for Punjab industrial hubs (verify exact plant lat/lon before field use).
# waqi_station uses geo coordinates so WAQI works without guessing a station slug;
# verify local station slugs at aqicn.org if you enable WAQI_TOKEN.
CITIES: Dict[str, Dict[str, Any]] = {
    "Lahore": {"lat": 31.52, "lon": 74.36, "waqi_station": "geo:31.52;74.36"},
    "Faisalabad": {"lat": 31.45, "lon": 73.14, "waqi_station": "geo:31.45;73.14"},
    "Sialkot": {"lat": 32.49, "lon": 74.52, "waqi_station": "geo:32.49;74.52"},
    "Gujranwala": {"lat": 32.16, "lon": 74.19, "waqi_station": "geo:32.16;74.19"},
    "Multan": {"lat": 30.20, "lon": 71.45, "waqi_station": "geo:30.20;71.45"},
}
DEFAULT_CITY = "Lahore"

# Live public data endpoints (no API keys required except optional WAQI_TOKEN).
FORECAST_URL = "https://api.open-meteo.com/v1/forecast"
ARCHIVE_URL = "https://archive-api.open-meteo.com/v1/archive"
AIR_QUALITY_URL = "https://air-quality-api.open-meteo.com/v1/air-quality"
WAQI_URL_TEMPLATE = "https://api.waqi.info/feed/{station}/?token={token}"

WEATHER_HOURLY_FIELDS: List[str] = [
    "temperature_2m",
    "relative_humidity_2m",
    "dew_point_2m",
    "precipitation",
    "wind_speed_10m",
    "wind_gusts_10m",
]
AQ_HOURLY_FIELDS: List[str] = [
    "pm10",
    "pm2_5",
    "sulphur_dioxide",
    "nitrogen_dioxide",
    "ozone",
]

RECORD_KEYS: Tuple[str, ...] = (
    "ts",
    "T",
    "RH",
    "dew",
    "precip",
    "wind",
    "gust",
    "pm10",
    "pm25",
    "so2",
    "no2",
    "o3",
)

# Fetch window & retry policy.
FORECAST_DAYS = 7
HISTORY_DAYS = 30
AQ_PAST_DAYS = 30
AQ_FORECAST_DAYS = 5
REQUEST_TIMEOUT_SEC = 15
REQUEST_MAX_RETRIES = 2  # 1 initial attempt + 2 retries = 3 total attempts
RETRY_BACKOFF_SEC = 1.5

# Persistence paths (override DB path via AIRCORR_DB_PATH env var if needed).
DB_PATH = os.environ.get("AIRCORR_DB_PATH", "aircorr_watch.db")
SAMPLE_DATA_PATH = os.environ.get("AIRCORR_SAMPLE_PATH", "sample_data.json")
WAQI_TOKEN_ENV = "WAQI_TOKEN"

# Physical sanity bounds for hourly input validation.
MIN_VALID_RH = 0.0   # Physical lower bound (%); verify sensor spec if out of range.
MAX_VALID_RH = 100.0  # Physical upper bound (%); values above 100 are flagged as bad data.

# ---------------------------------------------------------------------------
# RISK ENGINE THRESHOLDS
# ---------------------------------------------------------------------------

# Time-of-wetness criterion (RH > 80% and T > 0 C).
WET_RH_THRESHOLD = 80.0   # %; verify against ISO 9223 published definition of time of wetness.
WET_TEMP_THRESHOLD = 0.0  # C; verify against ISO 9223 published definition of time of wetness.

# Polluted wet hour thresholds (units: ug/m3 as returned by Open-Meteo AQ API).
SO2_LIMIT = 20.0   # SCREENING ASSUMPTION (ug/m3); verify against Pak-EPA ambient standards / plant spec.
PM25_LIMIT = 35.0  # SCREENING ASSUMPTION (ug/m3); verify against Pak-EPA ambient standards / plant spec.

# Weight applied to polluted_wet_hours in screening score and exposure ledger.
POLLUTED_WET_WEIGHT = 0.5  # ENGINEER ASSUMPTION, adjustable; verify against plant inspection history.

# Corrosivity classification gate.
# Keep SOURCE_VERIFIED = False unless verified ISO 9223 dose-response coefficients are
# entered with documented source citation. Never invent ISO/ASTM coefficients.
SOURCE_VERIFIED = False
ISO_COEFFICIENTS: Optional[Dict[str, Any]] = None

# Simple screening class cutoffs applied to:
#   screening_score = tow_fraction + POLLUTED_WET_WEIGHT * (pollution_fraction or 0.0)
# SCREENING ASSUMPTION; verify and recalibrate against local plant coupon or inspection records.
SCREENING_CLASS_THRESHOLDS: Dict[str, float] = {
    "Low": 0.15,       # screening_score < 0.15
    "Moderate": 0.35,  # 0.15 <= screening_score < 0.35
    "High": 0.60,      # 0.35 <= screening_score < 0.60
    # screening_score >= 0.60 -> "Severe"
}

# Coating window defaults — replace with paint datasheet values (verify on manufacturer PDS/TDS).
MAX_RH = 85.0          # %; replace with paint datasheet values.
DEW_MARGIN = 3.0       # C (air T - dew >= DEW_MARGIN); replace with paint datasheet values.
MAX_SPRAY_WIND = 20.0  # km/h; replace with paint datasheet values / spray equipment guide.
MIN_HOURS = 4          # consecutive qualifying hours; replace with paint datasheet values / crew plan.

# Welding / outdoor work window defaults.
MAX_WELD_WIND = 15.0  # km/h; SCREENING ASSUMPTION, configurable; verify against WPS / shielding gas guide.

# ---------------------------------------------------------------------------
# EXPOSURE LEDGER (SENSITIVITY & DEMO STARTER ASSETS)
# ---------------------------------------------------------------------------

VALID_ASSET_TYPES: Tuple[str, ...] = (
    "structural_steel",
    "switchgear_enclosure",
    "solar_frame",
    "galvanized_steel",
)
VALID_COATING_STATES: Tuple[str, ...] = ("bare", "coated", "galvanized")

# ENGINEER ASSUMPTION, adjustable — NOT a standard and NOT a corrosion rate factor.
# Verify and calibrate using internal plant inspection records and coating systems.
SENSITIVITY: Dict[str, Dict[str, float]] = {
    "structural_steel": {"bare": 1.5, "coated": 0.6, "galvanized": 0.8},
    "switchgear_enclosure": {"bare": 1.8, "coated": 0.7, "galvanized": 0.9},
    "solar_frame": {"bare": 1.3, "coated": 0.5, "galvanized": 0.7},
    "galvanized_steel": {"bare": 1.0, "coated": 0.4, "galvanized": 0.6},
}

# Priority score above which an asset is flagged "INSPECT NOW".
INSPECT_THRESHOLD = 150.0  # ENGINEER ASSUMPTION, adjustable; verify against plant inspection interval.

# 4 starter assets for first-time demo (weather underneath is real Open-Meteo data).
# days_ago is resolved against current PKT date only on initial SQLite seed.
STARTER_ASSET_TEMPLATES: List[Dict[str, Any]] = [
    {
        "asset_id": "AST-001",
        "name": "Main Bay Roof Truss",
        "type": "structural_steel",
        "coating_state": "bare",
        "days_ago": 28,
        "notes": "example assets entered by user",
    },
    {
        "asset_id": "AST-002",
        "name": "Yard Switchgear Enclosure",
        "type": "switchgear_enclosure",
        "coating_state": "coated",
        "days_ago": 21,
        "notes": "example assets entered by user",
    },
    {
        "asset_id": "AST-003",
        "name": "Rooftop Solar Frame",
        "type": "solar_frame",
        "coating_state": "galvanized",
        "days_ago": 14,
        "notes": "example assets entered by user",
    },
    {
        "asset_id": "AST-004",
        "name": "Utility Pipe Rack",
        "type": "galvanized_steel",
        "coating_state": "galvanized",
        "days_ago": 7,
        "notes": "example assets entered by user",
    },
]

# Required honest disclaimer strings reused across CLI, UI, and briefing modules.
DISCLAIMER_AQ = "model-based, not station-validated"
DISCLAIMER_WAQI_ABSENT = "model data only"
DISCLAIMER_CLASS = "screening estimate, not an ISO 9223 classification"
DISCLAIMER_CHLORIDE = "Chloride/salt deposition is not measured."
DISCLAIMER_SURFACE_TEMP = (
    "Air temperature is used as an estimate of surface temperature; "
    "verify actual steel surface temperature before painting."
)
DISCLAIMER_LEDGER = "Estimate from weather exposure, not a measured corrosion rate."
DISCLAIMER_DEMO_ASSETS = "example assets entered by user"
DISCLAIMER_SENSITIVITY = (
    "SENSITIVITY values are adjustable engineer assumptions, not a standard."
)
TZ_NAME = "Asia/Karachi"
