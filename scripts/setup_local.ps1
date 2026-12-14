<#
.SYNOPSIS
  Low-RAM Windows local setup (no Docker, no Airflow, no local Ollama).
.DESCRIPTION
  Verifies Python 3.11, prepares .venv, installs pinned dependencies, initializes
  local PostgreSQL databases/roles/schemas, runs synthetic backfill + dbt + ML
  training/promotion/batch-forecast/drift check.
#>
param(
    [switch]$SkipPipInstall,
    [switch]$SkipDbInit,
    [string]$PostgresAdminUser = ""
)

$ErrorActionPreference = "Stop"
$RepoRoot = Split-Path -Parent $PSScriptRoot
Set-Location $RepoRoot

function Import-DotEnv([string]$Path) {
    if (-not (Test-Path $Path)) { return }
    foreach ($line in Get-Content $Path) {
        $trimmed = $line.Trim()
        if (-not $trimmed -or $trimmed.StartsWith("#")) { continue }
        if ($trimmed -notmatch "^([A-Za-z_][A-Za-z0-9_]*)=(.*)$") { continue }
        $key = $matches[1]
        $val = $matches[2].Trim()
        if ($val.Length -ge 2 -and (($val.StartsWith('"') -and $val.EndsWith('"')) -or ($val.StartsWith("'") -and $val.EndsWith("'")))) {
            $val = $val.Substring(1, $val.Length - 2)
        }
        if (-not [Environment]::GetEnvironmentVariable($key, "Process")) {
            [Environment]::SetEnvironmentVariable($key, $val, "Process")
        }
    }
}

Write-Host "== Checking Python 3.11 virtual environment"
$VenvPython = Join-Path $RepoRoot ".venv\Scripts\python.exe"
if (-not (Test-Path $VenvPython)) {
    Write-Host "Creating .venv with Python 3.11..."
    & py -3.11 -m venv (Join-Path $RepoRoot ".venv")
}
$pyVer = (& $VenvPython -c "import sys; print(f'{sys.version_info.major}.{sys.version_info.minor}')").Trim()
if ($pyVer -ne "3.11") {
    throw "Expected Python 3.11 in .venv, found $pyVer. Note: .venv-1 may point to a different Python; use .venv (Python 3.11)."
}
Write-Host "Using Python $pyVer at $VenvPython"

if (-not (Test-Path ".env")) {
    Copy-Item ".env.example" ".env"
    Write-Host "Created .env from .env.example. Set GROQ_API_KEY in .env before running the agent."
}

Import-DotEnv (Join-Path $RepoRoot ".env")

# Enforce low-memory local Windows defaults without mutating .env
$env:LOW_MEMORY_MODE = "1"
$env:DB_POOL_SIZE = "2"
$env:DB_MAX_OVERFLOW = "2"
$env:ML_N_JOBS = "1"
$env:PYTHONPATH = $RepoRoot
if (-not $env:POSTGRES_HOST -or $env:POSTGRES_HOST -eq "postgres") { $env:POSTGRES_HOST = "localhost" }
if (-not $env:MLFLOW_TRACKING_URI -or $env:MLFLOW_TRACKING_URI -eq "http://mlflow:5000") { $env:MLFLOW_TRACKING_URI = "http://127.0.0.1:5000" }
if (-not $env:DBT_PROFILES_DIR) { $env:DBT_PROFILES_DIR = Join-Path $RepoRoot "dbt_project" }

if (-not $SkipPipInstall) {
    Write-Host "`n== Installing pinned requirements into .venv"
    & $VenvPython -m pip install -r requirements.txt -r requirements-dbt.txt
}

