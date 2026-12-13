# First-time setup for Windows PowerShell. Run from the repository root.
$ErrorActionPreference = 'Stop'
Set-Location (Split-Path -Parent $PSScriptRoot)

if (-not (Get-Command docker -ErrorAction SilentlyContinue)) {
    throw 'Docker is required. Install Docker Desktop with WSL 2 and enable Compose v2.'
}
docker compose version | Out-Null
if (-not (Test-Path .env)) {
    Copy-Item .env.example .env
    Write-Host 'Created .env from .env.example; optionally set DATA_GOV_API_KEY.'
}

Write-Host "`n== Validate Docker Compose configuration"
docker compose config | Out-Null
if ($LASTEXITCODE -ne 0) { throw 'docker compose config failed; review .env and docker-compose.yml.' }

Write-Host "`n== Start PostgreSQL and MLflow"
docker compose up -d --build postgres mlflow
docker compose exec -T postgres bash -c 'for attempt in $(seq 1 60); do pg_isready -U "$POSTGRES_USER" -d "$POSTGRES_DB" && exit 0; sleep 2; done; echo "PostgreSQL did not become ready" >&2; exit 1'
if ($LASTEXITCODE -ne 0) { throw 'PostgreSQL did not become ready in time.' }
docker compose exec -T postgres bash /docker-entrypoint-initdb.d/01_init.sh
if ($LASTEXITCODE -ne 0) { throw 'Could not apply the agent_ro database initialization.' }
docker compose exec -T postgres bash /docker-entrypoint-initdb.d/02_ops_reader.sh
if ($LASTEXITCODE -ne 0) { throw 'Could not apply the ops_ro database initialization.' }

Write-Host "`n== Load synthetic mandi history"
docker compose --profile tools run --rm tools python -m ingestion.synthetic_backfill --days 730
$envLines = Get-Content .env
$keyLine = $envLines | Where-Object { $_ -match '^DATA_GOV_API_KEY=' } | Select-Object -Last 1
if ($keyLine -match '^DATA_GOV_API_KEY=(PASTE_YOUR_KEY_HERE)?$') {
    Write-Host 'No data.gov.in API key configured; skipping live API ingestion.'
} else {
    Write-Host 'Trying a small live Agmarknet sample...'
    docker compose --profile tools run --rm tools python -m ingestion.fetch_agmarknet --max 500
    if ($LASTEXITCODE -ne 0) { Write-Warning 'Live API call failed; continuing with synthetic data.' }
}

Write-Host "`n== Build silver/gold and run dbt tests"
docker compose --profile tools run --rm dbt seed
docker compose --profile tools run --rm dbt run
docker compose --profile tools run --rm dbt test

Write-Host "`n== Train, quality-gate, and create batch forecasts"
docker compose --profile tools run --rm tools python -m ml.train
docker compose --profile tools run --rm tools python -m ml.promote
docker compose --profile tools run --rm tools python -m ml.predict_batch

Write-Host "`n== Build/start UI and API services (Airflow remains stopped)"
docker compose up -d --build model_api agent_api ui
if ($LASTEXITCODE -ne 0) { throw 'Failed to start the UI/API services.' }

Write-Host "`n== Run UI, agent/ops-role, and forecast smoke checks"
docker compose --profile tools run --rm -e UI_URL=http://ui:8501 -e AGENT_API_URL=http://agent_api:8002 -e MODEL_API_URL=http://model_api:8001 tools python scripts/smoke_check.py
if ($LASTEXITCODE -ne 0) {
    docker compose logs --tail=80 ui agent_api model_api
    throw 'Local smoke checks failed; inspect the service logs above.'
}

Write-Host "`nBootstrap complete"
Write-Host 'UI        http://localhost:8501'
Write-Host 'Airflow   http://localhost:8085 (local demo login admin/admin; not started)'
Write-Host 'MLflow    http://localhost:5000'
Write-Host 'Model API http://localhost:8001/docs'
Write-Host 'Agent API http://localhost:8002/docs'
Write-Host 'Start Airflow only when needed: docker compose up -d airflow'
Write-Host 'Optional LLM: stop Airflow, then run: docker compose exec ollama ollama pull llama3.2:1b'
