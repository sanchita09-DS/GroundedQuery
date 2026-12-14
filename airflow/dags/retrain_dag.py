"""Weekly monitoring/retraining DAG.

Drift check -> branch -> (train -> quality gate/promote -> forecast -> reload)
                         or skip -> completion.
"""

import json
import os
import shlex
from datetime import datetime

from common_callbacks import DEFAULT_ARGS, ML_PY, PROJECT

from airflow import DAG
from airflow.operators.bash import BashOperator
from airflow.operators.empty import EmptyOperator
from airflow.operators.python import BranchPythonOperator
from airflow.utils.trigger_rule import TriggerRule

project = shlex.quote(PROJECT)
ml_python = shlex.quote(ML_PY)


def decide(ti):
    """Route to retraining iff ml.drift's final stdout line recommends it."""
    output = ti.xcom_pull(task_ids="drift_check") or ""
    lines = [line.strip() for line in output.splitlines() if line.strip()]
    if not lines:
        raise ValueError("drift_check produced no JSON summary")
    try:
        summary = json.loads(lines[-1])
    except json.JSONDecodeError as exc:
        raise ValueError(f"drift_check final line is not valid JSON: {lines[-1]!r}") from exc
    if not isinstance(summary, dict) or "retrain" not in summary:
        raise ValueError("drift_check JSON summary must be an object containing 'retrain'")
    print("drift summary:", summary)
    return "train_model" if bool(summary["retrain"]) else "skip_retrain"


with DAG(
    dag_id="model_retraining",
    description="Input/performance drift monitoring and quality-gated automated retraining",
    start_date=datetime(2026, 1, 1),
    schedule="0 7 * * 1",
    catchup=False,
    default_args=DEFAULT_ARGS,
    tags=["groundedquery", "mlops"],
) as dag:
    drift_check = BashOperator(
        task_id="drift_check",
        bash_command=f"cd {project} && {ml_python} -m ml.drift",
    )
    branch = BranchPythonOperator(
        task_id="decide_retrain",
        python_callable=decide,
    )
    train = BashOperator(
        task_id="train_model",
        bash_command=f"cd {project} && {ml_python} -m ml.train",
    )
    promote = BashOperator(
        task_id="quality_gate_and_promote",
        bash_command=f"cd {project} && {ml_python} -m ml.promote",
    )
    forecast = BashOperator(
        task_id="batch_forecast",
        bash_command=f"cd {project} && {ml_python} -m ml.predict_batch",
    )
    reload_url = shlex.quote(
        f"{os.getenv('MODEL_API_URL', 'http://model_api:8001').rstrip('/')}/reload"
    )
    reload_api = BashOperator(
        task_id="reload_serving_api",
        bash_command=(
            f"if curl --fail --silent --show-error -X POST {reload_url}; then "
            "echo 'serving API reloaded'; "
            "else echo 'model_api unavailable; reload deferred'; fi"
        ),
    )
    skip = EmptyOperator(task_id="skip_retrain")
    done = EmptyOperator(
        task_id="done",
        trigger_rule=TriggerRule.NONE_FAILED_MIN_ONE_SUCCESS,
    )

    drift_check >> branch >> [train, skip]
    train >> promote >> forecast >> reload_api >> done
    skip >> done
