"""GroundedQuery dashboard: verified questions, model forecasts, and service health."""

from __future__ import annotations

import math
import os
from typing import Any

import altair as alt
import pandas as pd
import requests
import streamlit as st

from common.env import load_dotenv

load_dotenv()

AGENT_API = os.getenv("AGENT_API_URL", "http://127.0.0.1:8002").rstrip("/")
MODEL_API = os.getenv("MODEL_API_URL", "http://127.0.0.1:8001").rstrip("/")
AGENT_API_TOKEN = os.getenv("AGENT_API_TOKEN", "")

st.set_page_config(
    page_title="GroundedQuery", page_icon="G", layout="wide", initial_sidebar_state="expanded"
)
st.markdown(
    """
    <style>
      .block-container {padding-top: 1.7rem; padding-bottom: 2.5rem; max-width: 1440px;}
      .hero {padding: 1.35rem 1.6rem; border-radius: 16px; color: white;
             background: linear-gradient(120deg,#123c51 0%,#197c78 72%,#45a68b 100%); margin-bottom: 1.2rem;}
      .hero h1 {margin: 0; font-size: 2rem; color: white;}
      .hero p {margin: .35rem 0 0; opacity: .9;}
      [data-testid="stMetric"] {background: #f4f8f8; color: #123c51; padding: .85rem; border-radius: 12px; border: 1px solid #e4eeee;}
      [data-testid="stMetric"] label, [data-testid="stMetricValue"] {color: #123c51;}
      .trust-note {color: #536873; font-size: .92rem;}
    </style>
    """,
    unsafe_allow_html=True,
)
st.markdown(
    '<div class="hero"><h1>GroundedQuery</h1><p>Ask governed market data. Every answer is backed by a validated, read-only SQL query.</p></div>',
    unsafe_allow_html=True,
)


def _headers() -> dict[str, str]:
    return {"Authorization": f"Bearer {AGENT_API_TOKEN}"} if AGENT_API_TOKEN else {}


def _get_json(url: str, timeout: float = 8) -> tuple[dict[str, Any] | None, str | None]:
    try:
        response = requests.get(
            url, headers=_headers() if url.startswith(AGENT_API) else {}, timeout=timeout
        )
        response.raise_for_status()
        value = response.json()
        return (value if isinstance(value, dict) else {"data": value}), None
    except requests.RequestException as exc:
        code = getattr(getattr(exc, "response", None), "status_code", None)
        if code == 401:
            return (
                None,
                "Agent API requires a bearer token. Configure the same AGENT_API_TOKEN in the UI service.",
            )
        return None, f"Service did not respond ({type(exc).__name__})."
    except ValueError:
        return None, "Service returned invalid JSON."


def _post_json(
    url: str, payload: dict[str, Any], timeout: float = 90
) -> tuple[dict[str, Any] | None, str | None]:
    try:
        response = requests.post(
            url,
            json=payload,
            headers=_headers() if url.startswith(AGENT_API) else {},
            timeout=timeout,
        )
        response.raise_for_status()
        value = response.json()
        return (value if isinstance(value, dict) else {"data": value}), None
    except requests.RequestException as exc:
        code = getattr(getattr(exc, "response", None), "status_code", None)
        if code == 401:
            return (
                None,
                "Agent API requires a bearer token. Configure the same AGENT_API_TOKEN in the UI service.",
            )
        message = "The service request failed."
        if code:
            message += f" HTTP {code}."
        return None, message
    except ValueError:
        return None, "Service returned invalid JSON."


def _status_icon(status: str) -> str:
    return {"ok": "🟢", "degraded": "🟠", "unavailable": "🔴", "error": "🔴"}.get(
        status.lower(), "⚪"
    )


def _health_json(url: str, timeout: float = 8) -> tuple[dict[str, Any] | None, str | None]:
    """Fetch health data only after an explicit refresh, then reuse it across UI reruns."""
    cache = st.session_state.setdefault("_groundedquery_health_cache", {})
    if st.session_state.get("_groundedquery_refresh_health", False):
        cache[url] = _get_json(url, timeout=timeout)
    return cache.get(url, (None, None))


tab_ask, tab_forecast, tab_health = st.tabs(["Ask the data", "Price forecast", "System health"])