if (-not $SkipDbInit) {
    Write-Host "`n== Step 1-3: Connecting via PostgreSQL administrator and initializing databases/roles"
    $pgHost = if ($env:POSTGRES_HOST) { $env:POSTGRES_HOST } else { "localhost" }
    $pgPort = if ($env:POSTGRES_PORT) { $env:POSTGRES_PORT } else { "5432" }
    $pgUser = if ($env:POSTGRES_USER) { $env:POSTGRES_USER } else { "gq" }
    $pgDb = if ($env:POSTGRES_DB) { $env:POSTGRES_DB } else { "grounded" }
    $pgAdminUser = if ($PostgresAdminUser) {
        $PostgresAdminUser
    } elseif ($env:POSTGRES_ADMIN_USER) {
        $env:POSTGRES_ADMIN_USER
    } else {
        "postgres"
    }
    $pgAdminDb = if ($env:POSTGRES_ADMIN_DB) { $env:POSTGRES_ADMIN_DB } else { "postgres" }

    $env:POSTGRES_ADMIN_USER = $pgAdminUser
    $env:POSTGRES_ADMIN_DB = $pgAdminDb

    $hadAdminPass = [bool]($env:POSTGRES_ADMIN_PASSWORD -or $env:POSTGRES_SUPERUSER_PASSWORD)
    if (-not $hadAdminPass) {
        $secure = Read-Host "Enter PostgreSQL administrator ($pgAdminUser) password" -AsSecureString
        $bstr = [Runtime.InteropServices.Marshal]::SecureStringToBSTR($secure)
        try {
            $env:POSTGRES_ADMIN_PASSWORD = [Runtime.InteropServices.Marshal]::PtrToStringAuto($bstr)
        } finally {
            [Runtime.InteropServices.Marshal]::ZeroFreeBSTR($bstr)
        }
    } elseif (-not $env:POSTGRES_ADMIN_PASSWORD -and $env:POSTGRES_SUPERUSER_PASSWORD) {
        $env:POSTGRES_ADMIN_PASSWORD = $env:POSTGRES_SUPERUSER_PASSWORD
    }

    try {
        Write-Host "Initializing '$pgDb', 'mlflow', '$pgUser', schemas, and read-only roles as '$pgAdminUser'..."
        & $VenvPython (Join-Path $RepoRoot "scripts\init_db.py")
        if ($LASTEXITCODE -ne 0) { throw "Database initialization failed." }
    } finally {
        if (-not $hadAdminPass) {
            Remove-Item Env:POSTGRES_ADMIN_PASSWORD -ErrorAction SilentlyContinue
        }
    }

    Write-Host "`n== Step 4: Verifying '$pgUser' and 'agent_ro' connections after initialization"
    & $VenvPython -c @"
from sqlalchemy import text
from common.db import owner_engine
from agent.db import readonly_engine

with owner_engine().connect() as conn:
    conn.execute(text('SELECT 1'))
with readonly_engine().connect() as conn:
    conn.execute(text('SELECT 1'))
print('Verified owner and read-only database connections successfully.')
"@
    if ($LASTEXITCODE -ne 0) { throw "Post-initialization database verification failed." }
}

