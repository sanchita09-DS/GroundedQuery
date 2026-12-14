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

Write-Host "`n== Start PostgreSQL and MLflow"
docker compose up -d --build postgres mlflow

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

Write-Host "`n== Build/start application services"
docker compose up -d --build

Write-Host "`n== Download configured local Ollama model"
$model = ($envLines | Where-Object { $_ -match '^OLLAMA_MODEL=' } | Select-Object -Last 1) -replace '^OLLAMA_MODEL=', ''
if (-not $model) { $model = 'llama3.2:3b' }
docker compose exec -T ollama ollama pull $model

Write-Host "`nBootstrap complete"
Write-Host 'UI        http://localhost:8501'
Write-Host 'Airflow   http://localhost:8085 (local demo login admin/admin)'
Write-Host 'MLflow    http://localhost:5000'
Write-Host 'Model API http://localhost:8001/docs'
Write-Host 'Agent API http://localhost:8002/docs'