with tab_ask:
    st.subheader("Ask a question")
    examples = [
        "Which 3 state-commodity pairs rose the most in price last month?",
        "What was the average onion price in Karnataka in the latest complete month?",
        "What is the forecast price for tomato in Maharashtra next week?",
        "Compare rice prices in Karnataka and Tamil Nadu in the latest complete month.",
    ]
    selected = st.selectbox(
        "Start with an example", ["Choose an example…", *examples], label_visibility="collapsed"
    )
    with st.form("ask_form", clear_on_submit=False):
        question = st.text_area(
            "Your question",
            value="" if selected == "Choose an example…" else selected,
            placeholder="For example: What was the average onion price in Karnataka in the latest complete month?",
            max_chars=500,
            height=100,
        )
        submitted = st.form_submit_button(
            "Ask GroundedQuery", type="primary", use_container_width=True
        )

    if submitted:
        if not question.strip():
            st.warning("Enter a question before submitting.")
        else:
            with st.spinner("Grounding the schema, validating SQL, and querying read-only data…"):
                result, error = _post_json(
                    f"{AGENT_API}/ask", {"question": question.strip()}, timeout=240
                )
            if error:
                st.error(f"Agent API unavailable: {error}")
            elif result:
                status = str(result.get("status", "error"))
                st.markdown(f"### {_status_icon(status)} {status.replace('_', ' ').title()}")
                st.write(result.get("answer") or "No answer was returned.")
                metrics = st.columns(3)

                with metrics[0]:
                    st.markdown(
                        f"""
                        <div style="background-color:#262730; padding:18px;
                                    border-radius:10px; border:1px solid #444;">
                            <p style="color:#B0B0B0; margin:0;">SQL attempts</p>
                            <h2 style="color:#FFFFFF; margin:8px 0 0 0;">
                                {result.get("attempts", 0)}
                            </h2>
                        </div>
                        """,
                        unsafe_allow_html=True,
                    )

                with metrics[1]:
                    st.markdown(
                        f"""
                        <div style="background-color:#262730; padding:18px;
                                    border-radius:10px; border:1px solid #444;">
                            <p style="color:#B0B0B0; margin:0;">Rows returned</p>
                            <h2 style="color:#FFFFFF; margin:8px 0 0 0;">
                                {len(result.get("rows") or [])}
                            </h2>
                        </div>
                        """,
                        unsafe_allow_html=True,
                    )

                with metrics[2]:
                    st.markdown(
                        f"""
                        <div style="background-color:#262730; padding:18px;
                                    border-radius:10px; border:1px solid #444;">
                            <p style="color:#B0B0B0; margin:0;">Latency</p>
                            <h2 style="color:#FFFFFF; margin:8px 0 0 0;">
                                {result.get("latency_ms", 0)} ms
                            </h2>
                        </div>
                        """,
                        unsafe_allow_html=True,
                    )
                if result.get("grounded_check_passed") is False:
                    st.info(
                        "The model wording was not fully grounded, so the answer was rendered directly from returned rows."
                    )
                with st.expander("Show SQL and returned data", expanded=True):
                    if result.get("executed"):
                        st.caption("Validated SQL executed in a read-only transaction.")
                        sql_text = result.get("executed_sql") or result.get("sql")
                    else:
                        st.caption(
                            "No query was executed. The candidate below was blocked or could not be run."
                        )
                        sql_text = result.get("sql")
                    st.code(sql_text or "-- no SQL candidate", language="sql")
                    if (
                        result.get("executed")
                        and result.get("sql")
                        and result.get("sql") != sql_text
                    ):
                        st.caption(
                            "A later candidate was rejected. The SQL shown above is the query sent to the database."
                        )
                    rows, columns = result.get("rows") or [], result.get("columns") or []
                    if rows:
                        try:
                            st.dataframe(
                                pd.DataFrame(rows, columns=columns),
                                use_container_width=True,
                                hide_index=True,
                            )
                        except (ValueError, TypeError):
                            st.json({"columns": columns, "rows": rows})
                if result.get("detail"):
                    st.caption(f"Run detail: {result['detail']}")
                st.caption(
                    "A number check compares answer figures with the question and query results."
                )

