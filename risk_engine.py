"""Pure Python risk engine, window planner, and exposure ledger for AirCorr Watch.

No LLM calls, no Streamlit imports, and no network imports.
All thresholds are read from config.py. Missing inputs remain None and are never invented.
"""

from collections import Counter
from datetime import date, datetime, timedelta
import math
from typing import Any, Callable, Dict, List, Optional, Tuple

import config


def _to_float(value: Any) -> Optional[float]:
    """Convert value to a finite float, rejecting booleans, NaN, Inf, and non-numbers."""
    if value is None or isinstance(value, bool):
        return None
    try:
        num = float(value)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(num):
        return None
    return num


def parse_ts(ts_value: Any) -> Optional[datetime]:
    """Parse an ISO timestamp string into a PKT timezone-aware datetime."""
    if not isinstance(ts_value, str):
        return None
    raw = ts_value.strip()
    if not raw:
        return None
    if raw.endswith("Z"):
        raw = raw[:-1] + "+00:00"
    try:
        dt = datetime.fromisoformat(raw)
    except ValueError:
        try:
            dt = datetime.strptime(raw[:16], "%Y-%m-%dT%H:%M")
        except ValueError:
            return None
    if dt.tzinfo is None:
        return dt.replace(tzinfo=config.PKT)
    return dt.astimezone(config.PKT)


def parse_date(date_value: Any) -> Optional[date]:
    """Parse YYYY-MM-DD (or leading date portion of ISO string) into a date object."""
    if isinstance(date_value, datetime):
        return date_value.date()
    if isinstance(date_value, date):
        return date_value
    if not isinstance(date_value, str):
        return None
    raw = date_value.strip()
    if not raw:
        return None
    try:
        return date.fromisoformat(raw[:10])
    except ValueError:
        return None


def format_ts(dt: datetime) -> str:
    """Format a datetime consistently in PKT as YYYY-MM-DDTHH:MM."""
    return dt.astimezone(config.PKT).strftime("%Y-%m-%dT%H:%M")


def _sort_dedupe_records(records: List[Dict[str, Any]]) -> List[Tuple[datetime, Dict[str, Any]]]:
    """Sort hourly records chronologically by parsed timestamp, deduplicating by hour."""
    by_ts: Dict[datetime, Dict[str, Any]] = {}
    for rec in records:
        if not isinstance(rec, dict):
            continue
        dt = parse_ts(rec.get("ts"))
        if dt is None:
            continue
        hour_dt = dt.replace(minute=0, second=0, microsecond=0)
        by_ts[hour_dt] = rec
    return sorted(by_ts.items(), key=lambda pair: pair[0])


def validate_hour(record: Dict[str, Any], cfg: Any = config) -> Dict[str, Any]:
    """Inspect a single hourly record for missing values and physically invalid readings."""
    t_val = _to_float(record.get("T"))
    rh_val = _to_float(record.get("RH"))
    dew_val = _to_float(record.get("dew"))
    precip_val = _to_float(record.get("precip"))
    wind_val = _to_float(record.get("wind"))
    so2_val = _to_float(record.get("so2"))
    pm25_val = _to_float(record.get("pm25"))

    flags: List[str] = []
    bad_flags: List[str] = []

    required_weather = [
        ("T", t_val),
        ("RH", rh_val),
        ("dew", dew_val),
        ("precip", precip_val),
        ("wind", wind_val),
    ]
    missing_weather = [name for name, val in required_weather if val is None]
    if missing_weather:
        flags.append("null_weather")

    if rh_val is not None and rh_val > cfg.MAX_VALID_RH:
        flags.append("rh_above_100")
        bad_flags.append("rh_above_100")
    if rh_val is not None and rh_val < cfg.MIN_VALID_RH:
        flags.append("rh_below_0")
        bad_flags.append("rh_below_0")
    if dew_val is not None and t_val is not None and dew_val > t_val:
        flags.append("dew_above_temp")
        bad_flags.append("dew_above_temp")
    if precip_val is not None and precip_val < 0.0:
        flags.append("negative_precip")
        bad_flags.append("negative_precip")
    if wind_val is not None and wind_val < 0.0:
        flags.append("negative_wind")
        bad_flags.append("negative_wind")

    missing_pollutants = so2_val is None and pm25_val is None
    if missing_pollutants:
        flags.append("missing_pollutants")

    return {
        "ts": record.get("ts"),
        "flags": flags,
        "bad_flags": bad_flags,
        "has_bad_weather": bool(bad_flags),
        "missing_weather_fields": missing_weather,
        "missing_pollutants": missing_pollutants,
    }


