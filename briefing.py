"""Gemini maintenance briefings and human approval workflow."""

from __future__ import annotations

import time
import json
import os
import re
import sqlite3
import unicodedata
from datetime import datetime
from decimal import Decimal, InvalidOperation
from typing import Any, Optional

import config
import data_fetch

from google import genai
from google.genai import types


MODEL_NAME = os.getenv("GEMINI_MODEL", "gemini-3.8-flash")

RESPONSE_SCHEMA = {
    "type": "OBJECT",
    "properties": {
        "english": {"type": "STRING"},
        "urdu": {"type": "STRING"},
    },
    "required": ["english", "urdu"],
    "propertyOrdering": ["english", "urdu"],
}


SYSTEM_INSTRUCTIONS = """
You are a technical maintenance-briefing assistant for industrial plant engineers.

Produce a concise, factual shift briefing in English and simple, technically accurate Urdu.

STRICT RULES:

1. Return exactly the JSON fields required by the response schema: english and urdu.
2. Use only facts and numerical values present in the supplied analysis.
3. Do not invent corrosion rates, measurements, ISO 9223 classifications,
   sensor readings, dates, thresholds, or maintenance recommendations.
4. Never describe screening scores or asset-priority scores as measured
   corrosion rates or physical measurements.
5. Always state that air-quality data is model-based and not station-validated.
6. Always state that corrosion and coating results are screening estimates only.
7. If data is missing, incomplete, stale, or invalid, explicitly communicate
   the relevant limitation.
8. Keep both summaries concise and useful to a plant engineer.
9. Do not spell out additional numerical values in words.
10. Never claim that an asset is safe based only on screening results.
11. Never use "allowed", "permitted", "authorized", "approved", or equivalent
    language to describe a weather-screening result.
12. For coating:
    - If configured checks fail, state that coating screening failed and
      identify the supplied failure reason.
    - Do not state that coating work is prohibited or unsafe.
13. For welding:
    - If configured checks pass, state only that welding passed the
      configured weather-screening checks.
    - Explicitly clarify that this does not authorize welding or establish
      site safety.
14. For asset inspection:
    - Explain that priority scores are model-derived screening values.
    - If inspect_now is true, describe the asset as flagged for inspection
      according to the configured prioritization rules.
    - Do not interpret the score as a measured corrosion rate or proof of damage.
15. Never turn an asset-priority flag into an automatic maintenance decision.
16. English and Urdu must communicate the same technical facts, limitations,
    screening outcomes, and operational caveats.
17. Do not omit important data-quality limitations supplied in the analysis.
18. State that physical site verification and qualified human review are
    required before operational decisions.

19. When forecast data-quality metrics are available, report both
    wet_hours_missing_aq and missing_pollutant_hours.

20. Explain that wet hours without air-quality observations cannot be
    treated as hours with confirmed pollutant exposure.

21. Write natural, professional Urdu suitable for an industrial
    plant operator. Do not merely transliterate English sentences.

22. Explain technical terms in Urdu while retaining their original
    identifiers in parentheses when useful.

23. Preserve exact asset IDs, numerical values, thresholds, and
    measurement units in both languages.

24. Translate dew_margin<3C into a clear Urdu explanation:
    the difference between air temperature and dew point is below
    the configured 3°C threshold. Use the actual supplied values.

25. Use standard scientific units consistently:
    °C, km/h, µg/m³.

26. Describe total_hours as the number of unique forecast records
    (hourly observations), not as valid weather hours.

27. Keep English and Urdu summaries factually equivalent.
    Do not introduce additional facts or numbers in either language.

"""



