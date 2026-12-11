"""Daily pipeline: bronze ingest -> dbt seed/run/test -> batch forecast."""

import shlex
from datetime import datetime

from common_callbacks import DBT, DBT_FLAGS, DEFAULT_ARGS, ML_PY, PROJECT

from airflow import DAG
from airflow.operators.bash import BashOperator

project = shlex.quote(PROJECT)
ml_python = shlex.quote(ML_PY)
dbt = shlex.quote(DBT)

with DAG(
    dag_id="groundedquery_pipeline",
    description="Bronze ingest -> silver/gold transformations -> tests -> forecasts",
    start_date=datetime(2026, 1, 1),
    schedule="0 6 * * *",
    catchup=False,
    default_args=DEFAULT_ARGS,
    tags=["groundedquery", "data-engineering"],
) as dag:
    ingest = BashOperator(
        task_id="ingest_bronze",
        bash_command=(
            f"cd {project} && "
            'if [ "${INGEST_MODE:-api}" = "skip" ]; then '
            'echo "INGEST_MODE=skip -> not calling the API"; '
            f"else {ml_python} -m ingestion.fetch_agmarknet; fi"
        ),
    )
    dbt_seed = BashOperator(
        task_id="dbt_seed",
        bash_command=f"{dbt} seed {DBT_FLAGS}",
    )
    dbt_run = BashOperator(
        task_id="dbt_run_silver_gold",
        bash_command=f"{dbt} run {DBT_FLAGS}",
    )
    dbt_test = BashOperator(
        task_id="dbt_test",
        bash_command=f"{dbt} test {DBT_FLAGS}",
    )
    forecast = BashOperator(
        task_id="batch_forecast",
        bash_command=f"cd {project} && {ml_python} -m ml.predict_batch --skip-if-no-champion",
    )

    ingest >> dbt_seed >> dbt_run >> dbt_test >> forecast