def evaluate_wetness(record: Dict[str, Any], cfg: Any = config) -> Dict[str, Any]:
    """Evaluate wet-hour and polluted-wet-hour status without inventing missing values."""
    t_val = _to_float(record.get("T"))
    rh_val = _to_float(record.get("RH"))
    so2_val = _to_float(record.get("so2"))
    pm25_val = _to_float(record.get("pm25"))

    reasons: List[str] = []
    if t_val is None or rh_val is None:
        return {"wet": None, "polluted_wet": None, "reasons": ["null_temp_or_rh"], "aq_evaluated": False}
    if rh_val > cfg.MAX_VALID_RH:
        return {"wet": None, "polluted_wet": None, "reasons": ["bad_data:rh_above_100"], "aq_evaluated": False}
    if rh_val < cfg.MIN_VALID_RH:
        return {"wet": None, "polluted_wet": None, "reasons": ["bad_data:rh_below_0"], "aq_evaluated": False}

    is_wet = (rh_val > cfg.WET_RH_THRESHOLD) and (t_val > cfg.WET_TEMP_THRESHOLD)
    if not is_wet:
        aq_present = (so2_val is not None) or (pm25_val is not None)
        return {"wet": False, "polluted_wet": False, "reasons": [], "aq_evaluated": aq_present}

    reasons.append(f"wet:RH>{cfg.WET_RH_THRESHOLD:.0f}%&T>{cfg.WET_TEMP_THRESHOLD:.0f}C")

    so2_hit = (so2_val is not None) and (so2_val > cfg.SO2_LIMIT)
    pm25_hit = (pm25_val is not None) and (pm25_val > cfg.PM25_LIMIT)
    if so2_hit:
        reasons.append(f"polluted:so2>{cfg.SO2_LIMIT}")
    if pm25_hit:
        reasons.append(f"polluted:pm25>{cfg.PM25_LIMIT}")

    if so2_hit or pm25_hit:
        return {"wet": True, "polluted_wet": True, "reasons": reasons, "aq_evaluated": True}
    if so2_val is not None and pm25_val is not None:
        return {"wet": True, "polluted_wet": False, "reasons": reasons, "aq_evaluated": True}

    missing_note = "pollutant_missing_cannot_rule_out"
    reasons.append(missing_note)
    return {"wet": True, "polluted_wet": None, "reasons": reasons, "aq_evaluated": False}


def _classify_screening_score(score: float, cfg: Any = config) -> str:
    """Map screening score to Low / Moderate / High / Severe using config cutoffs."""
    cuts = cfg.SCREENING_CLASS_THRESHOLDS
    if score < cuts["Low"]:
        return "Low"
    if score < cuts["Moderate"]:
        return "Moderate"
    if score < cuts["High"]:
        return "High"
    return "Severe"