Write-Host "`n== Loading synthetic mandi history (if bronze is empty)"
$rowCount = (& $VenvPython -c "from common.db import owner_engine; from sqlalchemy import text;
try:
    with owner_engine().connect() as c:
        print(c.execute(text('SELECT count(*) FROM bronze.mandi_prices_raw')).scalar())
except Exception:
    print(0)").Trim()
if ([int]$rowCount -eq 0) {
    & $VenvPython -m ingestion.synthetic_backfill --days 730
    if ($LASTEXITCODE -ne 0) { throw "Synthetic backfill failed." }
} else {
    Write-Host "bronze.mandi_prices_raw already has $rowCount rows; skipping duplicate backfill."
}

Write-Host "`n== Running dbt seed, run, and test"
$DbtExe = Join-Path $RepoRoot ".venv\Scripts\dbt.exe"
Push-Location (Join-Path $RepoRoot "dbt_project")
try {
    & $DbtExe seed --profiles-dir .
    if ($LASTEXITCODE -ne 0) { throw "dbt seed failed." }
    & $DbtExe run --profiles-dir .
    if ($LASTEXITCODE -ne 0) { throw "dbt run failed." }
    & $DbtExe test --profiles-dir .
    if ($LASTEXITCODE -ne 0) { throw "dbt test failed." }
} finally {
    Pop-Location
}

Write-Host "`n== Checking MLflow server on 127.0.0.1:5000"
$mlflowProc = $null
$mlflowUp = $false
try {
    $resp = Invoke-WebRequest -Uri "http://127.0.0.1:5000/health" -TimeoutSec 2 -UseBasicParsing
    if ($resp.StatusCode -eq 200) { $mlflowUp = $true }
} catch {}

$pgUser = if ($env:POSTGRES_USER) { $env:POSTGRES_USER } else { "gq" }
$pgPass = if ($env:POSTGRES_PASSWORD) { $env:POSTGRES_PASSWORD } else { "gqpass" }
$pgHost = if ($env:POSTGRES_HOST) { $env:POSTGRES_HOST } else { "localhost" }
$pgPort = if ($env:POSTGRES_PORT) { $env:POSTGRES_PORT } else { "5432" }
$artifactRoot = Join-Path $RepoRoot "mlartifacts"
New-Item -ItemType Directory -Force -Path $artifactRoot | Out-Null
$artifactUri = ([System.Uri](Resolve-Path $artifactRoot).Path).AbsoluteUri

if (-not $mlflowUp) {
    Write-Host "Starting temporary local MLflow server for training & registration..."
    $mlflowExe = Join-Path $RepoRoot ".venv\Scripts\mlflow.exe"
    $backendUri = "postgresql+psycopg2://${pgUser}:${pgPass}@${pgHost}:${pgPort}/mlflow"
    $logDir = Join-Path $RepoRoot "reports\local_logs"
    New-Item -ItemType Directory -Force -Path $logDir | Out-Null
    $mlflowOutLog = Join-Path $logDir "mlflow_setup.out.log"
    $mlflowErrLog = Join-Path $logDir "mlflow_setup.err.log"

    $mlflowProc = Start-Process -FilePath $mlflowExe -ArgumentList @(
        "server",
        "--backend-store-uri", $backendUri,
        "--serve-artifacts",
        "--artifacts-destination", $artifactUri,
        "--host", "127.0.0.1",
        "--port", "5000"
    ) -RedirectStandardOutput $mlflowOutLog -RedirectStandardError $mlflowErrLog -PassThru -WindowStyle Hidden

    for ($i = 0; $i -lt 60; $i++) {
        Start-Sleep -Seconds 1
        if ($mlflowProc.HasExited) {
            $errTail = if (Test-Path $mlflowErrLog) { (Get-Content $mlflowErrLog -Tail 20) -join "`n" } else { "" }
            throw "MLflow server exited early (code $($mlflowProc.ExitCode)). Check $mlflowErrLog`n$errTail"
        }
        try {
            $resp = Invoke-WebRequest -Uri "http://127.0.0.1:5000/health" -TimeoutSec 2 -UseBasicParsing
            if ($resp.StatusCode -eq 200) { $mlflowUp = $true; break }
        } catch {}
    }
    if (-not $mlflowUp) { throw "MLflow server failed to start on 127.0.0.1:5000 within 60s. Check $mlflowErrLog" }
}

try {
    Write-Host "`n== Training candidates, running quality gate, batch forecast, and drift check"
    & $VenvPython -m ml.train
    if ($LASTEXITCODE -ne 0) { throw "ml.train failed." }
    & $VenvPython -m ml.promote
    if ($LASTEXITCODE -ne 0) { throw "ml.promote failed." }
    & $VenvPython -m ml.predict_batch
    if ($LASTEXITCODE -ne 0) { throw "ml.predict_batch failed." }
    & $VenvPython -m ml.drift
    if ($LASTEXITCODE -ne 0) { throw "ml.drift failed." }
} finally {
    if ($mlflowProc -and -not $mlflowProc.HasExited) {
        & taskkill /PID $mlflowProc.Id /T /F 2>$null | Out-Null
    }
}

Write-Host "`nLocal low-RAM setup complete! Start services with: .\scripts\run_local.ps1"
