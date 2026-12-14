<#
.SYNOPSIS
  Start GroundedQuery services locally in low-RAM mode (without Docker, Airflow, or Ollama).
#>
param(
    [switch]$SkipMlflow
)

$ErrorActionPreference = "Stop"
$RepoRoot = Split-Path -Parent $PSScriptRoot
Set-Location $RepoRoot

$VenvPython = Join-Path $RepoRoot ".venv\Scripts\python.exe"
if (-not (Test-Path $VenvPython)) {
    throw ".venv\Scripts\python.exe not found. Run .\scripts\setup_local.ps1 first."
}

if (Test-Path ".env") {
    foreach ($line in Get-Content ".env") {
        $trimmed = $line.Trim()
        if (-not $trimmed -or $trimmed.StartsWith("#")) { continue }
        if ($trimmed -match "^([A-Za-z_][A-Za-z0-9_]*)=(.*)$") {
            $k = $matches[1]
            $v = $matches[2].Trim()
            if ($v.Length -ge 2 -and (($v.StartsWith('"') -and $v.EndsWith('"')) -or ($v.StartsWith("'") -and $v.EndsWith("'")))) {
                $v = $v.Substring(1, $v.Length - 2)
            }
            if (-not [Environment]::GetEnvironmentVariable($k, "Process")) {
                [Environment]::SetEnvironmentVariable($k, $v, "Process")
            }
        }
    }
}

$env:LOW_MEMORY_MODE = "1"
$env:DB_POOL_SIZE = "2"
$env:DB_MAX_OVERFLOW = "2"
$env:ML_N_JOBS = "1"
$env:PYTHONPATH = $RepoRoot
$existingNoProxy = if ($env:NO_PROXY) { $env:NO_PROXY.Split(",") | ForEach-Object { $_.Trim() } | Where-Object { $_ } } else { @() }
$mergedNoProxy = @($existingNoProxy + @("127.0.0.1", "localhost") | Select-Object -Unique) -join ","
$env:NO_PROXY = $mergedNoProxy
$env:no_proxy = $mergedNoProxy
if (-not $env:POSTGRES_HOST -or $env:POSTGRES_HOST -eq "postgres") { $env:POSTGRES_HOST = "localhost" }
if (-not $env:MLFLOW_TRACKING_URI -or $env:MLFLOW_TRACKING_URI -eq "http://mlflow:5000") { $env:MLFLOW_TRACKING_URI = "http://127.0.0.1:5000" }
if (-not $env:AGENT_API_URL) { $env:AGENT_API_URL = "http://127.0.0.1:8002" }
if (-not $env:MODEL_API_URL) { $env:MODEL_API_URL = "http://127.0.0.1:8001" }

$pgUser = if ($env:POSTGRES_USER) { $env:POSTGRES_USER } else { "gq" }
$pgPass = if ($env:POSTGRES_PASSWORD) { $env:POSTGRES_PASSWORD } else { "gqpass" }
$pgHost = if ($env:POSTGRES_HOST) { $env:POSTGRES_HOST } else { "localhost" }
$pgPort = if ($env:POSTGRES_PORT) { $env:POSTGRES_PORT } else { "5432" }
$pgDb = if ($env:POSTGRES_DB) { $env:POSTGRES_DB } else { "grounded" }
$agentPass = if ($env:AGENT_RO_PASSWORD) { $env:AGENT_RO_PASSWORD } else { "agentro" }
$opsPass = if ($env:OPS_RO_PASSWORD) { $env:OPS_RO_PASSWORD } else { "opsro" }

if (-not $env:READONLY_DATABASE_URL) {
    $env:READONLY_DATABASE_URL = "postgresql+psycopg2://agent_ro:${agentPass}@${pgHost}:${pgPort}/${pgDb}"
}
if (-not $env:OPS_READONLY_DATABASE_URL) {
    $env:OPS_READONLY_DATABASE_URL = "postgresql+psycopg2://ops_ro:${opsPass}@${pgHost}:${pgPort}/${pgDb}"
}

$LogDir = Join-Path $RepoRoot "reports\local_logs"
New-Item -ItemType Directory -Force -Path $LogDir | Out-Null
$PidFile = Join-Path $LogDir "pids.json"
$pids = @{}

if (-not $SkipMlflow) {
    $mlflowExe = Join-Path $RepoRoot ".venv\Scripts\mlflow.exe"
    $backendUri = "postgresql+psycopg2://${pgUser}:${pgPass}@${pgHost}:${pgPort}/mlflow"
    $artifactRoot = Join-Path $RepoRoot "mlartifacts"
    New-Item -ItemType Directory -Force -Path $artifactRoot | Out-Null
    $artifactUri = ([System.Uri](Resolve-Path $artifactRoot).Path).AbsoluteUri
    $pMlflow = Start-Process -FilePath $mlflowExe -ArgumentList @(
        "server", "--backend-store-uri", $backendUri,
        "--serve-artifacts", "--artifacts-destination", $artifactUri,
        "--host", "127.0.0.1", "--port", "5000"
    ) -RedirectStandardOutput (Join-Path $LogDir "mlflow.out.log") -RedirectStandardError (Join-Path $LogDir "mlflow.err.log") -PassThru -WindowStyle Hidden
    $pids["mlflow"] = $pMlflow.Id
    for ($i = 0; $i -lt 25; $i++) {
        Start-Sleep -Seconds 1
        try { if ((Invoke-WebRequest -Uri "http://127.0.0.1:5000/health" -TimeoutSec 2 -UseBasicParsing).StatusCode -eq 200) { break } } catch {}
    }
}

$pModel = Start-Process -FilePath $VenvPython -ArgumentList @(
    "-m", "uvicorn", "serving.app:app", "--host", "127.0.0.1", "--port", "8001", "--workers", "1"
) -RedirectStandardOutput (Join-Path $LogDir "model_api.out.log") -RedirectStandardError (Join-Path $LogDir "model_api.err.log") -PassThru -WindowStyle Hidden
$pids["model_api"] = $pModel.Id

$pAgent = Start-Process -FilePath $VenvPython -ArgumentList @(
    "-m", "uvicorn", "agent.app:app", "--host", "127.0.0.1", "--port", "8002", "--workers", "1"
) -RedirectStandardOutput (Join-Path $LogDir "agent_api.out.log") -RedirectStandardError (Join-Path $LogDir "agent_api.err.log") -PassThru -WindowStyle Hidden
$pids["agent_api"] = $pAgent.Id

$pUi = Start-Process -FilePath $VenvPython -ArgumentList @(
    "-m", "streamlit", "run", "ui/streamlit_app.py", "--server.port", "8501", "--server.address", "127.0.0.1", "--server.headless", "true"
) -RedirectStandardOutput (Join-Path $LogDir "streamlit.out.log") -RedirectStandardError (Join-Path $LogDir "streamlit.err.log") -PassThru -WindowStyle Hidden
$pids["streamlit"] = $pUi.Id

$pids | ConvertTo-Json | Set-Content -Path $PidFile -Encoding UTF8

Write-Host "`nGroundedQuery local services started (low-RAM mode):"
Write-Host "  Streamlit UI : http://127.0.0.1:8501"
Write-Host "  Model API    : http://127.0.0.1:8001/docs"
Write-Host "  Agent API    : http://127.0.0.1:8002/docs"
if (-not $SkipMlflow) { Write-Host "  MLflow UI    : http://127.0.0.1:5000" }
Write-Host "  Logs         : $LogDir"
Write-Host "Stop all services with: .\scripts\stop_local.ps1"
