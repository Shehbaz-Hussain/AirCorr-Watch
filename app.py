
"""AirCorr Watch — Streamlit dashboard.

The risk engine makes maintenance-screening decisions.
Gemini only summarizes the supplied analysis.
"""

from __future__ import annotations

import os
import html
import re

from datetime import date, timedelta
from typing import Any

import pandas as pd
import plotly.express as px
import streamlit as st

import asset_store
import briefing
import config
import data_fetch
import risk_engine


# ---------------------------------------------------------
# Page configuration and styling
# ---------------------------------------------------------

st.set_page_config(
    page_title="AirCorr Watch",
    page_icon="🏭",
    layout="wide",
    initial_sidebar_state="expanded",
)

st.markdown(
    """
    <style>
    .block-container {
        padding-top: 1.5rem;
        padding-bottom: 2rem;
    }

    .main-title {
        font-size: 2.2rem;
        font-weight: 750;
    }

    .subtitle {
        color: #8b949e;
        font-size: 1rem;
    }

    .section-title {
        font-size: 1.25rem;
        font-weight: 650;
    }

        .urdu-content {
        direction: rtl;
        text-align: right;
        unicode-bidi: isolate;

        font-family: "Noto Naskh Arabic",
                     "Noto Nastaliq Urdu",
                     "Segoe UI", sans-serif;

        font-size: 20px;
        font-weight: 600;
        line-height: 2.0;

        color: #1F2937 !important;
        background-color: #F8FAFC;

        padding: 16px;
        border: 1px solid #CBD5E1;
        border-radius: 10px;

        overflow-wrap: anywhere;
        white-space: pre-wrap;
    }

    .urdu-content bdi {
        direction: ltr;
        unicode-bidi: isolate;
        display: inline;
        color: #111827;
    }
    </style>
    """,
    unsafe_allow_html=True,
)

# Use one database for weather snapshots, assets, and briefings.
DB_PATH = config.DB_PATH


# ---------------------------------------------------------
# Initialization
# ---------------------------------------------------------

@st.cache_resource
def initialize_database() -> str:
    """Initialize all application tables in the same SQLite database."""
    path = data_fetch.init_db(DB_PATH)
    asset_store.init_asset_store(path)
    briefing.init_briefing_store(path)
    return path


initialize_database()


# ---------------------------------------------------------
# Helper functions
# ---------------------------------------------------------

def get_secret(name: str, default: str = "") -> str:
    """Read a Streamlit secret first, then an environment variable."""
    try:
        value = st.secrets.get(name, default)
    except Exception:
        value = default

    return str(value or os.getenv(name, default))


def format_timestamp(value: Any) -> str:
    if not value:
        return "Not available"
    return str(value).replace("T", " ")

# ---------------------------------------------------------
# Urdu text formatting and mixed-direction text handling
# ---------------------------------------------------------

_LTR_PATTERN = re.compile(
    r"(?<![A-Za-z0-9])(?:"
    r"\d{4}-\d{2}-\d{2}(?:T\d{2}:\d{2}(?::\d{2})?)?"
    r"|µg/m³|km/h|°C|mm|%"
    r"|[A-Za-z][A-Za-z0-9]*(?:[._/-][A-Za-z0-9]+|_[A-Za-z0-9]+)*"
    r"|[+-]?\d+(?:\.\d+)?"
    r")(?![A-Za-z0-9])"
)




def format_urdu_html(value: Any) -> str:
    """
    Safely format Urdu RTL text while preserving English LTR terms,
    numbers, identifiers, comparison operators, and measurement units.
    """

    raw_text = str(value or "")
    formatted_parts = []
    last_position = 0

    # Find LTR terms in the original text BEFORE HTML escaping.
    for match in _LTR_PATTERN.finditer(raw_text):
        # Escape ordinary Urdu text before the match.
        formatted_parts.append(
            html.escape(raw_text[last_position:match.start()])
        )

        # Escape the matched LTR text inside its directional container.
        formatted_parts.append(
            f'<bdi dir="ltr">{html.escape(match.group(0))}</bdi>'
        )

        last_position = match.end()

    # Escape and append the remaining text.
    formatted_parts.append(html.escape(raw_text[last_position:]))

    return "".join(formatted_parts)




