"""Live data agent and SQLite persistence for AirCorr Watch.

Uses only Python standard library plus `requests`.
Fetches Open-Meteo forecast, 30-day archive, and modeled air quality with
timeout + retries, falling back to the last successful SQLite snapshot.
Optional WAQI station data is skipped silently unless WAQI_TOKEN is set.
"""

from contextlib import closing
from datetime import datetime, timedelta
import json
import math
import os
import sqlite3
import time
from typing import Any, Dict, List, Optional, Tuple

import requests

import config


def _now_pkt() -> datetime:
    return datetime.now(config.PKT)


def _format_now_pkt() -> str:
    return _now_pkt().strftime("%Y-%m-%dT%H:%M:%S+05:00")


def _clean_float(value: Any) -> Optional[float]:
    if value is None or isinstance(value, bool):
        return None
    try:
        num = float(value)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(num):
        return None
    return num


def _normalize_temp(val: Optional[float], unit_str: str) -> Optional[float]:
    if val is None:
        return None
    u = unit_str.strip().lower()
    if "f" in u:
        return round((val - 32.0) * 5.0 / 9.0, 2)
    return round(val, 2)


def _normalize_wind(val: Optional[float], unit_str: str) -> Optional[float]:
    if val is None:
        return None
    u = unit_str.strip().lower()
    if u in ("m/s", "ms-1"):
        return round(val * 3.6, 2)
    if u in ("mph", "mp/h"):
        return round(val * 1.60934, 2)
    if u in ("kn", "knots"):
        return round(val * 1.852, 2)
    return round(val, 2)


def _normalize_precip(val: Optional[float], unit_str: str) -> Optional[float]:
    if val is None:
        return None
    u = unit_str.strip().lower()
    if u in ("inch", "in"):
        return round(val * 25.4, 2)
    return round(val, 2)


def _normalize_ts(raw_ts: Any) -> Optional[str]:
    if not isinstance(raw_ts, str):
        return None
    s = raw_ts.strip()
    if len(s) >= 16 and "T" in s:
        return s[:16]
    return None


def _request_json(
    url: str,
    params: Dict[str, Any],
    timeout: int = config.REQUEST_TIMEOUT_SEC,
    max_retries: int = config.REQUEST_MAX_RETRIES,
    backoff: float = config.RETRY_BACKOFF_SEC,
) -> Tuple[Optional[Dict[str, Any]], Optional[str]]:
    """HTTP GET with timeout and retries. Returns (json_dict, error_message)."""
    last_error: Optional[str] = None
    attempts = 1 + max(0, max_retries)
    for attempt in range(1, attempts + 1):
        try:
            resp = requests.get(url, params=params, timeout=timeout)
            resp.raise_for_status()
            payload = resp.json()
            if not isinstance(payload, dict):
                raise ValueError("Unexpected non-object JSON response.")
            return payload, None
        except requests.HTTPError as exc:
            response = exc.response
            body = response.text[:1000] if response is not None else "No response body"

            last_error = (
                f"HTTPError: status={response.status_code if response else 'unknown'}; "
                f"response={body}"
            )

            if attempt < attempts:
                time.sleep(backoff * attempt)

        except (requests.RequestException, ValueError) as exc:
            last_error = f"{type(exc).__name__}: {exc}"

            if attempt < attempts:
                time.sleep(backoff * attempt)
    return None, last_error


