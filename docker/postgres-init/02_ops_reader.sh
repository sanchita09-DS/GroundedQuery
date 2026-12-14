#!/usr/bin/env bash
# Creates the read-only role used ONLY by the System health page. Runs automatically on a fresh volume.
# On an existing database run it once by hand:
#   docker compose up -d postgres
#   docker compose exec postgres bash /docker-entrypoint-initdb.d/02_ops_reader.sh
set -Eeuo pipefail
: "${POSTGRES_USER:?}" "${POSTGRES_DB:?}"
SQL_FILE="/scripts/ops_reader.sql"
[ -f "$SQL_FILE" ] || SQL_FILE="$(dirname "$0")/../../scripts/ops_reader.sql"
psql -v ON_ERROR_STOP=1 --username "$POSTGRES_USER" --dbname "$POSTGRES_DB" \
  --set=ops_password="${OPS_RO_PASSWORD:-opsro}" --set=db_name="$POSTGRES_DB" --set=owner="$POSTGRES_USER" \
  -f "$SQL_FILE"
echo "ops_ro role ready"