def display_windows(windows: list[dict[str, Any]], title: str) -> None:
    st.markdown(f"**{title}**")

    if not windows:
        st.warning("No suitable window identified by the screening engine.")
        return

    rows = []
    for window in windows:
        rows.append(
            {
                "Start": format_timestamp(window.get("start")),
                "End": format_timestamp(window.get("end")),
                "Duration (hours)": window.get("hours", "N/A"),
            }
        )

    st.dataframe(
        pd.DataFrame(rows),
        width="stretch",
        hide_index=True,
    )


def display_reasons(reasons: Any, title: str) -> None:
    with st.expander(title, expanded=True):
        if not reasons:
            st.write("No failure reasons recorded.")
            return

        if isinstance(reasons, list):
            for item in reasons:
                if isinstance(item, dict):
                    reason = item.get("reason", "Unknown reason")
                    hours = item.get("hours", "N/A")
                    st.write(f"- **{reason}**: {hours} hours")
                else:
                    st.write(f"- {item}")

        elif isinstance(reasons, dict):
            for key, value in reasons.items():
                st.write(f"**{key.replace('_', ' ').title()}:**")

                if isinstance(value, list):
                    for item in value:
                        st.write(f"- {item}")
                else:
                    st.write(value)

        else:
            st.write(reasons)


def safe_dataframe(records: Any) -> pd.DataFrame:
    if not isinstance(records, list) or not records:
        return pd.DataFrame()
    return pd.DataFrame(records)


# ---------------------------------------------------------
# Sidebar — city and refresh
# ---------------------------------------------------------

st.sidebar.title("🏭 AirCorr Watch")
st.sidebar.caption("AI Maintenance Window Planner")

cities = list(config.CITIES.keys())

selected_city = st.sidebar.selectbox(
    "Select industrial city",
    cities,
    index=cities.index(config.DEFAULT_CITY)
    if config.DEFAULT_CITY in cities
    else 0,
)

if st.sidebar.button("Refresh live data", width="stretch"):
    st.cache_data.clear()
    st.rerun()

st.sidebar.divider()
st.sidebar.caption("Pak Angels Cohort 12 Hackathon")


# ---------------------------------------------------------
# Header
# ---------------------------------------------------------

st.markdown(
    '<div class="main-title">AirCorr Watch</div>',
    unsafe_allow_html=True,
)
st.markdown(
    '<div class="subtitle">AI Maintenance Window Planner for Punjab Industry</div>',
    unsafe_allow_html=True,
)

st.write(
    "Screen city-level environmental conditions, identify potential "
    "maintenance windows, and prioritize outdoor steel assets for inspection."
)


# ---------------------------------------------------------
# Fetch data and run deterministic risk engine
# ---------------------------------------------------------

@st.cache_data(ttl=900, show_spinner=False)
def fetch_city_data(city: str) -> dict[str, Any]:
    return data_fetch.get_city_data(
        city,
        use_cache_fallback=True,
        db_path=DB_PATH,
    )


try:
    with st.spinner(f"Fetching environmental data for {selected_city}..."):
        data_bundle = fetch_city_data(selected_city)

    assets = asset_store.get_assets(
        city=selected_city,
        db_path=DB_PATH,
    )

    analysis = risk_engine.analyze_city(
        selected_city,
        data_bundle,
        assets,
        cfg=config,
    )

except Exception as exc:
    st.error("The dashboard could not complete the analysis.")
    st.exception(exc)
    st.stop()


# ---------------------------------------------------------
# Data freshness and source status
# ---------------------------------------------------------

if analysis.get("is_stale"):
    st.warning(
        analysis.get("stale_banner")
        or "Warning: cached, sample, or incomplete data is being used. "
        "Do not interpret this as fully current live data."
    )
else:
    st.success("Environmental data retrieval completed without a stale-data flag.")

source_status = analysis.get("source_status") or {}

with st.expander("Environmental data source status"):
    st.write(f"**Overall status:** {analysis.get('status', 'Unknown')}")
    for source, status in source_status.items():
        st.write(f"- **{source.replace('_', ' ').title()}:** {status}")

    errors = analysis.get("fetch_errors") or []
    if errors:
        st.write("**Retrieval warnings:**")
        for error in errors:
            st.write(f"- {error}")


# ---------------------------------------------------------
# Current environmental conditions
# ---------------------------------------------------------

st.divider()
st.markdown("### Current environmental conditions")

current = analysis.get("current_conditions") or {}
record = current.get("record") or {}

