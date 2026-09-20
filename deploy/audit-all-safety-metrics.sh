#!/usr/bin/env bash
set -euo pipefail

SSAS_ROOT="${1:-/var/www/ssas}"
SOURCE_ROOT="${SSAS_ROOT}/aerialdata"
RUN_ID="${2:-09d5d9e4-a14c-4c9c-a748-b3ff396f0189}"
CREDENTIALS="${SSAS_CREDENTIALS_FILE:-/etc/ssas/ssas-worker.env}"
PSQL_BIN="/usr/lib/postgresql/16/bin/psql"

for metric in sgap tgap drac mdrac br; do
    "${SSAS_ROOT}/deploy/publish-${metric}.sh" "${SSAS_ROOT}" "${RUN_ID}" audit
done

set -a
# shellcheck disable=SC1090
source "${CREDENTIALS}"
set +a
export PGPASSWORD="${SSAS_LOCAL_POSTGRES_PASSWORD}"
"${PSQL_BIN}" -X -h 127.0.0.1 -U "${SSAS_LOCAL_POSTGRES_USER}" \
    -d ssas -v ON_ERROR_STOP=1 -v "run_id=${RUN_ID}" \
    -f "${SSAS_ROOT}/deploy/audit-all-safety-metrics.sql"