def _parse_weather_hourly(payload: Dict[str, Any]) -> Dict[str, Dict[str, Optional[float]]]:
    """Normalize Open-Meteo weather hourly payload into ts -> weather fields."""
    hourly = payload.get("hourly")
    if not isinstance(hourly, dict):
        return {}
    times = hourly.get("time")
    if not isinstance(times, list):
        return {}
    units = payload.get("hourly_units") if isinstance(payload.get("hourly_units"), dict) else {}

    t_arr = hourly.get("temperature_2m") or []
    rh_arr = hourly.get("relative_humidity_2m") or []
    dew_arr = hourly.get("dew_point_2m") or []
    precip_arr = hourly.get("precipitation") or []
    wind_arr = hourly.get("wind_speed_10m") or []
    gust_arr = hourly.get("wind_gusts_10m") or []

    t_unit = str(units.get("temperature_2m", "°C"))
    dew_unit = str(units.get("dew_point_2m", "°C"))
    precip_unit = str(units.get("precipitation", "mm"))
    wind_unit = str(units.get("wind_speed_10m", "km/h"))
    gust_unit = str(units.get("wind_gusts_10m", "km/h"))

    parsed: Dict[str, Dict[str, Optional[float]]] = {}
    for idx, raw_ts in enumerate(times):
        ts = _normalize_ts(raw_ts)
        if ts is None:
            continue
        t_raw = _clean_float(t_arr[idx]) if idx < len(t_arr) else None
        rh_raw = _clean_float(rh_arr[idx]) if idx < len(rh_arr) else None
        dew_raw = _clean_float(dew_arr[idx]) if idx < len(dew_arr) else None
        p_raw = _clean_float(precip_arr[idx]) if idx < len(precip_arr) else None
        w_raw = _clean_float(wind_arr[idx]) if idx < len(wind_arr) else None
        g_raw = _clean_float(gust_arr[idx]) if idx < len(gust_arr) else None

        parsed[ts] = {
            "T": _normalize_temp(t_raw, t_unit),
            "RH": round(rh_raw, 2) if rh_raw is not None else None,
            "dew": _normalize_temp(dew_raw, dew_unit),
            "precip": _normalize_precip(p_raw, precip_unit),
            "wind": _normalize_wind(w_raw, wind_unit),
            "gust": _normalize_wind(g_raw, gust_unit),
        }
    return parsed


def _parse_aq_hourly(payload: Dict[str, Any]) -> Dict[str, Dict[str, Optional[float]]]:
    """Normalize Open-Meteo air-quality hourly payload into ts -> pollutant fields."""
    hourly = payload.get("hourly")
    if not isinstance(hourly, dict):
        return {}
    times = hourly.get("time")
    if not isinstance(times, list):
        return {}

    pm10_arr = hourly.get("pm10") or []
    pm25_arr = hourly.get("pm2_5") or []
    so2_arr = hourly.get("sulphur_dioxide") or []
    no2_arr = hourly.get("nitrogen_dioxide") or []
    o3_arr = hourly.get("ozone") or []

    def val_at(arr: Any, idx: int) -> Optional[float]:
        if not isinstance(arr, list) or idx >= len(arr):
            return None
        v = _clean_float(arr[idx])
        return round(v, 2) if v is not None else None

    parsed: Dict[str, Dict[str, Optional[float]]] = {}
    for idx, raw_ts in enumerate(times):
        ts = _normalize_ts(raw_ts)
        if ts is None:
            continue
        parsed[ts] = {
            "pm10": val_at(pm10_arr, idx),
            "pm25": val_at(pm25_arr, idx),
            "so2": val_at(so2_arr, idx),
            "no2": val_at(no2_arr, idx),
            "o3": val_at(o3_arr, idx),
        }
    return parsed


def _build_record(
    ts: str,
    weather: Optional[Dict[str, Optional[float]]],
    aq: Optional[Dict[str, Optional[float]]],
) -> Dict[str, Any]:
    w = weather or {}
    a = aq or {}
    return {
        "ts": ts,
        "T": w.get("T"),
        "RH": w.get("RH"),
        "dew": w.get("dew"),
        "precip": w.get("precip"),
        "wind": w.get("wind"),
        "gust": w.get("gust"),
        "pm10": a.get("pm10"),
        "pm25": a.get("pm25"),
        "so2": a.get("so2"),
        "no2": a.get("no2"),
        "o3": a.get("o3"),
    }


def _merge_weather_prefer_primary(
    primary: Optional[Dict[str, Optional[float]]],
    fallback: Optional[Dict[str, Optional[float]]],
) -> Dict[str, Optional[float]]:
    keys = ("T", "RH", "dew", "precip", "wind", "gust")
    merged: Dict[str, Optional[float]] = {}
    p = primary or {}
    f = fallback or {}
    for k in keys:
        merged[k] = p.get(k) if p.get(k) is not None else f.get(k)
    return merged