def _briefing_payload(analysis: dict[str, Any]) -> dict[str, Any]:
    """Select the relevant risk-engine fields for the language model."""

    if not isinstance(analysis, dict):
        raise TypeError("analysis must be a dictionary")

    return {
        "city": analysis.get("city"),
        "status": analysis.get("status"),
        "as_of": analysis.get("as_of"),
        "is_stale": analysis.get("is_stale"),
        "stale_banner": analysis.get("stale_banner"),
        "source_status": analysis.get("source_status"),
        "current_conditions": analysis.get("current_conditions"),
        "corrosivity_history": analysis.get("corrosivity_history"),
        "corrosivity_forecast": analysis.get("corrosivity_forecast"),
        "coating_windows": analysis.get("coating_windows"),
        "welding_windows": analysis.get("welding_windows"),
        "coating_failure_reasons": analysis.get("coating_failure_reasons"),
        "welding_failure_reasons": analysis.get("welding_failure_reasons"),
        "ledger": analysis.get("ledger"),
        "disclaimers": analysis.get("disclaimers"),
        "thresholds_used": analysis.get("thresholds_used"),
    }

def briefing_matches_analysis(
    saved_briefing: dict[str, Any],
    analysis: dict[str, Any],
) -> bool:
    """Check whether a saved briefing matches the current analysis."""

    try:
        saved_payload = json.loads(saved_briefing["source_json"])
        current_payload = _briefing_payload(analysis)

        saved_normalized = json.dumps(
            saved_payload,
            sort_keys=True,
            ensure_ascii=False,
            default=str,
        )

        current_normalized = json.dumps(
            current_payload,
            sort_keys=True,
            ensure_ascii=False,
            default=str,
        )

        return saved_normalized == current_normalized

    except (KeyError, TypeError, ValueError, json.JSONDecodeError):
        return False
    
def _normalise_number(value: str) -> Optional[Decimal]:
    """Convert a numeric token, including Unicode digits, to Decimal."""

    normalized = "".join(
        str(unicodedata.digit(char)) if char.isdigit() else char
        for char in value
    )
    normalized = normalized.rstrip("%")

    try:
        return Decimal(normalized).normalize()
    except InvalidOperation:
        return None


def _numeric_values(text: str) -> set[Decimal]:
    """Extract numeric tokens from text."""

    tokens = re.findall(r"(?<![\w.])-?\d+(?:\.\d+)?%?", text)
    values = {_normalise_number(token) for token in tokens}
    return {value for value in values if value is not None}


def validate_briefing(
    result: Any,
    source_payload: dict[str, Any],
) -> tuple[bool, str]:
    """Validate exact keys, non-empty text, and numeric grounding."""

    if not isinstance(result, dict):
        return False, "Response is not a JSON object."

    if set(result.keys()) != {"english", "urdu"}:
        return False, "Response must contain exactly english and urdu keys."

    english = result.get("english")
    urdu = result.get("urdu")

    if not isinstance(english, str) or not english.strip():
        return False, "English briefing is empty or invalid."

    if not isinstance(urdu, str) or not urdu.strip():
        return False, "Urdu briefing is empty or invalid."

    source_text = json.dumps(
        source_payload,
        ensure_ascii=False,
        default=str,
    )
    allowed_numbers = _numeric_values(source_text)
    generated_numbers = _numeric_values(english + "\n" + urdu)

    unsupported = generated_numbers - allowed_numbers

    if unsupported:
        return False, (
            "Briefing contains numeric values absent from the input: "
            + ", ".join(str(number) for number in sorted(unsupported))
        )

    return True, "Validation passed."


