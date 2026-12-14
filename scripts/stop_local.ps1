$ErrorActionPreference = "SilentlyContinue"
$RepoRoot = Split-Path -Parent $PSScriptRoot
$PidFile = Join-Path $RepoRoot "reports\local_logs\pids.json"

if (-not (Test-Path $PidFile)) {
    Write-Host "No running local PID file found at $PidFile."
    exit 0
}

$pids = Get-Content $PidFile -Raw | ConvertFrom-Json
foreach ($prop in $pids.PSObject.Properties) {
    $procId = [int]$prop.Value
    if ($procId -gt 0) {
        & taskkill /PID $procId /T /F 2>$null | Out-Null
        Write-Host "Stopped $($prop.Name) (PID $procId)"
    }
}
Remove-Item $PidFile -Force -ErrorAction SilentlyContinue