def compute_corrosivity_screening(
    records: List[Dict[str, Any]],
    label: str = "window",
    cfg: Any = config,
) -> Dict[str, Any]:
    """Compute time-of-wetness fraction, pollution fraction, and screening class."""
    ordered = _sort_dedupe_records(records)
    total_hours = len(ordered)

    valid_weather_hours = 0
    bad_data_hours = 0
    null_weather_hours = 0
    wet_hours = 0
    valid_aq_overlap_hours = 0
    polluted_wet_hours = 0
    wet_hours_missing_aq = 0
    missing_pollutant_hours = 0
    bad_flag_counts: Counter = Counter()
    bad_data_samples: List[Dict[str, Any]] = []

    for _, rec in ordered:
        v = validate_hour(rec, cfg)
        if v["has_bad_weather"]:
            bad_data_hours += 1
            for flag in v["bad_flags"]:
                bad_flag_counts[flag] += 1
            if len(bad_data_samples) < 10:
                bad_data_samples.append({"ts": rec.get("ts"), "flags": v["bad_flags"]})
        if "null_weather" in v["flags"]:
            null_weather_hours += 1
        if v["missing_pollutants"]:
            missing_pollutant_hours += 1

        w = evaluate_wetness(rec, cfg)
        if w["wet"] is None:
            continue

        valid_weather_hours += 1
        if w["wet"]:
            wet_hours += 1
            if w["polluted_wet"] is None:
                wet_hours_missing_aq += 1
            else:
                valid_aq_overlap_hours += 1
                if w["polluted_wet"]:
                    polluted_wet_hours += 1
        else:
            if w["aq_evaluated"]:
                valid_aq_overlap_hours += 1

    if valid_weather_hours == 0:
        tow_fraction: Optional[float] = None
        pollution_fraction: Optional[float] = None
        screening_score: Optional[float] = None
        screening_class = "No Data"
    else:
        tow_fraction = round(wet_hours / valid_weather_hours, 4)
        if valid_aq_overlap_hours > 0:
            pollution_fraction = round(polluted_wet_hours / valid_aq_overlap_hours, 4)
        else:
            pollution_fraction = None
        score_val = tow_fraction + cfg.POLLUTED_WET_WEIGHT * (
            pollution_fraction if pollution_fraction is not None else 0.0
        )
        screening_score = round(score_val, 4)
        screening_class = _classify_screening_score(screening_score, cfg)

    source_verified = bool(getattr(cfg, "SOURCE_VERIFIED", False)) and bool(
        getattr(cfg, "ISO_COEFFICIENTS", None)
    )
    classification_note = (
        "ISO 9223 coefficients marked source_verified=True in config.py."
        if source_verified
        else config.DISCLAIMER_CLASS
    )

    return {
        "label": label,
        "start_ts": format_ts(ordered[0][0]) if ordered else None,
        "end_ts": format_ts(ordered[-1][0] + timedelta(hours=1)) if ordered else None,
        "total_hours": total_hours,
        "valid_weather_hours": valid_weather_hours,
        "null_weather_hours": null_weather_hours,
        "bad_data_hours": bad_data_hours,
        "bad_data_summary": dict(bad_flag_counts),
        "bad_data_samples": bad_data_samples,
        "wet_hours": wet_hours,
        "valid_aq_overlap_hours": valid_aq_overlap_hours,
        "polluted_wet_hours": polluted_wet_hours,
        "wet_hours_missing_aq": wet_hours_missing_aq,
        "missing_pollutant_hours": missing_pollutant_hours,
        "tow_fraction": tow_fraction,
        "pollution_fraction": pollution_fraction,
        "screening_score": screening_score,
        "screening_class": screening_class,
        "source_verified": source_verified,
        "classification_note": classification_note,
        "chloride_note": config.DISCLAIMER_CHLORIDE,
        "air_quality_note": config.DISCLAIMER_AQ,
    }