with tab_forecast:
    st.subheader("Price forecast")
    st.markdown(
        '<p class="trust-note">Forecasts are model outputs, not observed prices or trading advice.</p>',
        unsafe_allow_html=True,
    )
    states = ["Karnataka", "Maharashtra", "Tamil Nadu", "Uttar Pradesh", "Gujarat", "West Bengal"]
    commodities = [
        "Onion",
        "Tomato",
        "Potato",
        "Wheat",
        "Rice",
        "Cabbage",
        "Brinjal",
        "Green Chilli",
    ]
    with st.form("forecast_form"):
        c1, c2 = st.columns(2)
        state = c1.selectbox("State", states)
        commodity = c2.selectbox("Commodity", commodities)
        forecast_submitted = st.form_submit_button(
            "Get next-week forecast", type="primary", use_container_width=True
        )
    if forecast_submitted:
        with st.spinner("Requesting the current champion model…"):
            forecast, error = _post_json(
                f"{MODEL_API}/predict", {"state": state, "commodity": commodity}, timeout=90
            )
        if error:
            st.error(f"Model service unavailable: {error}")
            st.caption(f"Configured model API: {MODEL_API}")
        elif forecast:
            predicted = forecast.get(
                "predicted_price_rs_per_quintal",
                forecast.get("predicted_price", forecast.get("prediction")),
            )
            if isinstance(predicted, dict):
                predicted = predicted.get("predicted_price", predicted.get("value"))
            if predicted is None:
                st.warning(
                    "The model service responded but did not include a predicted_price field."
                )
                st.json(forecast)
            else:
                predicted_val: float | None = None
                try:
                    candidate_val = float(predicted)
                    if math.isfinite(candidate_val):
                        predicted_val = candidate_val
                except (TypeError, ValueError):
                    predicted_val = None

                if predicted_val is None:
                    st.warning("The model service returned a non-numeric or non-finite prediction.")
                    st.json(forecast)
                else:
                    latest_price = forecast.get("latest_week_avg_price")
                    delta_text: str | None = None
                    try:
                        if latest_price is not None and math.isfinite(float(latest_price)):
                            diff = predicted_val - float(latest_price)
                            delta_text = f"{diff:+,.2f} vs latest week"
                    except (TypeError, ValueError):
                        delta_text = None
                    st.metric(
                        f"{commodity} forecast in {state}",
                        f"₹{predicted_val:,.2f} / quintal",
                        delta=delta_text,
                    )

                week = (
                    forecast.get("forecast_for_week_start")
                    or forecast.get("forecast_for_week")
                    or forecast.get("week_start")
                    or "Next forecast week"
                )
                features_week = forecast.get("features_week_start")
                model_version = (
                    forecast.get("model_version") or forecast.get("version") or "not reported"
                )
                alias = forecast.get("alias", "champion")
                meta_parts = []
                if features_week:
                    meta_parts.append(f"Latest complete week: **{features_week}**")
                meta_parts.extend(
                    [
                        f"Forecast week: **{week}**",
                        f"Model version: **{model_version}**",
                        f"Registry alias: **{alias}**",
                    ]
                )
                st.write(" · ".join(meta_parts))

                if predicted_val is not None:
                    history_items = forecast.get("history") or []
                    chart_rows: list[dict[str, Any]] = []
                    for item in history_items:
                        if not isinstance(item, dict):
                            continue
                        w = item.get("week_start")
                        p = item.get("price")
                        try:
                            p_val = float(p)
                        except (TypeError, ValueError):
                            continue
                        if w and math.isfinite(p_val):
                            chart_rows.append(
                                {
                                    "week_start": str(w),
                                    "price": p_val,
                                    "series": "Observed weekly avg",
                                }
                            )
                    if not chart_rows and features_week and forecast.get("latest_week_avg_price") is not None:
                        try:
                            lp = float(forecast["latest_week_avg_price"])
                            if math.isfinite(lp):
                                chart_rows.append(
                                    {
                                        "week_start": str(features_week),
                                        "price": lp,
                                        "series": "Observed weekly avg",
                                    }
                                )
                        except (TypeError, ValueError):
                            pass

                    if week and week != "Next forecast week":
                        forecast_point = {
                            "week_start": str(week),
                            "price": round(predicted_val, 2),
                            "series": "Next-week forecast",
                        }
                        if chart_rows:
                            last_obs = chart_rows[-1]
                            connector_df = pd.DataFrame(
                                [
                                    {"week_start": last_obs["week_start"], "price": last_obs["price"]},
                                    {"week_start": forecast_point["week_start"], "price": forecast_point["price"]},
                                ]
                            )
                            connector_df["week_dt"] = pd.to_datetime(connector_df["week_start"])
                        else:
                            connector_df = None
                        chart_rows.append(forecast_point)
                        chart_df = pd.DataFrame(chart_rows)
                        chart_df["week_dt"] = pd.to_datetime(chart_df["week_start"], errors="coerce")
                        chart_df = chart_df.dropna(subset=["week_dt"])
                        if not chart_df.empty:
                            obs_df = chart_df[chart_df["series"] == "Observed weekly avg"]
                            fc_df = chart_df[chart_df["series"] == "Next-week forecast"]
                            color_scale = alt.Scale(
                                domain=["Observed weekly avg", "Next-week forecast"],
                                range=["#197c78", "#d95f02"],
                            )
                            layers: list[alt.Chart] = []
                            if not obs_df.empty:
                                layers.append(
                                    alt.Chart(obs_df)
                                    .mark_line(strokeWidth=2.5)
                                    .encode(
                                        x=alt.X("week_dt:T", title="Week"),
                                        y=alt.Y("price:Q", title="Price (₹ / quintal)", scale=alt.Scale(zero=False)),
                                        color=alt.Color("series:N", scale=color_scale, legend=alt.Legend(title="Series")),
                                    )
                                )
                            if connector_df is not None and not connector_df.empty:
                                layers.append(
                                    alt.Chart(connector_df)
                                    .mark_line(strokeDash=[5, 4], strokeWidth=2, color="#d95f02")
                                    .encode(x="week_dt:T", y="price:Q")
                                )
                            points = (
                                alt.Chart(chart_df)
                                .mark_point(filled=True, size=75)
                                .encode(
                                    x=alt.X("week_dt:T", title="Week"),
                                    y=alt.Y("price:Q", title="Price (₹ / quintal)", scale=alt.Scale(zero=False)),
                                    color=alt.Color("series:N", scale=color_scale, legend=alt.Legend(title="Series")),
                                    tooltip=[
                                        alt.Tooltip("week_start:N", title="Week"),
                                        alt.Tooltip("price:Q", title="Price (₹/q)", format=",.2f"),
                                        alt.Tooltip("series:N", title="Series"),
                                    ],
                                )
                            )
                            layers.append(points)
                            if not fc_df.empty:
                                layers.append(
                                    alt.Chart(fc_df)
                                    .mark_point(filled=True, size=140, color="#d95f02")
                                    .encode(x="week_dt:T", y="price:Q")
                                )
                            chart = alt.layer(*layers).properties(height=340).interactive()
                            st.altair_chart(chart, use_container_width=True)
                        else:
                            st.info("No valid forecast dates were returned to render the chart.")
                    else:
                        st.info("No forecast week date was returned to render the chart.")
                st.caption(
                    "The forecast is advisory. Check the System health tab for service availability and audit records."
                )