def _fallback_briefing(analysis: dict[str, Any]) -> dict[str, str]:
    """Return a conservative briefing when Gemini is unavailable."""

    city = str(analysis.get("city") or "Selected city")
    stale = analysis.get("is_stale") is True

    if stale:
        english = (
            f"{city}: The available data is marked stale. "
            "Do not use this briefing as the basis for a maintenance-window "
            "decision until the data is refreshed and reviewed. "
            "Air-quality data is model-based, not station-validated. "
            "Corrosion and coating results are screening estimates only."
        )
        urdu = (
            f"{city}: دستیاب ڈیٹا پرانا نشان زد ہے۔ "
            "ڈیٹا تازہ اور جانچنے تک اس بریفنگ کی بنیاد پر "
            "مینٹیننس ونڈو کا فیصلہ نہ کریں۔ "
            "ہوا کے معیار کا ڈیٹا کمپیوٹر ماڈل پر مبنی ہے، "
            "مقامی اسٹیشن سے تصدیق شدہ نہیں۔ "
            "زنگ اور کوٹنگ کے نتائج صرف ابتدائی تخمینے ہیں۔"
        )
    else:
        english = (
            f"{city}: Review the dashboard's current conditions, "
            "coating and welding windows, and asset-priority ledger "
            "before scheduling work. Air-quality data is model-based, "
            "not station-validated. Corrosion and coating results "
            "are screening estimates only."
        )
        urdu = (
            f"{city}: کام کا شیڈول بنانے سے پہلے ڈیش بورڈ کی موجودہ "
            "صورتحال، کوٹنگ اور ویلڈنگ کے اوقات، اور اثاثوں کی ترجیحی "
            "فہرست کا جائزہ لیں۔ ہوا کے معیار کا ڈیٹا کمپیوٹر ماڈل پر "
            "مبنی ہے، مقامی اسٹیشن سے تصدیق شدہ نہیں۔ "
            "زنگ اور کوٹنگ کے نتائج صرف ابتدائی تخمینے ہیں۔"
        )

    return {"english": english, "urdu": urdu}


def generate_briefing(
    analysis: dict[str, Any],
    api_key: Optional[str] = None,
    model: Optional[str] = None,
) -> dict[str, Any]:
    """
    Generate and validate English/Urdu summaries.

    Returns a result dictionary. If generation or validation fails twice,
    returns a safe fallback instead.
    """

    payload = _briefing_payload(analysis)
    selected_model = model or MODEL_NAME
    key = api_key or os.getenv("GEMINI_API_KEY")

    if not key:
        return {
            **_fallback_briefing(analysis),
            "source": "fallback",
            "model": None,
            "validation_passed": False,
            "error": "GEMINI_API_KEY is not configured.",
        }

    prompt = (
        SYSTEM_INSTRUCTIONS
        + "\n\nAnalyze the following project data:\n"
        + json.dumps(payload, ensure_ascii=False, default=str)
    )

    
    client = genai.Client(api_key=key)
    last_error = "Generation failed."

    max_attempts = 3
    retry_delays = [2, 5]

    for attempt in range(max_attempts):
        try:
            response = client.models.generate_content(
                model=selected_model,
                contents=prompt,
                config=types.GenerateContentConfig(
                    response_mime_type="application/json",
                    response_schema=RESPONSE_SCHEMA,
                    temperature=0.2,
                ),
            )

            if not response.text:
                raise ValueError("Gemini returned an empty response.")

            generated = json.loads(response.text)
            valid, message = validate_briefing(generated, payload)

            if valid:
                return {
                    "english": generated["english"].strip(),
                    "urdu": generated["urdu"].strip(),
                    "source": "gemini",
                    "model": selected_model,
                    "validation_passed": True,
                    "error": None,
                }

            last_error = message

            prompt += (
                "\n\nYour previous response failed validation: "
                + message
                + "\nGenerate a corrected response using only the supplied data."
            )

        except Exception as exc:
            last_error = f"{type(exc).__name__}: {exc}"

            error_text = str(exc).lower()
            retryable = any(
                marker in error_text
                for marker in (
                    "503",
                    "429",
                    "500",
                    "502",
                    "504",
                    "unavailable",
                    "resource_exhausted",
                    "deadline_exceeded",
                )
            )

            if not retryable:
                break

        if attempt < max_attempts - 1:
            time.sleep(retry_delays[attempt])

    return {
        **_fallback_briefing(analysis),
        "source": "fallback",
        "model": selected_model,
        "validation_passed": False,
        "error": last_error,
    }