def check_coating_hour(record: Dict[str, Any], cfg: Any = config) -> Tuple[bool, List[str]]:
    """Return (qualifies, reasons_failed) for a coating/painting hour."""
    reasons: List[str] = []
    t_val = _to_float(record.get("T"))
    rh_val = _to_float(record.get("RH"))
    dew_val = _to_float(record.get("dew"))
    precip_val = _to_float(record.get("precip"))
    wind_val = _to_float(record.get("wind"))

    if t_val is None:
        reasons.append("null:T")
    if rh_val is None:
        reasons.append("null:RH")
    if dew_val is None:
        reasons.append("null:dew")
    if precip_val is None:
        reasons.append("null:precip")
    if wind_val is None:
        reasons.append("null:wind")

    if rh_val is not None:
        if rh_val > cfg.MAX_VALID_RH:
            reasons.append("bad_data:rh_above_100")
        elif rh_val < cfg.MIN_VALID_RH:
            reasons.append("bad_data:rh_below_0")
        elif rh_val > cfg.MAX_RH:
            reasons.append(f"RH>{cfg.MAX_RH:g}%")

    if t_val is not None and dew_val is not None:
        if dew_val > t_val:
            reasons.append("bad_data:dew_above_temp")
        else:
            margin = round(t_val - dew_val, 6)
            if margin < cfg.DEW_MARGIN:
                reasons.append(f"dew_margin<{cfg.DEW_MARGIN:g}C")

    if precip_val is not None:
        if precip_val < 0.0:
            reasons.append("bad_data:negative_precip")
        elif precip_val != 0.0:
            reasons.append(f"precip={precip_val:g}mm")

    if wind_val is not None:
        if wind_val < 0.0:
            reasons.append("bad_data:negative_wind")
        elif wind_val > cfg.MAX_SPRAY_WIND:
            reasons.append(f"wind>{cfg.MAX_SPRAY_WIND:g}km/h")

    return (len(reasons) == 0, reasons)


def check_welding_hour(record: Dict[str, Any], cfg: Any = config) -> Tuple[bool, List[str]]:
    """Return (qualifies, reasons_failed) for a welding/outdoor work hour."""
    reasons: List[str] = []
    precip_val = _to_float(record.get("precip"))
    wind_val = _to_float(record.get("wind"))

    if precip_val is None:
        reasons.append("null:precip")
    elif precip_val < 0.0:
        reasons.append("bad_data:negative_precip")
    elif precip_val != 0.0:
        reasons.append(f"precip={precip_val:g}mm")

    if wind_val is None:
        reasons.append("null:wind")
    elif wind_val < 0.0:
        reasons.append("bad_data:negative_wind")
    elif wind_val > cfg.MAX_WELD_WIND:
        reasons.append(f"wind>{cfg.MAX_WELD_WIND:g}km/h")

    return (len(reasons) == 0, reasons)


def _get_window_checker(
    window_type: str,
) -> Callable[[Dict[str, Any], Any], Tuple[bool, List[str]]]:
    if window_type == "coating":
        return check_coating_hour
    if window_type == "welding":
        return check_welding_hour
    raise ValueError(f"Unsupported window_type: {window_type!r}. Use 'coating' or 'welding'.")