if record:
    col1, col2, col3, col4, col5 = st.columns(5)

    col1.metric("Temperature", f"{record.get('T', 'N/A')} °C")
    col2.metric("Relative humidity", f"{record.get('RH', 'N/A')} %")
    col3.metric("Dew point", f"{record.get('dew', 'N/A')} °C")
    col4.metric("PM2.5", f"{record.get('pm25', 'N/A')} µg/m³")
    col5.metric("Wind speed", f"{record.get('wind', 'N/A')} km/h")

    st.caption(
        f"Environmental observation timestamp: "
        f"{format_timestamp(record.get('ts'))}"
    )
else:
    st.warning("Current environmental conditions are unavailable.")

condition_col1, condition_col2 = st.columns(2)

with condition_col1:
    if current.get("coating_ok"):
        st.success("Coating screening: conditions pass the configured checks.")
    else:
        st.warning("Coating screening: one or more configured checks failed.")

    for reason in current.get("coating_fail_reasons") or []:
        st.write(f"- {reason}")

with condition_col2:
    if current.get("welding_ok"):
        st.success("Welding screening: conditions pass the configured checks.")
    else:
        st.warning("Welding screening: one or more configured checks failed.")

    for reason in current.get("welding_fail_reasons") or []:
        st.write(f"- {reason}")

if current.get("validation_flags"):
    st.info(
        "Data validation flags: "
        + ", ".join(map(str, current["validation_flags"]))
    )


# ---------------------------------------------------------
# Maintenance windows
# ---------------------------------------------------------

st.divider()
st.markdown("### Maintenance window planner")

window_col1, window_col2 = st.columns(2)

with window_col1:
    display_windows(
        analysis.get("coating_windows") or [],
        "Potential coating windows",
    )
    display_reasons(
        analysis.get("coating_failure_reasons"),
        "Why coating windows may fail",
    )

with window_col2:
    display_windows(
        analysis.get("welding_windows") or [],
        "Potential welding windows",
    )
    display_reasons(
        analysis.get("welding_failure_reasons"),
        "Why welding windows may fail",
    )



# ---------------------------------------------------------
# Corrosivity screening
# ---------------------------------------------------------

st.divider()
st.markdown("### Corrosivity screening estimates")

history = analysis.get("corrosivity_history") or {}
forecast = analysis.get("corrosivity_forecast") or {}

screen_col1, screen_col2 = st.columns(2)

with screen_col1:
    st.markdown("**Historical screening — 30 days**")
    st.metric(
        "Screening category",
        history.get("screening_class", "Unavailable"),
    )
    st.metric(
        "Screening score",
        history.get("screening_score", "N/A"),
    )

    st.caption(
        history.get(
            "classification_note",
            "Screening estimate only.",
        )
    )
    st.caption(history.get("chloride_note", ""))
    st.caption(history.get("air_quality_note", ""))

with screen_col2:
    st.markdown("**Forecast screening — 7 days**")
    st.metric(
        "Screening category",
        forecast.get("screening_class", "Unavailable"),
    )
    st.metric(
        "Screening score",
        forecast.get("screening_score", "N/A"),
    )

    st.caption(
        forecast.get(
            "classification_note",
            "Screening estimate only.",
        )
    )
    st.caption(forecast.get("chloride_note", ""))
    st.caption(forecast.get("air_quality_note", ""))

# Forecast data-quality reporting
st.markdown("#### Forecast data quality")

bad_data_hours = forecast.get("bad_data_hours", 0)
missing_aq_hours = forecast.get("wet_hours_missing_aq", 0)
missing_pollutant_hours = forecast.get(
    "missing_pollutant_hours",
    0,
)

quality_col1, quality_col2, quality_col3 = st.columns(3)

quality_col1.metric(
    "Invalid weather records",
    bad_data_hours,
)

quality_col2.metric(
    "Wet hours without AQ data",
    missing_aq_hours,
)

quality_col3.metric(
    "Hours with missing pollutants",
    missing_pollutant_hours,
)

if bad_data_hours or missing_aq_hours or missing_pollutant_hours:
    st.warning(
        "The forecast contains incomplete or invalid observations. "
        "Screening results may be affected by data-quality limitations."
    )
else:
    st.success("No forecast data-quality gaps were reported.")

st.caption(
    "These are preliminary screening estimates, not ISO 9223 "
    "classifications or certified corrosion measurements."
)


# ---------------------------------------------------------
# Forecast environmental chart
# ---------------------------------------------------------