def _build_records_from_maps(
    history_map: Dict[str, Dict[str, Optional[float]]],
    forecast_map: Dict[str, Dict[str, Optional[float]]],
    aq_map: Dict[str, Dict[str, Optional[float]]],
) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]], List[Dict[str, Any]]]:
    """Assemble (history_records, forecast_records, combined_records) cleanly."""
    history_records = [
        _build_record(ts, _merge_weather_prefer_primary(history_map[ts], forecast_map.get(ts)), aq_map.get(ts))
        for ts in sorted(history_map.keys())
    ]
    forecast_records = [
        _build_record(ts, forecast_map[ts], aq_map.get(ts))
        for ts in sorted(forecast_map.keys())
    ]
    all_ts = sorted(set(history_map.keys()) | set(forecast_map.keys()))
    combined_records: List[Dict[str, Any]] = []
    for ts in all_ts:
        w = _merge_weather_prefer_primary(history_map.get(ts), forecast_map.get(ts))
        combined_records.append(_build_record(ts, w, aq_map.get(ts)))
    return history_records, forecast_records, combined_records


def fetch_waqi_optional(city: str) -> Dict[str, Any]:
    """Fetch optional WAQI station feed when WAQI_TOKEN is set; fail silently otherwise."""
    token = os.environ.get(config.WAQI_TOKEN_ENV, "").strip()
    if not token:
        return {
            "available": False,
            "label": config.DISCLAIMER_WAQI_ABSENT,
            "station": None,
            "data": None,
        }

    city_cfg = config.CITIES.get(city)
    if not city_cfg:
        return {
            "available": False,
            "label": config.DISCLAIMER_WAQI_ABSENT,
            "station": None,
            "data": None,
        }

    station = str(city_cfg.get("waqi_station") or f"geo:{city_cfg['lat']};{city_cfg['lon']}")
    url = config.WAQI_URL_TEMPLATE.format(station=station, token=token)
    payload, err = _request_json(url, params={}, timeout=config.REQUEST_TIMEOUT_SEC, max_retries=config.REQUEST_MAX_RETRIES)
    if err or not payload or payload.get("status") != "ok":
        return {
            "available": False,
            "label": config.DISCLAIMER_WAQI_ABSENT,
            "station": station,
            "data": None,
        }

    raw_data = payload.get("data") if isinstance(payload.get("data"), dict) else {}
    iaqi = raw_data.get("iaqi") if isinstance(raw_data.get("iaqi"), dict) else {}
    pollutants: Dict[str, Optional[float]] = {}
    for key in ("pm25", "pm10", "so2", "no2", "o3"):
        entry = iaqi.get(key)
        if isinstance(entry, dict):
            pollutants[key] = _clean_float(entry.get("v"))
        else:
            pollutants[key] = None

    city_meta = raw_data.get("city") if isinstance(raw_data.get("city"), dict) else {}
    time_meta = raw_data.get("time") if isinstance(raw_data.get("time"), dict) else {}

    return {
        "available": True,
        "label": "model data + optional WAQI station feed",
        "station": city_meta.get("name") or station,
        "data": {
            "aqi": _clean_float(raw_data.get("aqi")),
            "pollutants": pollutants,
            "station_time": time_meta.get("s"),
        },
    }