def plan_windows(
    forecast_records: List[Dict[str, Any]],
    window_type: str,
    cfg: Any = config,
) -> List[Dict[str, Any]]:
    """Find consecutive qualifying windows (>= MIN_HOURS) with adjacent failure reasons."""
    checker = _get_window_checker(window_type)
    ordered = _sort_dedupe_records(forecast_records)
    if not ordered:
        return []

    evaluated: List[Tuple[datetime, bool, List[str]]] = []
    for dt, rec in ordered:
        ok, reasons = checker(rec, cfg)
        evaluated.append((dt, ok, reasons))

    windows: List[Dict[str, Any]] = []
    run_start: Optional[int] = None
    run_end: Optional[int] = None

    def flush_run(start_idx: int, end_idx: int) -> None:
        count = end_idx - start_idx + 1
        if count < cfg.MIN_HOURS:
            return
        start_dt = evaluated[start_idx][0]
        last_dt = evaluated[end_idx][0]
        end_dt = last_dt + timedelta(hours=1)

        before_info: Optional[Dict[str, Any]] = None
        if start_idx > 0:
            prev_dt, _, prev_reasons = evaluated[start_idx - 1]
            expected_prev = start_dt - timedelta(hours=1)
            if prev_dt == expected_prev:
                before_info = {"ts": format_ts(prev_dt), "reasons": prev_reasons}
            else:
                before_info = {"ts": format_ts(expected_prev), "reasons": ["missing_hour_record"]}

        after_info: Optional[Dict[str, Any]] = None
        if end_idx + 1 < len(evaluated):
            next_dt, _, next_reasons = evaluated[end_idx + 1]
            expected_next = last_dt + timedelta(hours=1)
            if next_dt == expected_next:
                after_info = {"ts": format_ts(next_dt), "reasons": next_reasons}
            else:
                after_info = {"ts": format_ts(expected_next), "reasons": ["missing_hour_record"]}

        windows.append(
            {
                "start": format_ts(start_dt),
                "end": format_ts(end_dt),
                "type": window_type,
                "hours": count,
                "reasons_failed_for_adjacent_hours": {
                    "before": before_info,
                    "after": after_info,
                },
            }
        )

    for idx, (dt, ok, _) in enumerate(evaluated):
        if ok:
            if run_start is None:
                run_start = idx
                run_end = idx
            elif evaluated[run_end][0] + timedelta(hours=1) == dt:
                run_end = idx
            else:
                flush_run(run_start, run_end)
                run_start = idx
                run_end = idx
        else:
            if run_start is not None and run_end is not None:
                flush_run(run_start, run_end)
                run_start = None
                run_end = None

    if run_start is not None and run_end is not None:
        flush_run(run_start, run_end)

    return windows


def summarize_failure_reasons(
    forecast_records: List[Dict[str, Any]],
    window_type: str,
    cfg: Any = config,
    top_n: int = 5,
) -> List[Dict[str, Any]]:
    """Count top reasons hours failed qualification over the forecast horizon."""
    checker = _get_window_checker(window_type)
    counts: Counter = Counter()
    for _, rec in _sort_dedupe_records(forecast_records):
        ok, reasons = checker(rec, cfg)
        if not ok:
            for reason in reasons:
                counts[reason] += 1
    return [{"reason": r, "hours": c} for r, c in counts.most_common(top_n)]