with tab_health:
    st.subheader("System health")
    st.caption(
        "Refresh runs live service checks and reads recent operational records. Cached results remain visible across UI reruns."
    )
    st.session_state["_groundedquery_refresh_health"] = st.button(
        "Refresh health checks", key="refresh_health_checks"
    )
    if not st.session_state.get("_groundedquery_health_cache"):
        st.info(
            "Select Refresh health checks to query the agent, forecast, and optional operations services."
        )
    col_agent, col_model = st.columns(2)
    with col_agent:
        agent_health, agent_error = _health_json(f"{AGENT_API}/health", timeout=20)
        st.markdown("#### Agent API")
        if agent_error:
            st.error(agent_error)
        elif agent_health:
            st.write(
                f"{_status_icon(str(agent_health.get('status', 'unknown')))} **{agent_health.get('status', 'unknown')}**"
            )
            st.json(agent_health)
    with col_model:
        model_health, model_error = _health_json(f"{MODEL_API}/health", timeout=8)
        st.markdown("#### Forecast model service")
        if model_error:
            st.error(model_error)
        elif model_health:
            st.write(
                f"{_status_icon(str(model_health.get('status', 'unknown')))} **{model_health.get('status', 'unknown')}**"
            )
            st.json(model_health)
            model_info, model_info_error = _health_json(f"{MODEL_API}/model-info", timeout=8)
            if model_info:
                st.caption(
                    f"Loaded model version: {model_info.get('version', 'not reported')} · Registry champion: {model_info.get('registry_champion_version', 'not reported')}"
                )
            elif model_info_error:
                st.caption(f"Model registry detail unavailable: {model_info_error}")

    st.markdown("#### Pipeline, promotion, and drift records")
    operations, operations_error = _health_json(f"{AGENT_API}/operations", timeout=20)
    if operations_error:
        st.info(f"Operations records are unavailable: {operations_error}")
    elif operations:
        for key, label in [
            ("pipeline_runs", "Recent pipeline runs"),
            ("promotions", "Model promotions"),
            ("drift_checks", "Drift checks"),
        ]:
            section = operations.get(key, {})
            with st.expander(
                f"{label} · {section.get('status', 'unknown')}", expanded=key == "pipeline_runs"
            ):
                if section.get("rows"):
                    st.dataframe(
                        pd.DataFrame(section["rows"]), use_container_width=True, hide_index=True
                    )
                else:
                    st.info(
                        "No records are exposed. Configure a dedicated read-only operations connection if required."
                    )

    st.markdown("#### Recent agent audit events")
    audits, audit_error = _health_json(f"{AGENT_API}/audit?limit=20", timeout=8)
    if audit_error:
        st.info(f"Audit events are unavailable: {audit_error}")
    elif audits:
        events = audits.get("events", [])
        if events:
            st.dataframe(pd.DataFrame(events), use_container_width=True, hide_index=True)
            st.caption(
                "Audit events contain hashes and outcome metadata. They omit raw questions and result rows."
            )
        else:
            st.info("No agent requests have been logged yet.")
    st.markdown("#### Data and safety boundaries")
    st.write(
        "The agent only proposes SQL. A PostgreSQL AST validator, the curated gold-table allowlist, a read-only database transaction, a 10-second statement timeout, and the result-grounding check apply before an answer is shown."
    )
