#!/usr/bin/env bash
# Idempotent bootstrap script for GroundedQuery on Ubuntu 24.04 EC2 (t3.small, x86_64).
# Run from the repository root: bash deploy/ec2/bootstrap_ec2.sh
set -euo pipefail

cd "$(dirname "${BASH_SOURCE[0]}")/../.."
COMPOSE="docker compose -f docker-compose.prod.yml"

step() { printf '\n==> %s\n' "$1"; }

# 1. Ensure 2 GB swap exists for safe Docker builds & scikit-learn training on 2 GB RAM
if ! swapon --show | grep -q '/swapfile'; then
  step "Creating 2 GB swap file (/swapfile)"
  sudo fallocate -l 2G /swapfile
  sudo chmod 600 /swapfile
  sudo mkswap /swapfile
  sudo swapon /swapfile
  if ! grep -q '/swapfile' /etc/fstab; then
    echo '/swapfile none swap sw 0 0' | sudo tee -a /etc/fstab >/dev/null
  fi
fi

# 2. Install Docker Engine + Compose v2 on Ubuntu 24.04 if missing
if ! command -v docker >/dev/null 2>&1; then
  step "Installing Docker Engine and Compose v2"
  sudo apt-get update -y
  sudo apt-get install -y ca-certificates curl openssl
  sudo install -m 0755 -d /etc/apt/keyrings
  sudo curl -fsSL https://download.docker.com/linux/ubuntu/gpg -o /etc/apt/keyrings/docker.asc
  sudo chmod a+r /etc/apt/keyrings/docker.asc
  echo \
    "deb [arch=$(dpkg --print-architecture) signed-by=/etc/apt/keyrings/docker.asc] https://download.docker.com/linux/ubuntu \
    $(. /etc/os-release && echo "$VERSION_CODENAME") stable" | \
    sudo tee /etc/apt/sources.list.d/docker.list >/dev/null
  sudo apt-get update -y
  sudo apt-get install -y docker-ce docker-ce-cli containerd.io docker-buildx-plugin docker-compose-plugin
  sudo usermod -aG docker "$USER" || true
fi

# Use sudo for docker if the current shell hasn't picked up the docker group yet
DOCKER_CMD="docker"
if ! docker info >/dev/null 2>&1; then
  DOCKER_CMD="sudo docker"
  COMPOSE="sudo docker compose -f docker-compose.prod.yml"
fi

# 3. Create .env with strong generated secrets if missing
if [[ ! -f .env ]]; then
  step "Creating .env from deploy/ec2/.env.ec2.example with generated secrets"
  cp deploy/ec2/.env.ec2.example .env
  chmod 600 .env
  sed -i "s|REPLACE_WITH_STRONG_PASSWORD|$(openssl rand -hex 20)|g" .env
  sed -i "s|REPLACE_WITH_STRONG_AGENT_RO_PASSWORD|$(openssl rand -hex 20)|g" .env
  sed -i "s|REPLACE_WITH_STRONG_OPS_RO_PASSWORD|$(openssl rand -hex 20)|g" .env
  sed -i "s|REPLACE_WITH_RANDOM_32_CHAR_TOKEN|$(openssl rand -hex 24)|g" .env
  echo "Generated .env with random database passwords and AGENT_API_TOKEN."
  echo "ACTION REQUIRED: Edit .env and set GROQ_API_KEY, then re-run: bash deploy/ec2/bootstrap_ec2.sh"
  exit 0
fi

chmod 600 .env
if ! grep -Eq '^GROQ_API_KEY=[^[:space:]]+' .env || grep -Eq '^GROQ_API_KEY=(REPLACE_WITH_REAL_GROQ_API_KEY|PASTE_YOUR_GROQ_API_KEY_HERE)[[:space:]]*$' .env; then
  echo "ERROR: Set a valid GROQ_API_KEY in .env before running bootstrap." >&2
  exit 1
fi

# 4. Build production images sequentially to avoid parallel pip memory spikes on 2 GB RAM
step "Building production Docker images (sequentially for low RAM)"
$COMPOSE build mlflow
$COMPOSE build model_api
$COMPOSE --profile tools build dbt

# 5. Start PostgreSQL & MLflow and wait for health checks
step "Starting PostgreSQL and MLflow"
$COMPOSE up -d postgres mlflow

wait_healthy() {
  local svc="$1"
  for _ in $(seq 1 40); do
    if $COMPOSE ps --format json "$svc" 2>/dev/null | grep -Eq '"Health":[[:space:]]*"healthy"'; then
      return 0
    fi
    sleep 3
  done
  echo "ERROR: Service $svc did not become healthy in time." >&2
  $COMPOSE logs --tail=50 "$svc"
  exit 1
}

wait_healthy postgres
wait_healthy mlflow

# 6. Sequential data ingestion, dbt transformations, and ML pipeline
step "Running synthetic backfill (730 days)"
$COMPOSE --profile tools run --rm tools python -m ingestion.synthetic_backfill --days 730

if ! grep -Eq '^DATA_GOV_API_KEY=($|PASTE_|REPLACE_)' .env && grep -Eq '^DATA_GOV_API_KEY=.+' .env; then
  step "Fetching sample live Agmarknet records"
  $COMPOSE --profile tools run --rm tools python -m ingestion.fetch_agmarknet --max 500 || \
    echo "Live Agmarknet fetch skipped/failed; continuing with synthetic data."
fi

step "Running dbt seed, run, and test"
$COMPOSE --profile tools run --rm dbt seed
$COMPOSE --profile tools run --rm dbt run
$COMPOSE --profile tools run --rm dbt test

step "Training, promoting, and batch-scoring ML model"
$COMPOSE --profile tools run --rm tools python -m ml.train
$COMPOSE --profile tools run --rm tools python -m ml.promote --fail-on-reject
$COMPOSE --profile tools run --rm tools python -m ml.predict_batch

# 7. Start application services and Caddy reverse proxy
step "Starting Model API, Agent API, Streamlit UI, and Caddy"
$COMPOSE up -d model_api agent_api ui caddy

wait_healthy model_api
wait_healthy agent_api
wait_healthy ui

step "Deployment complete"
$COMPOSE ps
IMDS_TOKEN="$(curl -fsS -X PUT -H 'X-aws-ec2-metadata-token-ttl-seconds: 60' --max-time 2 http://169.254.169.254/latest/api/token 2>/dev/null || true)"
if [[ -n "$IMDS_TOKEN" ]]; then
  PUBLIC_IP="$(curl -fsS -H "X-aws-ec2-metadata-token: $IMDS_TOKEN" --max-time 2 http://169.254.169.254/latest/meta-data/public-ipv4 2>/dev/null || echo '<EC2_PUBLIC_IP>')"
else
  PUBLIC_IP="$(curl -fsS --max-time 2 http://169.254.169.254/latest/meta-data/public-ipv4 2>/dev/null || echo '<EC2_PUBLIC_IP>')"
fi
printf '\nGroundedQuery is live at: http://%s\n' "$PUBLIC_IP"