def evaluate_exposure_ledger(
    assets: List[Dict[str, Any]],
    combined_records: List[Dict[str, Any]],
    as_of: Optional[datetime] = None,
    cfg: Any = config,
) -> Dict[str, Any]:
    """Compute cumulative weather-exposure priority scores and rank assets descending."""
    as_of_dt = (as_of or datetime.now(cfg.PKT)).astimezone(cfg.PKT).replace(
        minute=0, second=0, microsecond=0
    )

    if not assets:
        return {
            "empty_ledger": True,
            "status": "empty_ledger",
            "message": "No assets in exposure ledger.",
            "as_of": format_ts(as_of_dt),
            "inspect_threshold": cfg.INSPECT_THRESHOLD,
            "inspect_now_count": 0,
            "items": [],
            "output_note": config.DISCLAIMER_LEDGER,
            "sensitivity_note": config.DISCLAIMER_SENSITIVITY,
        }

    ordered = _sort_dedupe_records(combined_records)
    earliest_data_dt = ordered[0][0] if ordered else None

    items: List[Dict[str, Any]] = []
    has_example_assets = False

    for asset in assets:
        asset_id = str(asset.get("asset_id", "")).strip()
        name = str(asset.get("name", "")).strip()
        a_type = str(asset.get("type", "")).strip()
        coating_state = str(asset.get("coating_state", "")).strip()
        last_service_raw = asset.get("last_service_date")
        is_example = bool(asset.get("is_example", False)) or (
            str(asset.get("notes", "")).strip().lower() == config.DISCLAIMER_DEMO_ASSETS.lower()
        )
        if is_example:
            has_example_assets = True

        base_item: Dict[str, Any] = {
            "asset_id": asset_id,
            "name": name,
            "type": a_type,
            "coating_state": coating_state,
            "last_service_date": str(last_service_raw) if last_service_raw is not None else "",
            "is_example": is_example,
            "notes": asset.get("notes") or "",
            "wet_hours": 0,
            "polluted_wet_hours": 0,
            "wet_hours_missing_aq": 0,
            "exposure_hours": 0,
            "valid_weather_hours": 0,
            "bad_data_hours": 0,
            "missing_data_hours": 0,
            "sensitivity": None,
            "priority_score": 0.0,
            "inspect_now": False,
            "data_coverage_partial": False,
            "earliest_data_ts": format_ts(earliest_data_dt) if earliest_data_dt else None,
            "status": "ok",
            "warning": None,
        }

        type_map = cfg.SENSITIVITY.get(a_type)
        if type_map is None or coating_state not in type_map:
            base_item["status"] = "unknown_asset_config"
            base_item["warning"] = f"Unknown type/coating_state: {a_type}/{coating_state}."
            items.append(base_item)
            continue

        sensitivity = float(type_map[coating_state])
        base_item["sensitivity"] = sensitivity

        start_dt: Optional[datetime] = None
        if isinstance(last_service_raw, str) and "T" in last_service_raw:
            start_dt = parse_ts(last_service_raw)
        else:
            parsed_d = parse_date(last_service_raw)
            if parsed_d is not None:
                start_dt = datetime(parsed_d.year, parsed_d.month, parsed_d.day, 0, 0, tzinfo=cfg.PKT)

        if start_dt is None:
            base_item["status"] = "invalid_service_date"
            base_item["warning"] = f"Invalid last_service_date: {last_service_raw!r}."
            items.append(base_item)
            continue

        if start_dt > as_of_dt:
            base_item["status"] = "future_service_date"
            base_item["warning"] = "last_service_date is in the future; exposure set to 0."
            items.append(base_item)
            continue

        if not ordered:
            base_item["status"] = "no_weather_data"
            base_item["warning"] = "No weather data available for exposure calculation."
            items.append(base_item)
            continue

        if earliest_data_dt is not None and start_dt < earliest_data_dt:
            base_item["data_coverage_partial"] = True
            base_item["warning"] = (
                f"Weather history starts at {format_ts(earliest_data_dt)}; "
                f"exposure before that date is not covered."
            )

        wet_h = 0
        pol_wet_h = 0
        wet_missing_aq = 0
        exp_h = 0
        valid_h = 0
        bad_h = 0
        missing_h = 0

        for dt, rec in ordered:
            if dt < start_dt or dt > as_of_dt:
                continue
            exp_h += 1
            v = validate_hour(rec, cfg)
            if v["has_bad_weather"]:
                bad_h += 1
            if "null_weather" in v["flags"]:
                missing_h += 1
            w = evaluate_wetness(rec, cfg)
            if w["wet"] is None:
                continue
            valid_h += 1
            if w["wet"]:
                wet_h += 1
                if w["polluted_wet"] is True:
                    pol_wet_h += 1
                elif w["polluted_wet"] is None:
                    wet_missing_aq += 1

        score = round((wet_h + cfg.POLLUTED_WET_WEIGHT * pol_wet_h) * sensitivity, 2)
        base_item["wet_hours"] = wet_h
        base_item["polluted_wet_hours"] = pol_wet_h
        base_item["wet_hours_missing_aq"] = wet_missing_aq
        base_item["exposure_hours"] = exp_h
        base_item["valid_weather_hours"] = valid_h
        base_item["bad_data_hours"] = bad_h
        base_item["missing_data_hours"] = missing_h
        base_item["priority_score"] = score
        base_item["inspect_now"] = score > cfg.INSPECT_THRESHOLD
        items.append(base_item)

    items.sort(key=lambda x: (-x["priority_score"], x["asset_id"]))
    for rank, item in enumerate(items, start=1):
        item["rank"] = rank

    inspect_now_count = sum(1 for item in items if item["inspect_now"])

    return {
        "empty_ledger": False,
        "status": "ok",
        "as_of": format_ts(as_of_dt),
        "inspect_threshold": cfg.INSPECT_THRESHOLD,
        "inspect_now_count": inspect_now_count,
        "contains_example_assets": has_example_assets,
        "example_assets_label": config.DISCLAIMER_DEMO_ASSETS if has_example_assets else None,
        "items": items,
        "output_note": config.DISCLAIMER_LEDGER,
        "sensitivity_note": config.DISCLAIMER_SENSITIVITY,
    }


