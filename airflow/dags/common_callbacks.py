"""Shared Airflow helpers: failure alerts and ops.pipeline_run_log writes."""

import os
import subprocess
from datetime import timedelta

PROJECT = os.getenv("PROJECT_ROOT", "/opt/project")
ML_PY = os.getenv("ML_PY", "python")
DBT = os.getenv("DBT_BIN", "dbt")
DBT_FLAGS = f"--project-dir {PROJECT}/dbt_project --profiles-dir {PROJECT}/dbt_project"


def _log(status: str):
    def callback(context):
        ti = context.get("task_instance")
        if ti is None:
            print(f"!!! ALERT: Airflow {status} callback called without task_instance")
            return
        exception = context.get("exception")
        detail = str(exception) if status == "failed" and exception else ""
        if status == "failed":
            print(f"!!! ALERT: task {ti.dag_id}.{ti.task_id} FAILED: {detail[:300]}")
        duration = getattr(ti, "duration", None)
        try:
            result = subprocess.run(
                [
                    ML_PY,
                    "-m",
                    "common.oplog",
                    str(ti.dag_id),
                    str(ti.task_id),
                    str(context.get("run_id", "")),
                    status,
                    "" if duration is None else str(duration),
                    detail[:500],
                ],
                cwd=PROJECT,
                env={**os.environ, "PYTHONPATH": PROJECT},
                check=False,
                timeout=30,
                capture_output=True,
                text=True,
            )
            if result.returncode:
                print(
                    f"Could not persist Airflow task log (exit {result.returncode}): {result.stderr[-500:]}"
                )
        except (OSError, subprocess.TimeoutExpired) as exc:
            # The notification hook itself must not mask the original DAG result.
            print(f"Could not invoke ops logging helper: {exc}")

    return callback


DEFAULT_ARGS = {
    "owner": "groundedquery",
    "retries": 2,
    "retry_delay": timedelta(minutes=2),
    "on_failure_callback": _log("failed"),
    "on_success_callback": _log("success"),
}
