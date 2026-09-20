#!/usr/bin/env bash
set -euo pipefail

SSAS_ROOT="${1:-/var/www/ssas}"
SOURCE_ROOT="${SSAS_ROOT}/aerialdata"
RUN_ID="${2:-09d5d9e4-a14c-4c9c-a748-b3ff396f0189}"
MODE="${3:-publish}"
CREDENTIALS="${SSAS_CREDENTIALS_FILE:-/etc/ssas/ssas-worker.env}"
PSQL_BIN="/usr/lib/postgresql/16/bin/psql"
PYTHON_BIN="/home/eric/anaconda3/envs/earth/bin/python"

if [[ ! -f "${CREDENTIALS}" ]]; then
    echo "Missing local development credentials file" >&2
    exit 2
fi
if [[ ! -f "${SSAS_ROOT}/migrations/019_physical_gap_sgap.sql" ]]; then
    echo "Missing SGAP migration" >&2
    exit 2
fi
if [[ ! -f "${SOURCE_ROOT}/sgap.py" ]]; then
    echo "Missing SGAP calculator" >&2
    exit 2
fi
if [[ ! -f "${SSAS_ROOT}/deploy/audit-sgap-source.sql" ]]; then
    echo "Missing SGAP source audit" >&2
    exit 2
fi
if [[ ! -f "${SSAS_ROOT}/deploy/audit-sgap-result.sql" ]]; then
    echo "Missing SGAP result audit" >&2
    exit 2
fi
if [[ "${MODE}" != "publish" && "${MODE}" != "dry-run" && "${MODE}" != "audit" ]]; then
    echo "Mode must be publish, dry-run, or audit" >&2
    exit 2
fi

set -a
# shellcheck disable=SC1090
source "${CREDENTIALS}"
set +a

if [[ -z "${SSAS_LOCAL_POSTGRES_USER:-}" || -z "${SSAS_LOCAL_POSTGRES_PASSWORD:-}" ]]; then
    echo "Local PostgreSQL credentials are incomplete" >&2
    exit 2
fi

export PGPASSWORD="${SSAS_LOCAL_POSTGRES_PASSWORD}"
"${PSQL_BIN}" \
    -X \
    -h 127.0.0.1 \
    -U "${SSAS_LOCAL_POSTGRES_USER}" \
    -d ssas \
    -v ON_ERROR_STOP=1 \
    -f "${SSAS_ROOT}/migrations/019_physical_gap_sgap.sql"

"${PSQL_BIN}" \
    -X \
    -h 127.0.0.1 \
    -U "${SSAS_LOCAL_POSTGRES_USER}" \
    -d ssas \
    -v ON_ERROR_STOP=1 \
    -v "run_id=${RUN_ID}" \
    -f "${SSAS_ROOT}/deploy/audit-sgap-source.sql"

arguments=(
    --run-id "${RUN_ID}"
    --postgres-dsn "dbname=ssas host=127.0.0.1"
)
if [[ "${MODE}" == "dry-run" ]]; then
    arguments+=(--dry-run)
fi

if [[ "${MODE}" != "audit" ]]; then
    "${PYTHON_BIN}" -u "${SOURCE_ROOT}/sgap.py" "${arguments[@]}"
fi

if [[ "${MODE}" == "publish" || "${MODE}" == "audit" ]]; then
    "${PSQL_BIN}" \
        -X \
        -h 127.0.0.1 \
        -U "${SSAS_LOCAL_POSTGRES_USER}" \
        -d ssas \
        -v ON_ERROR_STOP=1 \
        -v "run_id=${RUN_ID}" \
        -f "${SSAS_ROOT}/deploy/audit-sgap-result.sql"
fi