def _select_current_record(
    combined_records: List[Dict[str, Any]],
    as_of_dt: datetime,
) -> Optional[Dict[str, Any]]:
    """Select the record at or immediately before as_of_dt (fallback: earliest available)."""
    ordered = _sort_dedupe_records(combined_records)
    if not ordered:
        return None
    candidates = [pair for pair in ordered if pair[0] <= as_of_dt]
    if candidates:
        return candidates[-1][1]
    return ordered[0][1]


def analyze_city(
    city: str,
    data_bundle: Dict[str, Any],
    assets: List[Dict[str, Any]],
    as_of: Optional[datetime] = None,
    cfg: Any = config,
) -> Dict[str, Any]:
    """Run full pure-Python analysis for one city and emit a strict JSON-serializable dict."""
    if as_of is not None:
        as_of_dt = as_of.astimezone(cfg.PKT).replace(minute=0, second=0, microsecond=0)
    else:
        fetched_dt = parse_ts(data_bundle.get("fetched_at"))
        as_of_dt = (fetched_dt or datetime.now(cfg.PKT)).astimezone(cfg.PKT).replace(
            minute=0, second=0, microsecond=0
        )

    history_records = data_bundle.get("history_records") or []
    forecast_records = data_bundle.get("forecast_records") or []
    combined_records = data_bundle.get("combined_records") or []

    waqi_info = data_bundle.get("waqi") or {"available": False, "label": config.DISCLAIMER_WAQI_ABSENT}
    disclaimers = {
        "air_quality": config.DISCLAIMER_AQ,
        "waqi": waqi_info.get("label", config.DISCLAIMER_WAQI_ABSENT),
        "classification": config.DISCLAIMER_CLASS,
        "chloride": config.DISCLAIMER_CHLORIDE,
        "surface_temperature": config.DISCLAIMER_SURFACE_TEMP,
        "exposure_ledger": config.DISCLAIMER_LEDGER,
        "sensitivity": config.DISCLAIMER_SENSITIVITY,
        "stale_banner": data_bundle.get("stale_banner"),
    }

    if not combined_records and not forecast_records and not history_records:
        ledger = evaluate_exposure_ledger(assets, [], as_of=as_of_dt, cfg=cfg)
        return {
            "city": city,
            "coordinates": data_bundle.get("coordinates"),
            "status": "no_data",
            "message": f"No weather or air-quality data available for {city}.",
            "as_of": format_ts(as_of_dt),
            "snapshot_timestamp": data_bundle.get("snapshot_timestamp"),
            "is_stale": bool(data_bundle.get("is_stale", True)),
            "stale_banner": data_bundle.get("stale_banner") or f"NO DATA — {city} has no cached snapshot.",
            "fetch_errors": data_bundle.get("fetch_errors") or [],
            "waqi": waqi_info,
            "current_conditions": None,
            "corrosivity_history": compute_corrosivity_screening([], label="history_30d", cfg=cfg),
            "corrosivity_forecast": compute_corrosivity_screening([], label="forecast_7d", cfg=cfg),
            "coating_windows": [],
            "welding_windows": [],
            "coating_failure_reasons": [],
            "welding_failure_reasons": [],
            "ledger": ledger,
            "disclaimers": disclaimers,
        }

    upcoming_forecast: List[Dict[str, Any]] = []
    for dt, rec in _sort_dedupe_records(forecast_records):
        if dt >= as_of_dt:
            upcoming_forecast.append(rec)
    active_forecast = upcoming_forecast if upcoming_forecast else forecast_records

    current_rec = _select_current_record(combined_records or forecast_records, as_of_dt)
    current_conditions: Optional[Dict[str, Any]] = None
    if current_rec is not None:
        t_val = _to_float(current_rec.get("T"))
        dew_val = _to_float(current_rec.get("dew"))
        dew_margin = round(t_val - dew_val, 2) if (t_val is not None and dew_val is not None) else None
        validation = validate_hour(current_rec, cfg)
        wetness = evaluate_wetness(current_rec, cfg)
        coat_ok, coat_reasons = check_coating_hour(current_rec, cfg)
        weld_ok, weld_reasons = check_welding_hour(current_rec, cfg)
        current_conditions = {
            "record": current_rec,
            "dew_margin_c": dew_margin,
            "validation_flags": validation["flags"],
            "has_bad_weather": validation["has_bad_weather"],
            "wet": wetness["wet"],
            "polluted_wet": wetness["polluted_wet"],
            "wetness_reasons": wetness["reasons"],
            "coating_ok": coat_ok,
            "coating_fail_reasons": coat_reasons,
            "welding_ok": weld_ok,
            "welding_fail_reasons": weld_reasons,
        }

    corrosivity_history = compute_corrosivity_screening(history_records, label="history_30d", cfg=cfg)
    corrosivity_forecast = compute_corrosivity_screening(active_forecast, label="forecast_7d", cfg=cfg)
    coating_windows = plan_windows(active_forecast, "coating", cfg=cfg)
    welding_windows = plan_windows(active_forecast, "welding", cfg=cfg)
    coating_failures = summarize_failure_reasons(active_forecast, "coating", cfg=cfg)
    welding_failures = summarize_failure_reasons(active_forecast, "welding", cfg=cfg)
    ledger = evaluate_exposure_ledger(assets, combined_records, as_of=as_of_dt, cfg=cfg)

    return {
        "city": city,
        "coordinates": data_bundle.get("coordinates"),
        "status": "ok",
        "as_of": format_ts(as_of_dt),
        "snapshot_timestamp": data_bundle.get("snapshot_timestamp"),
        "fetched_at": data_bundle.get("fetched_at"),
        "is_stale": bool(data_bundle.get("is_stale", False)),
        "stale_banner": data_bundle.get("stale_banner"),
        "source_status": data_bundle.get("source_status") or {},
        "fetch_errors": data_bundle.get("fetch_errors") or [],
        "waqi": waqi_info,
        "current_conditions": current_conditions,
        "corrosivity_history": corrosivity_history,
        "corrosivity_forecast": corrosivity_forecast,
        "thresholds_used": {
            "wet_rh_pct": cfg.WET_RH_THRESHOLD,
            "wet_temp_c": cfg.WET_TEMP_THRESHOLD,
            "so2_limit_ug_m3": cfg.SO2_LIMIT,
            "pm25_limit_ug_m3": cfg.PM25_LIMIT,
            "polluted_wet_weight": cfg.POLLUTED_WET_WEIGHT,
            "max_rh_pct": cfg.MAX_RH,
            "dew_margin_c": cfg.DEW_MARGIN,
            "max_spray_wind_kmh": cfg.MAX_SPRAY_WIND,
            "max_weld_wind_kmh": cfg.MAX_WELD_WIND,
            "min_window_hours": cfg.MIN_HOURS,
            "inspect_threshold": cfg.INSPECT_THRESHOLD,
            "source_verified": bool(getattr(cfg, "SOURCE_VERIFIED", False)),
        },
        "coating_windows": coating_windows,
        "welding_windows": welding_windows,
        "coating_failure_reasons": coating_failures,
        "welding_failure_reasons": welding_failures,
        "ledger": ledger,
        "disclaimers": disclaimers,
    }

            