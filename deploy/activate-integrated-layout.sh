#!/usr/bin/env bash
set -euo pipefail

TARGET_ROOT="${1:-/var/www/ssas}"
SYSTEMD_TARGET="/etc/systemd/system/ssas-api.service"
WORKER_SYSTEMD_TARGET="/etc/systemd/system/ssas-analysis-worker.service"
CALIBRATION_WORKER_SYSTEMD_TARGET="/etc/systemd/system/ssas-calibration-worker.service"
THUMBNAIL_BACKFILL_SYSTEMD_TARGET="/etc/systemd/system/ssas-thumbnail-backfill.service"
NGINX_TARGET="/etc/nginx/sites-available/ssas"
BACKUP_ROOT="${TARGET_ROOT}/deploy/backups"
STAMP="$(date +%Y%m%d-%H%M%S)"
BACKUP_DIR="${BACKUP_ROOT}/${STAMP}-before-activation"
RUNTIME_USER="${SSAS_RUNTIME_USER:-${SUDO_USER:-}}"
if [[ -z "${RUNTIME_USER}" || "${RUNTIME_USER}" == "root" ]]; then
    echo "Activation must be started by the Ubuntu backend user, not root" >&2
    exit 2
fi
RUNTIME_GROUP="$(id -gn "${RUNTIME_USER}")"
RUNTIME_HOME="$(getent passwd "${RUNTIME_USER}" | awk -F: 'NR==1 {print $6}')"
if [[ -z "${RUNTIME_GROUP}" || -z "${RUNTIME_HOME}" || ! -d "${RUNTIME_HOME}" ]]; then
    echo "Cannot resolve the Ubuntu backend user: ${RUNTIME_USER}" >&2
    exit 2
fi

render_unit() {
    local template="$1"
    local destination="$2"
    sed \
        -e "s|@SSAS_RUNTIME_USER@|${RUNTIME_USER}|g" \
        -e "s|@SSAS_RUNTIME_GROUP@|${RUNTIME_GROUP}|g" \
        -e "s|@SSAS_RUNTIME_HOME@|${RUNTIME_HOME}|g" \
        "${template}" > "${destination}"
}

if [[ ${EUID} -ne 0 ]]; then
    echo "Run with sudo: sudo $0 ${TARGET_ROOT}" >&2
    exit 2
fi

required_files=(
    "${TARGET_ROOT}/frontend/dist/index.html"
    "${TARGET_ROOT}/backend/ssas_api/main.py"
    "${TARGET_ROOT}/aerialdata/geocord.py"
    "${TARGET_ROOT}/workers/analysis_healthcheck.py"
    "${TARGET_ROOT}/workers/full_analysis_worker.py"
    "${TARGET_ROOT}/migrations/043_automatic_container_time_basis.sql"
    "${TARGET_ROOT}/migrations/045_permanent_site_deletion.sql"
    "${TARGET_ROOT}/migrations/046_restore_metric_definitions.sql"
    "${TARGET_ROOT}/migrations/047_single_table_carlist.sql"
    "${TARGET_ROOT}/migrations/048_simplify_carlist_columns.sql"
    "${TARGET_ROOT}/migrations/049_retire_legacy_sample_foreign_keys.sql"
    "${TARGET_ROOT}/deploy/ssas-api.service"
    "${TARGET_ROOT}/deploy/ssas-analysis-worker.service"
    "${TARGET_ROOT}/deploy/ssas-calibration-worker.service"
    "${TARGET_ROOT}/deploy/ssas-thumbnail-backfill.service"
    "${TARGET_ROOT}/deploy/nginx-ssas.conf"
)
for path in "${required_files[@]}"; do
    if [[ ! -f "${path}" ]]; then
        echo "Required deployment file is missing: ${path}" >&2
        exit 3
    fi
done

install -d -m 0750 "${BACKUP_DIR}"
cp -a "${SYSTEMD_TARGET}" "${BACKUP_DIR}/ssas-api.service"
if [[ -f "${WORKER_SYSTEMD_TARGET}" ]]; then
    cp -a "${WORKER_SYSTEMD_TARGET}" "${BACKUP_DIR}/ssas-analysis-worker.service"
fi
if [[ -f "${CALIBRATION_WORKER_SYSTEMD_TARGET}" ]]; then
    cp -a "${CALIBRATION_WORKER_SYSTEMD_TARGET}" "${BACKUP_DIR}/ssas-calibration-worker.service"
fi
cp -a "${NGINX_TARGET}" "${BACKUP_DIR}/nginx-ssas.conf"