st.divider()
st.markdown("### Environmental forecast")

forecast_records = (
    data_bundle.get("forecast_records")
    or []
)

# Explicitly identify forecasts recovered from older SQLite snapshots.
if data_bundle.get("forecast_is_stale"):
    forecast_timestamp = data_bundle.get(
        "forecast_snapshot_timestamp"
    )

    st.warning(
        "STALE FORECAST — The live forecast feed failed. "
        "The chart and forecast screening use previously "
        "retrieved forecast data, not current live data."
    )

    if forecast_timestamp:
        st.caption(
            f"Original forecast retrieval timestamp: "
            f"{forecast_timestamp}"
        )
forecast_df = safe_dataframe(forecast_records)

if not forecast_df.empty and "ts" in forecast_df.columns:
    forecast_df["ts"] = pd.to_datetime(
        forecast_df["ts"],
        errors="coerce",
    )

    available_columns = [
        column
        for column in ["RH", "T", "pm25", "wind"]
        if column in forecast_df.columns
    ]

    if available_columns:
        selected_metric = st.selectbox(
            "Select forecast metric",
            available_columns,
            format_func=lambda value: {
                "RH": "Relative humidity (%)",
                "T": "Temperature (°C)",
                "pm25": "PM2.5 (µg/m³)",
                "wind": "Wind speed (km/h)",
            }.get(value, value),
        )

        chart_df = forecast_df.dropna(
            subset=["ts", selected_metric]
        )

        if not chart_df.empty:
            fig = px.line(
                chart_df,
                x="ts",
                y=selected_metric,
                markers=True,
                title=f"{selected_metric} forecast",
            )
            fig.update_layout(
                xaxis_title="Date and time",
                yaxis_title=selected_metric,
                hovermode="x unified",
            )
            st.plotly_chart(fig, width="stretch")
        else:
            st.info("No valid observations available for this chart.")
else:
    st.info("Forecast records are unavailable.")


# ---------------------------------------------------------
# Asset inspection priority ledger
# ---------------------------------------------------------

st.divider()
st.markdown("### Asset inspection priority")

ledger = analysis.get("ledger") or {}
ledger_items = ledger.get("items") or []

if ledger.get("empty_ledger"):
    st.info("No assets are registered for this city.")
else:
    st.write(
        f"Assets requiring immediate inspection: "
        f"**{ledger.get('inspect_now_count', 0)}**"
    )

    st.caption(
        ledger.get("output_note")
        or "Priority values are screening estimates."
    )

    ledger_df = safe_dataframe(ledger_items)

    if not ledger_df.empty:
        preferred_columns = [
            "rank",
            "asset_id",
            "name",
            "type",
            "coating_state",
            "last_service_date",
            "priority_score",
            "inspect_now",
            "status",
            "warning",
        ]

        visible_columns = [
            column
            for column in preferred_columns
            if column in ledger_df.columns
        ]

        st.dataframe(
            ledger_df[visible_columns],
            width="stretch",
            hide_index=True,
        )

    if ledger.get("sensitivity_note"):
        st.caption(ledger["sensitivity_note"])

if ledger.get("contains_example_assets"):
    st.warning(
        "Starter demonstration assets are included. These are sample "
        "records, not verified factory assets. Replace them with actual "
        "plant asset records before operational use."
    )


# ---------------------------------------------------------
# Asset management — create, update, delete
# ---------------------------------------------------------

st.divider()
st.markdown("### Asset management")

with st.expander("Register a new asset"):
    with st.form("add_asset_form"):
        new_name = st.text_input("Asset name")
        new_type = st.selectbox(
            "Asset type",
            config.VALID_ASSET_TYPES,
        )
        new_state = st.selectbox(
            "Coating state",
            config.VALID_COATING_STATES,
        )
        new_service_date = st.date_input(
            "Last service date",
            value=date.today(),
            max_value=date.today(),
        )
        new_notes = st.text_area("Notes (optional)")

        add_submitted = st.form_submit_button("Add asset")

        if add_submitted:
            if not new_name.strip():
                st.error("Asset name is required.")
            else:
                try:
                    result = asset_store.add_asset(
                        name=new_name.strip(),
                        city=selected_city,
                        asset_type=new_type,
                        coating_state=new_state,
                        last_service_date=new_service_date.isoformat(),
                        notes=new_notes.strip(),
                        db_path=DB_PATH,
                    )
                    st.success(
                        f"Asset registered: "
                        f"{result.get('name', new_name)}"
                    )
                    st.rerun()
                except Exception as exc:
                    st.error(f"Could not add asset: {exc}")


