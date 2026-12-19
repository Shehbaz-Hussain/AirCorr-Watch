
"""SQLite persistence for AirCorr Watch asset records."""

from contextlib import closing
from datetime import date, datetime, timedelta
import sqlite3
import uuid
from typing import Any, Dict, List, Optional

import config
import data_fetch


def _validate_asset(
    name: str,
    city: str,
    asset_type: str,
    coating_state: str,
    last_service_date: str,
) -> None:
    """Validate asset fields before database insertion or update."""

    if not name.strip():
        raise ValueError("Asset name cannot be empty.")

    if city not in config.CITIES:
        raise ValueError(f"Unsupported city: {city}")

    if asset_type not in config.VALID_ASSET_TYPES:
        raise ValueError(f"Unsupported asset type: {asset_type}")

    if coating_state not in config.VALID_COATING_STATES:
        raise ValueError(f"Unsupported coating state: {coating_state}")

    try:
        service_date = date.fromisoformat(last_service_date)
    except (TypeError, ValueError):
        raise ValueError("Service date must use YYYY-MM-DD format.")

    if service_date > datetime.now(config.PKT).date():
        raise ValueError("Last service date cannot be in the future.")


def _ensure_schema(db_path: Optional[str] = None) -> str:
    """Create asset and application metadata tables."""

    path = data_fetch.init_db(db_path)

    with closing(sqlite3.connect(path)) as conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS assets (
                asset_id TEXT PRIMARY KEY,
                city TEXT NOT NULL,
                name TEXT NOT NULL,
                type TEXT NOT NULL,
                coating_state TEXT NOT NULL,
                last_service_date TEXT NOT NULL,
                notes TEXT NOT NULL DEFAULT '',
                is_example INTEGER NOT NULL DEFAULT 0,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            )
            """
        )

        conn.execute(
            """
            CREATE INDEX IF NOT EXISTS idx_assets_city
            ON assets(city)
            """
        )

        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS app_meta (
                meta_key TEXT PRIMARY KEY,
                meta_value TEXT NOT NULL
            )
            """
        )

        conn.commit()

    return path


def _seed_if_needed(path: str) -> None:
    """Insert starter assets once, without recreating deleted examples."""

    with closing(sqlite3.connect(path)) as conn:
        with conn:
            conn.execute("BEGIN IMMEDIATE")

            seeded = conn.execute(
                "SELECT meta_value FROM app_meta WHERE meta_key = ?",
                ("starter_assets_seeded",),
            ).fetchone()

            if seeded:
                return

            now = datetime.now(config.PKT).isoformat(timespec="seconds")
            today = datetime.now(config.PKT).date()

            for template in config.STARTER_ASSET_TEMPLATES:
                service_date = (
                    today - timedelta(days=int(template["days_ago"]))
                ).isoformat()

                conn.execute(
                    """
                    INSERT OR IGNORE INTO assets (
                        asset_id, city, name, type, coating_state,
                        last_service_date, notes, is_example,
                        created_at, updated_at
                    )
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        template["asset_id"],
                        config.DEFAULT_CITY,
                        template["name"],
                        template["type"],
                        template["coating_state"],
                        service_date,
                        template.get("notes", ""),
                        1,
                        now,
                        now,
                    ),
                )

            conn.execute(
                """
                INSERT INTO app_meta (meta_key, meta_value)
                VALUES (?, ?)
                """,
                ("starter_assets_seeded", "true"),
            )


def init_asset_store(db_path: Optional[str] = None) -> str:
    """Initialize asset storage and seed example assets once."""

    path = _ensure_schema(db_path)
    _seed_if_needed(path)
    return path


def seed_starter_assets(db_path: Optional[str] = None) -> None:
    """Public function to initialize the one-time starter asset seed."""

    init_asset_store(db_path)


def get_assets(
    city: Optional[str] = None,
    db_path: Optional[str] = None,
) -> List[Dict[str, Any]]:
    """Retrieve assets, optionally filtered by city."""

    path = init_asset_store(db_path)

    with closing(sqlite3.connect(path)) as conn:
        conn.row_factory = sqlite3.Row

        if city is None:
            rows = conn.execute(
                "SELECT * FROM assets ORDER BY city, asset_id"
            ).fetchall()
        else:
            rows = conn.execute(
                "SELECT * FROM assets WHERE city = ? ORDER BY asset_id",
                (city,),
            ).fetchall()

    results = []

    for row in rows:
        item = dict(row)
        item["is_example"] = bool(item["is_example"])
        results.append(item)

    return results


def add_asset(
    name: str,
    city: str,
    asset_type: str,
    coating_state: str,
    last_service_date: str,
    notes: str = "",
    db_path: Optional[str] = None,
) -> Dict[str, Any]:
    """Register a new asset and return its database record."""

    _validate_asset(
        name, city, asset_type, coating_state, last_service_date
    )

    path = init_asset_store(db_path)
    now = datetime.now(config.PKT).isoformat(timespec="seconds")
    asset_id = f"AST-{uuid.uuid4().hex[:10].upper()}"

    with closing(sqlite3.connect(path)) as conn:
        with conn:
            conn.execute(
                """
                INSERT INTO assets (
                    asset_id, city, name, type, coating_state,
                    last_service_date, notes, is_example,
                    created_at, updated_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, 0, ?, ?)
                """,
                (
                    asset_id,
                    city,
                    name.strip(),
                    asset_type,
                    coating_state,
                    last_service_date,
                    notes.strip(),
                    now,
                    now,
                ),
            )

    return next(
        asset for asset in get_assets(city, path)
        if asset["asset_id"] == asset_id
    )


def update_asset(
    asset_id: str,
    name: str,
    city: str,
    asset_type: str,
    coating_state: str,
    last_service_date: str,
    notes: str = "",
    db_path: Optional[str] = None,
) -> bool:
    """Update an existing asset. Return False if it does not exist."""

    _validate_asset(
        name, city, asset_type, coating_state, last_service_date
    )

    path = init_asset_store(db_path)
    now = datetime.now(config.PKT).isoformat(timespec="seconds")

    with closing(sqlite3.connect(path)) as conn:
        with conn:
            cursor = conn.execute(
                """
                UPDATE assets
                SET city = ?, name = ?, type = ?, coating_state = ?,
                    last_service_date = ?, notes = ?, updated_at = ?
                WHERE asset_id = ?
                """,
                (
                    city,
                    name.strip(),
                    asset_type,
                    coating_state,
                    last_service_date,
                    notes.strip(),
                    now,
                    asset_id,
                ),
            )

            return cursor.rowcount > 0


def delete_asset(
    asset_id: str,
    db_path: Optional[str] = None,
) -> bool:
    """Delete an asset. Return False if it does not exist."""

    path = init_asset_store(db_path)

    with closing(sqlite3.connect(path)) as conn:
        with conn:
            cursor = conn.execute(
                "DELETE FROM assets WHERE asset_id = ?",
                (asset_id,),
            )

            return cursor.rowcount > 0