rollback() {
    echo "Activation failed; restoring service configuration from ${BACKUP_DIR}" >&2
    cp -a "${BACKUP_DIR}/ssas-api.service" "${SYSTEMD_TARGET}"
    if [[ -f "${BACKUP_DIR}/ssas-analysis-worker.service" ]]; then
        cp -a "${BACKUP_DIR}/ssas-analysis-worker.service" "${WORKER_SYSTEMD_TARGET}"
    else
        rm -f "${WORKER_SYSTEMD_TARGET}"
    fi
    if [[ -f "${BACKUP_DIR}/ssas-calibration-worker.service" ]]; then
        cp -a "${BACKUP_DIR}/ssas-calibration-worker.service" "${CALIBRATION_WORKER_SYSTEMD_TARGET}"
    else
        rm -f "${CALIBRATION_WORKER_SYSTEMD_TARGET}"
    fi
    cp -a "${BACKUP_DIR}/nginx-ssas.conf" "${NGINX_TARGET}"
    systemctl daemon-reload
    systemctl restart ssas-api.service || true
    systemctl restart ssas-analysis-worker.service || true
    systemctl restart ssas-calibration-worker.service || true
    systemctl reload nginx.service || true
}
trap rollback ERR

RENDER_DIR="$(mktemp -d /tmp/ssas-unit-render.XXXXXX)"
trap 'rm -rf "${RENDER_DIR}"' EXIT
render_unit "${TARGET_ROOT}/deploy/ssas-api.service" "${RENDER_DIR}/ssas-api.service"
render_unit "${TARGET_ROOT}/deploy/ssas-analysis-worker.service" "${RENDER_DIR}/ssas-analysis-worker.service"
render_unit "${TARGET_ROOT}/deploy/ssas-calibration-worker.service" "${RENDER_DIR}/ssas-calibration-worker.service"
render_unit "${TARGET_ROOT}/deploy/ssas-thumbnail-backfill.service" "${RENDER_DIR}/ssas-thumbnail-backfill.service"
install -o root -g root -m 0644 "${RENDER_DIR}/ssas-api.service" "${SYSTEMD_TARGET}"
install -o root -g root -m 0644 "${RENDER_DIR}/ssas-analysis-worker.service" "${WORKER_SYSTEMD_TARGET}"
install -o root -g root -m 0644 "${RENDER_DIR}/ssas-calibration-worker.service" "${CALIBRATION_WORKER_SYSTEMD_TARGET}"
install -o root -g root -m 0644 "${RENDER_DIR}/ssas-thumbnail-backfill.service" "${THUMBNAIL_BACKFILL_SYSTEMD_TARGET}"
render_unit "${TARGET_ROOT}/deploy/nginx-ssas.conf" "${RENDER_DIR}/nginx-ssas.conf"
install -o root -g root -m 0644 "${RENDER_DIR}/nginx-ssas.conf" "${NGINX_TARGET}"
runuser -u postgres -- psql -v ON_ERROR_STOP=1 -d ssas \
    -f "${TARGET_ROOT}/migrations/043_automatic_container_time_basis.sql"
runuser -u postgres -- psql -v ON_ERROR_STOP=1 -d ssas \
    -f "${TARGET_ROOT}/migrations/045_permanent_site_deletion.sql"
runuser -u postgres -- psql -v ON_ERROR_STOP=1 -d ssas \
    -f "${TARGET_ROOT}/migrations/046_restore_metric_definitions.sql"
runuser -u postgres -- psql -v ON_ERROR_STOP=1 -d ssas \
    -f "${TARGET_ROOT}/migrations/047_single_table_carlist.sql"
runuser -u postgres -- psql -v ON_ERROR_STOP=1 -d ssas \
    -f "${TARGET_ROOT}/migrations/048_simplify_carlist_columns.sql"
runuser -u postgres -- psql -v ON_ERROR_STOP=1 -d ssas \
    -f "${TARGET_ROOT}/migrations/049_retire_legacy_sample_foreign_keys.sql"
systemctl daemon-reload
nginx -t
systemctl restart ssas-api.service
systemctl enable ssas-analysis-worker.service
systemctl restart ssas-analysis-worker.service
systemctl enable ssas-calibration-worker.service
systemctl restart ssas-calibration-worker.service
systemctl start ssas-thumbnail-backfill.service
systemctl reload nginx.service

api_ready=false
for _attempt in {1..30}; do
    if curl --fail --silent http://127.0.0.1/api/health >/dev/null; then
        api_ready=true
        break
    fi
    sleep 1
done
if [[ "${api_ready}" != true ]]; then
    curl --fail --silent --show-error http://127.0.0.1/api/health >/dev/null
fi
trap - ERR
echo "Integrated SSAS layout activated; backup: ${BACKUP_DIR}"