def init_db(db_path: Optional[str] = None) -> str:
    """Initialize SQLite snapshot table and return the resolved database path."""
    path = db_path or config.DB_PATH
    parent = os.path.dirname(path)
    if parent:
        os.makedirs(parent, exist_ok=True)
    with closing(sqlite3.connect(path)) as conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS snapshots (
                city TEXT NOT NULL,
                fetched_at TEXT NOT NULL,
                payload_json TEXT NOT NULL
            )
            """
        )
        conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_snapshots_city_time ON snapshots(city, fetched_at)"
        )
        conn.commit()
    return path


def save_snapshot(city: str, bundle: Dict[str, Any], db_path: Optional[str] = None) -> None:
    """Persist the latest data bundle for a city in SQLite."""
    path = init_db(db_path)
    fetched_at = str(bundle.get("fetched_at") or _format_now_pkt())
    with closing(sqlite3.connect(path)) as conn:
        conn.execute(
            "INSERT INTO snapshots (city, fetched_at, payload_json) VALUES (?, ?, ?)",
            (city, fetched_at, json.dumps(bundle)),
        )
        conn.commit()


def load_latest_snapshot(city: str, db_path: Optional[str] = None) -> Optional[Dict[str, Any]]:
    """Load the most recent cached snapshot for a city from SQLite, if any."""
    path = init_db(db_path)
    with closing(sqlite3.connect(path)) as conn:
        row = conn.execute(
            "SELECT fetched_at, payload_json FROM snapshots WHERE city = ? ORDER BY fetched_at DESC LIMIT 1",
            (city,),
        ).fetchone()
    if not row:
        return None
    fetched_at, payload_json = row
    try:
        data = json.loads(payload_json)
    except (TypeError, ValueError):
        return None
    if not isinstance(data, dict):
        return None
    data.setdefault("fetched_at", fetched_at)
    data.setdefault("snapshot_timestamp", fetched_at)
    return data

def load_latest_forecast_snapshot(
    city: str,
    db_path: Optional[str] = None,
) -> Optional[Dict[str, Any]]:
    """Find the newest snapshot containing a successfully fetched live forecast."""
    path = init_db(db_path)

    with closing(sqlite3.connect(path)) as conn:
        rows = conn.execute(
            """
            SELECT fetched_at, payload_json
            FROM snapshots
            WHERE city = ?
            ORDER BY fetched_at DESC
            """,
            (city,),
        ).fetchall()

    for fetched_at, payload_json in rows:
        try:
            data = json.loads(payload_json)
        except (TypeError, ValueError):
            continue

        if not isinstance(data, dict):
            continue

        source_status = data.get("source_status") or {}
        forecast_records = data.get("forecast_records") or []

        # Only recover forecasts that were originally retrieved live.
        if source_status.get("forecast") != "ok":
            continue

        if not isinstance(forecast_records, list) or not forecast_records:
            continue

        valid_records = [
            record
            for record in forecast_records
            if isinstance(record, dict)
            and record.get("ts")
            and any(
                record.get(key) is not None
                for key in ("T", "RH", "dew", "precip", "wind", "gust")
            )
        ]

        if not valid_records:
            continue

        data["forecast_records"] = valid_records
        data.setdefault("fetched_at", fetched_at)
        data.setdefault("snapshot_timestamp", fetched_at)

        return data

    return None



def _fetch_open_meteo_all(city: str) -> Tuple[
    Dict[str, Dict[str, Optional[float]]],
    Dict[str, Dict[str, Optional[float]]],
    Dict[str, Dict[str, Optional[float]]],
    Dict[str, str],
    List[str],
]:
    """Fetch 30-day history, 7-day forecast, and modeled air quality from Open-Meteo."""
    city_cfg = config.CITIES[city]
    lat = city_cfg["lat"]
    lon = city_cfg["lon"]

    today = _now_pkt().date()
    hist_start = (today - timedelta(days=30)).isoformat()
    hist_end = (today - timedelta(days=1)).isoformat()
    aq_start = (today - timedelta(days=30)).isoformat()
    aq_end = today.isoformat()

    weather_vars = "temperature_2m,relative_humidity_2m,dew_point_2m,precipitation,wind_speed_10m,wind_gusts_10m"
    aq_vars = "pm10,pm2_5,sulphur_dioxide,nitrogen_dioxide,ozone"

    source_status: Dict[str, str] = {}
    errors: List[str] = []

    hist_payload, hist_err = _request_json(
        config.ARCHIVE_URL,
        params={
            "latitude": lat,
            "longitude": lon,
            "start_date": hist_start,
            "end_date": hist_end,
            "hourly": weather_vars,
            "timezone": config.TZ_NAME,
        },
    )
    if hist_err or not hist_payload:
        history_map: Dict[str, Dict[str, Optional[float]]] = {}
        source_status["history"] = "error"
        errors.append(f"history: {hist_err or 'empty response'}")
    else:
        history_map = _parse_weather_hourly(hist_payload)
        source_status["history"] = "ok"

    fc_payload, fc_err = _request_json(
        config.FORECAST_URL,
        params={
            "latitude": lat,
            "longitude": lon,
            "forecast_days": 7,
            "hourly": weather_vars,
            "timezone": config.TZ_NAME,
        },
    )
    if fc_err or not fc_payload:
        forecast_map: Dict[str, Dict[str, Optional[float]]] = {}
        source_status["forecast"] = "error"
        errors.append(f"forecast: {fc_err or 'empty response'}")
    else:
        forecast_map = _parse_weather_hourly(fc_payload)
        source_status["forecast"] = "ok"

    aq_payload, aq_err = _request_json(
        config.AIR_QUALITY_URL,
        params={
            "latitude": lat,
            "longitude": lon,
            "start_date": aq_start,
            "end_date": aq_end,
            "hourly": aq_vars,
            "timezone": config.TZ_NAME,
        },
    )
    if aq_err or not aq_payload:
        aq_map: Dict[str, Dict[str, Optional[float]]] = {}
        source_status["air_quality"] = "error"
        errors.append(f"air_quality: {aq_err or 'empty response'}")
    else:
        aq_map = _parse_aq_hourly(aq_payload)
        source_status["air_quality"] = "ok"

    return history_map, forecast_map, aq_map, source_status, errors



def get_city_data(
    city: str,
    use_cache_fallback: bool = True,
    db_path: Optional[str] = None,
) -> Dict[str, Any]:
    """Fetch live data and recover missing forecast data from SQLite when possible."""
    if city not in config.CITIES:
        raise ValueError(
            f"Unknown city: {city!r}. "
            f"Expected one of {list(config.CITIES.keys())}."
        )

    city_cfg = config.CITIES[city]
    coords = {"lat": city_cfg["lat"], "lon": city_cfg["lon"]}
    now_str = _format_now_pkt()

    history_map, forecast_map, aq_map, source_status, errors = (
        _fetch_open_meteo_all(city)
    )

    waqi_info = fetch_waqi_optional(city)

    forecast_is_stale = False
    forecast_snapshot_timestamp = None

    # Recover an older live forecast if the current forecast request failed.
    if use_cache_fallback and source_status.get("forecast") != "ok":
        cached_forecast = load_latest_forecast_snapshot(
            city,
            db_path=db_path,
        )

        if cached_forecast:
            recovered_map = {}

            for record in cached_forecast.get("forecast_records", []):
                ts = record.get("ts")

                if not ts:
                    continue

                recovered_map[ts] = {
                    key: record.get(key)
                    for key in (
                        "T", "RH", "dew", "precip", "wind", "gust"
                    )
                }

            if recovered_map:
                forecast_map = recovered_map
                forecast_is_stale = True
                forecast_snapshot_timestamp = (
                    cached_forecast.get("snapshot_timestamp")
                    or cached_forecast.get("fetched_at")
                )

                source_status["forecast"] = "stale_cache"

    # Rebuild all records using fresh history/AQ and available forecast data.
    history_records, forecast_records, combined_records = (
        _build_records_from_maps(
            history_map,
            forecast_map,
            aq_map,
        )
    )

    if combined_records:
        is_stale = bool(errors) or forecast_is_stale

        stale_messages = []

        if errors:
            stale_messages.append(
                f"some feeds failed ({len(errors)})"
            )

        if forecast_is_stale:
            stale_messages.append(
                "forecast recovered from an older snapshot"
            )

        bundle: Dict[str, Any] = {
            "city": city,
            "coordinates": coords,
            "fetched_at": now_str,
            "snapshot_timestamp": now_str,
            "is_stale": is_stale,
            "forecast_is_stale": forecast_is_stale,
            "forecast_snapshot_timestamp": forecast_snapshot_timestamp,
            "stale_banner": (
                "PARTIAL DATA — "
                + "; ".join(stale_messages)
                + ". Recovered forecast data is not current."
                if is_stale
                else None
            ),
            "source_status": source_status,
            "fetch_errors": errors,
            "waqi": waqi_info,
            "history_records": history_records,
            "forecast_records": forecast_records,
            "combined_records": combined_records,
        }

        save_snapshot(city, bundle, db_path=db_path)
        return bundle

    # If all live sources failed, use the latest available complete snapshot.
    if use_cache_fallback:
        cached = load_latest_snapshot(city, db_path=db_path)

        if cached:
            cached["is_stale"] = True
            cached["fetch_errors"] = errors
            cached["stale_banner"] = (
                "STALE CACHE — live fetch failed; "
                f"showing snapshot from {cached.get('snapshot_timestamp')}."
            )
            return cached

    return {
        "city": city,
        "coordinates": coords,
        "fetched_at": now_str,
        "snapshot_timestamp": None,
        "is_stale": True,
        "forecast_is_stale": False,
        "forecast_snapshot_timestamp": None,
        "stale_banner": (
            f"NO DATA — live fetch failed and no cached snapshot exists for {city}."
        ),
        "source_status": source_status,
        "fetch_errors": errors,
        "waqi": waqi_info,
        "history_records": [],
        "forecast_records": [],
        "combined_records": [],
    }