city_assets = asset_store.get_assets(
    city=selected_city,
    db_path=DB_PATH,
)

if city_assets:
    asset_lookup = {
        str(asset.get("asset_id")): asset
        for asset in city_assets
    }

    with st.expander("Edit or delete an asset"):
        selected_asset_id = st.selectbox(
            "Select asset",
            list(asset_lookup.keys()),
            format_func=lambda asset_id: (
                f"{asset_lookup[asset_id].get('name')} "
                f"({asset_id})"
            ),
        )

        selected_asset = asset_lookup[selected_asset_id]

        with st.form("edit_asset_form"):
            edit_name = st.text_input(
                "Asset name",
                value=selected_asset.get("name", ""),
            )

            edit_type = st.selectbox(
                "Asset type",
                config.VALID_ASSET_TYPES,
                index=config.VALID_ASSET_TYPES.index(
                    selected_asset.get("type")
                )
                if selected_asset.get("type") in config.VALID_ASSET_TYPES
                else 0,
            )

            edit_state = st.selectbox(
                "Coating state",
                config.VALID_COATING_STATES,
                index=config.VALID_COATING_STATES.index(
                    selected_asset.get("coating_state")
                )
                if selected_asset.get("coating_state")
                in config.VALID_COATING_STATES
                else 0,
            )

            try:
                existing_date = date.fromisoformat(
                    selected_asset.get("last_service_date", "")
                )
            except (ValueError, TypeError):
                existing_date = date.today()

            edit_service_date = st.date_input(
                "Last service date",
                value=existing_date,
                max_value=date.today(),
                key="edit_service_date",
            )

            edit_notes = st.text_area(
                "Notes",
                value=selected_asset.get("notes", ""),
            )

            edit_submitted = st.form_submit_button("Save changes")

            if edit_submitted:
                if not edit_name.strip():
                    st.error("Asset name is required.")
                else:
                    try:
                        success = asset_store.update_asset(
                            asset_id=selected_asset_id,
                            name=edit_name.strip(),
                            city=selected_city,
                            asset_type=edit_type,
                            coating_state=edit_state,
                            last_service_date=edit_service_date.isoformat(),
                            notes=edit_notes.strip(),
                            db_path=DB_PATH,
                        )

                        if success:
                            st.success("Asset updated.")
                            st.rerun()
                        else:
                            st.error("Asset update was not applied.")
                    except Exception as exc:
                        st.error(f"Could not update asset: {exc}")

        confirm_delete = st.checkbox(
            "I understand that deleting this asset is permanent.",
            key="confirm_asset_delete",
        )

        if st.button(
            "Delete selected asset",
            disabled=not confirm_delete,
            type="secondary",
        ):
            try:
                success = asset_store.delete_asset(
                    selected_asset_id,
                    db_path=DB_PATH,
                )

                if success:
                    st.success("Asset deleted.")
                    st.rerun()
                else:
                    st.error("Asset could not be deleted.")
            except Exception as exc:
                st.error(f"Could not delete asset: {exc}")
else:
    st.info("No registered assets for this city yet.")


# ---------------------------------------------------------
# Gemini briefing generation
# ---------------------------------------------------------

st.divider()
st.markdown("### AI maintenance briefing")

st.write(
    "Generate a concise English and Urdu summary of the current "
    "rule-based analysis. The AI does not make maintenance decisions."
)

if st.button("Generate English and Urdu briefing", type="primary"):
    api_key = get_secret("GEMINI_API_KEY")
    model_name = get_secret(
        "GEMINI_MODEL",
        "gemini-3.8-flash",
    )

    with st.spinner("Generating maintenance briefing..."):
        try:
            generated = briefing.generate_briefing(
                analysis,
                api_key=api_key or None,
                model=model_name,
            )

            if generated.get("source") == "fallback":
                st.error(
                    "Gemini generation failed or its response failed validation."
                )
                st.write(
                    "Diagnostic:",
                    generated.get("error", "No error details returned."),
                )
            else:
                st.success(
                    "Gemini generated the briefing and it passed validation."
                )

            briefing_id = briefing.save_draft(
                analysis,
                generated,
                db_path=DB_PATH,
            )

            st.session_state["latest_briefing_id"] = briefing_id
            st.success(f"Briefing saved as draft (ID: {briefing_id}).")


        except Exception as exc:
            st.error(f"Briefing generation or saving failed: {exc}")


