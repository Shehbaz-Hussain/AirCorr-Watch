"""Fetch one live city bundle and save it to sample_data.json for offline testing."""

import json
import sys

import config
import data_fetch


def main() -> None:
    city = sys.argv[1] if len(sys.argv) > 1 else config.DEFAULT_CITY
    if city not in config.CITIES:
        print(f"Unknown city: {city}. Available: {list(config.CITIES.keys())}")
        sys.exit(1)

    print(f"Fetching live Open-Meteo data for {city}...")
    bundle = data_fetch.get_city_data(city, use_cache_fallback=False)

    out_path = config.SAMPLE_DATA_PATH
    with open(out_path, "w", encoding="utf-8") as f:
        json.dump(bundle, f, indent=2)

    print(f"Saved {out_path}")
    print(f"  history_records : {len(bundle.get('history_records', []))}")
    print(f"  forecast_records: {len(bundle.get('forecast_records', []))}")
    print(f"  combined_records: {len(bundle.get('combined_records', []))}")
    print(f"  source_status   : {bundle.get('source_status')}")
    if bundle.get("stale_banner"):
        print(f"  banner          : {bundle['stale_banner']}")


if __name__ == "__main__":
    main()