def init_briefing_store(db_path: Optional[str] = None) -> str:
    """Create the SQLite briefing table."""

    path = db_path or config.DB_PATH
    data_fetch.init_db(path)

    with sqlite3.connect(path) as conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS briefings (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                city TEXT NOT NULL,
                created_at TEXT NOT NULL,
                status TEXT NOT NULL DEFAULT 'draft'
                    CHECK(status IN ('draft', 'issued')),
                english TEXT NOT NULL,
                urdu TEXT NOT NULL,
                source TEXT NOT NULL,
                model TEXT,
                validation_passed INTEGER NOT NULL,
                source_json TEXT NOT NULL,
                issued_at TEXT,
                approved_by TEXT
            )
            """
        )
        conn.execute(
            """
            CREATE INDEX IF NOT EXISTS idx_briefings_city_created
            ON briefings(city, created_at)
            """
        )

    return path


def save_draft(
    analysis: dict[str, Any],
    briefing: dict[str, Any],
    db_path: Optional[str] = None,
) -> int:
    """Persist a generated briefing as draft. It is not issued automatically."""

    path = init_briefing_store(db_path)
    payload = _briefing_payload(analysis)
    created_at = datetime.now(config.PKT).isoformat()

    with sqlite3.connect(path) as conn:
        cursor = conn.execute(
            """
            INSERT INTO briefings (
                city, created_at, status, english, urdu,
                source, model, validation_passed, source_json
            )
            VALUES (?, ?, 'draft', ?, ?, ?, ?, ?, ?)
            """,
            (
                str(analysis.get("city") or "Unknown"),
                created_at,
                briefing["english"],
                briefing["urdu"],
                briefing.get("source", "unknown"),
                briefing.get("model"),
                int(bool(briefing.get("validation_passed"))),
                json.dumps(payload, ensure_ascii=False, default=str),
            ),
        )
        return int(cursor.lastrowid)


def approve_briefing(
    briefing_id: int,
    approved_by: str = "",
    db_path: Optional[str] = None,
    analysis: Optional[dict[str, Any]] = None,
) -> bool:
    """Issue a draft only if it still matches the current analysis."""

    if not approved_by.strip() or analysis is None:
        return False

    path = init_briefing_store(db_path)
    issued_at = datetime.now(config.PKT).isoformat()

    with sqlite3.connect(path) as conn:
        conn.row_factory = sqlite3.Row

        row = conn.execute(
            """
            SELECT source_json, status
            FROM briefings
            WHERE id = ?
            """,
            (briefing_id,),
        ).fetchone()

        if row is None or row["status"] != "draft":
            return False

        saved_briefing = {"source_json": row["source_json"]}

        if not briefing_matches_analysis(saved_briefing, analysis):
            return False

        cursor = conn.execute(
            """
            UPDATE briefings
            SET status = 'issued',
                issued_at = ?,
                approved_by = ?
            WHERE id = ? AND status = 'draft'
            """,
            (issued_at, approved_by.strip(), briefing_id),
        )

        return cursor.rowcount == 1


def get_latest_briefing(
    city: Optional[str] = None,
    db_path: Optional[str] = None,
) -> Optional[dict[str, Any]]:
    """Return the latest saved briefing, optionally filtered by city."""

    path = init_briefing_store(db_path)

    with sqlite3.connect(path) as conn:
        conn.row_factory = sqlite3.Row

        if city:
            row = conn.execute(
                """
                SELECT * FROM briefings
                WHERE city = ?
                ORDER BY created_at DESC, id DESC
                LIMIT 1
                """,
                (city,),
            ).fetchone()
        else:
            row = conn.execute(
                """
                SELECT * FROM briefings
                ORDER BY created_at DESC, id DESC
                LIMIT 1
                """
            ).fetchone()

    return dict(row) if row else None