# ---------------------------------------------------------
# Latest briefing and manager approval
# ---------------------------------------------------------

latest_briefing = briefing.get_latest_briefing(
    city=selected_city,
    db_path=DB_PATH,
)

if latest_briefing:
    briefing_is_current = briefing.briefing_matches_analysis(
        latest_briefing,
        analysis,
    )

    st.markdown("#### Latest saved briefing")

    st.caption(
        f"Draft ID: {latest_briefing.get('id')} | "
        f"Status: {latest_briefing.get('status')} | "
        f"Source: {latest_briefing.get('source')}"
    )

    if not briefing_is_current:
        st.warning(
            "OUTDATED BRIEFING — This briefing was generated from a "
            "different analysis snapshot. It is shown for historical "
            "reference only. Generate a new briefing before approval "
            "or operational use."
        )
    else:
        st.success(
            "This briefing matches the current analysis snapshot."
        )

    english_col, urdu_col = st.columns(2)

    with english_col:
        st.markdown("**English**")
        st.write(latest_briefing.get("english", ""))

    with urdu_col:
        st.markdown("**اردو**")

        urdu_text = latest_briefing.get("urdu", "")

        st.markdown(
            f'<div class="urdu-content" dir="rtl">'
            f'{format_urdu_html(urdu_text)}'
            f'</div>',
            unsafe_allow_html=True,
        )

    if latest_briefing.get("status") == "draft":
        if briefing_is_current:
            st.warning(
                "This briefing is a draft. It has not been approved or issued."
            )

            approver = st.text_input(
                "Manager name / approver",
                key="briefing_approver",
            )

            approval_confirmed = st.checkbox(
                "I have reviewed this briefing and approve issuing it.",
                key="briefing_approval_confirmation",
            )

            if st.button(
                "Approve and issue briefing",
                disabled=not (approver.strip() and approval_confirmed),
            ):
                try:
                    approved = briefing.approve_briefing(
                        int(latest_briefing["id"]),
                        approved_by=approver.strip(),
                        db_path=DB_PATH,
                        analysis=analysis,
                    )

                    if approved:
                        st.success("Briefing approved and issued.")
                        st.rerun()
                    else:
                        st.error(
                            "Approval was not applied. The briefing may "
                            "already be issued or no longer match the current analysis."
                        )

                except Exception as exc:
                    st.error(f"Approval failed: {exc}")

        else:
            st.info(
                "Approval is disabled because this draft does not match "
                "the current analysis. Generate a new briefing."
            )

    elif latest_briefing.get("status") == "issued":
        st.success(
            f"Approved by: "
            f"{latest_briefing.get('approved_by') or 'Not recorded'}"
        )

        st.caption(
            f"Issued at: "
            f"{format_timestamp(latest_briefing.get('issued_at'))}"
        )


# ---------------------------------------------------------
# Limitations and disclaimers
# ---------------------------------------------------------

st.divider()
st.markdown("### Important limitations")

st.warning(
    "AirCorr Watch is a preliminary maintenance-planning aid. "
    "It is not a certified inspection system and does not establish "
    "ISO 9223 or ASTM compliance."
)

st.markdown(
    """
    - Environmental data represents city-level conditions, not the
      microclimate at an individual factory or asset.
    - Air-quality values are model-based and are not necessarily
      validated by local monitoring stations.
    - Steel surface temperature, moisture film, chloride deposition,
      rust grade, and coating thickness are not directly measured.
    - Screening estimates must not replace physical inspection,
      manufacturer requirements, or qualified engineering judgment.
    - A manager must review and approve the maintenance plan before
      operational action.
    """
)

urdu_limitations = (
    "ہوا کے معیار کا ڈیٹا کمپیوٹر ماڈل پر مبنی ہے، "
    "مقامی سینسر سے حاصل نہیں کیا گیا۔\n"
    "زنگ لگنے اور کوٹنگ کے اسکور صرف ابتدائی تخمینے ہیں۔"
)

st.markdown(
    f'<div class="urdu-content" dir="rtl">'
    f'{format_urdu_html(urdu_limitations)}'
    f'</div>',
    unsafe_allow_html=True,
)

st.caption(
    "AirCorr Watch | Pak Angels Cohort 12 Hackathon | "
    "Human review required"
)
