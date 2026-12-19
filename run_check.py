"""Quick end-to-end check: run risk_engine on sample_data.json (or live data)."""

import json
import os
import sys
from datetime import datetime, timedelta

import config
import data_fetch
import risk_engine


def main() -> None:
    city = sys.argv[1] if len(sys.argv) > 1 else config.DEFAULT_CITY
    use_live = "--live" in sys.argv

    if use_live:
        bundle = data_fetch.get_city_data(
            city,
            use_cache_fallback=True,
            )
        print(f"Loaded live data for: {city}")
    elif os.path.exists(config.SAMPLE_DATA_PATH):
        with open(config.SAMPLE_DATA_PATH, "r", encoding="utf-8") as f:
            bundle = json.load(f)
        print(f"Loaded offline sample: {config.SAMPLE_DATA_PATH}")
    else:
        bundle = data_fetch.get_city_data(city, use_cache_fallback=True)
        print(f"Loaded live data for: {city}")

    today_pkt = datetime.now(config.PKT).date()

    assets = []

    for template in config.STARTER_ASSET_TEMPLATES:
        service_date = today_pkt - timedelta(
            days=int(template["days_ago"])
        )

        asset = {
            "asset_id": template["asset_id"],
            "name": template["name"],
            "type": template["type"],
            "coating_state": template["coating_state"],
            "last_service_date": service_date.isoformat(),
            "notes": template["notes"],
            "is_example": True,
        }

        assets.append(asset)

    result = risk_engine.analyze_city(city, bundle, assets)

    print(f"City     : {result.get('city')}")
    print(f"Status   : {result.get('status')}")
    print(f"Stale?   : {result.get('is_stale')}")
    print(f"Coating windows : {len(result.get('coating_windows', []))}")
    print(f"Welding windows : {len(result.get('welding_windows', []))}")
    print(f"History class   : {result.get('corrosivity_history', {}).get('screening_class')}")
    print(f"Forecast class  : {result.get('corrosivity_forecast', {}).get('screening_class')}")
    print(f"Ledger items    : {len(result.get('ledger', {}).get('items', []))}")


if __name__ == "__main__":
    main()
