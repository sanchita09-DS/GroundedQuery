#!/usr/bin/env bash
# Create the dedicated read-only role for operational dashboard records.
# The script is safe to rerun after the Postgres volume has already been initialized.
set -Eeuo pipefail

: "${POSTGRES_USER:?POSTGRES_USER is required}"
: "${POSTGRES_DB:?POSTGRES_DB is required}"
: "${OPS_RO_PASSWORD:?Set OPS_RO_PASSWORD in the runtime environment}"

sql_file=/scripts/ops_reader.sql
if [[ ! -r "$sql_file" ]]; then
  sql_file="$(cd "$(dirname "${BASH_SOURCE[0]}")/../../scripts" && pwd)/ops_reader.sql"
fi

psql -v ON_ERROR_STOP=1 \
  --username "$POSTGRES_USER" \
  --dbname "$POSTGRES_DB" \
  --set=ops_password="$OPS_RO_PASSWORD" \
  --set=db_name="$POSTGRES_DB" \
  --set=owner="$POSTGRES_USER" \
  --file="$sql_file"
