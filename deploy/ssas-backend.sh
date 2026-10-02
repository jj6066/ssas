#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
SSAS_ROOT="$(cd "${SCRIPT_DIR}/.." && pwd)"
API_ROOT="${SSAS_ROOT}/backend"
ANALYSIS_ROOT="${SSAS_ROOT}/aerialdata"
TEST_ROOT="${SSAS_ROOT}/tests"
RUNTIME_USER="${SSAS_RUNTIME_USER:-${SUDO_USER:-$(id -un)}}"
RUNTIME_HOME="$(getent passwd "${RUNTIME_USER}" | awk -F: 'NR==1 {print $6}')"
if [[ -z "${RUNTIME_HOME}" || ! -d "${RUNTIME_HOME}" ]]; then
    echo "Cannot resolve a home directory for Ubuntu runtime user: ${RUNTIME_USER}" >&2
    exit 2
fi
PYTHON_BIN="${SSAS_ANALYSIS_PYTHON:-${RUNTIME_HOME}/anaconda3/envs/earth/bin/python}"
API_PYTHON_BIN="${SSAS_API_PYTHON:-/opt/ssas-api/.venv/bin/python}"
API_REQUIREMENTS_LOCK="${SSAS_ROOT}/deploy/ssas-api-requirements.lock.txt"
DATA_ROOT="${SSAS_DATA_ROOT:-${RUNTIME_HOME}/data/trans}"

verify_layout() {
    required_files=(
        "${API_ROOT}/ssas_api/main.py"
        "${ANALYSIS_ROOT}/full_analysis.py"
        "${ANALYSIS_ROOT}/sumo_road_section.py"
        "${SSAS_ROOT}/workers/full_analysis_worker.py"
        "${SSAS_ROOT}/workers/analysis_healthcheck.py"
        "${SSAS_ROOT}/migrations/025_full_analysis_jobs.sql"
        "${SSAS_ROOT}/migrations/026_fhwa_trajectory_ttc.sql"
        "${SSAS_ROOT}/migrations/027_metric_calculation_descriptions_and_fhwa_pet.sql"
        "${SSAS_ROOT}/migrations/028_fhwa_ppet_without_kinematics.sql"
        "${SSAS_ROOT}/migrations/029_metric_description_text_and_video_drac.sql"
        "${SSAS_ROOT}/migrations/030_video_path_mdrac.sql"
        "${SSAS_ROOT}/migrations/031_video_obb_sgap.sql"
        "${SSAS_ROOT}/migrations/032_video_longitudinal_tgap.sql"
        "${SSAS_ROOT}/migrations/033_video_observed_br.sql"
        "${SSAS_ROOT}/migrations/035_calibration_road_geometry_observation_window.sql"
        "${SSAS_ROOT}/migrations/036_current_analysis_results.sql"
        "${SSAS_ROOT}/migrations/037_canonical_bottom_center_coordinates.sql"
        "${SSAS_ROOT}/migrations/038_canonical_vehicle_center_coordinates.sql"
        "${SSAS_ROOT}/migrations/039_stable_vehicle_pose_and_ttc_resolution.sql"
        "${SSAS_ROOT}/migrations/040_safety_track_qualification.sql"
        "${SSAS_ROOT}/migrations/041_conflict_zones_before_ttc.sql"
        "${SSAS_ROOT}/migrations/042_project_single_calibration.sql"
        "${SSAS_ROOT}/migrations/043_automatic_container_time_basis.sql"
        "${SSAS_ROOT}/migrations/044_camera_single_calibration.sql"
        "${SSAS_ROOT}/migrations/045_permanent_site_deletion.sql"
        "${SSAS_ROOT}/migrations/046_restore_metric_definitions.sql"
        "${SSAS_ROOT}/migrations/047_single_table_carlist.sql"
        "${SSAS_ROOT}/migrations/048_simplify_carlist_columns.sql"
        "${SSAS_ROOT}/migrations/049_retire_legacy_sample_foreign_keys.sql"
        "${SSAS_ROOT}/deploy/ssas-api.service"
        "${API_REQUIREMENTS_LOCK}"
        "${SSAS_ROOT}/deploy/ssas-analysis-worker.service"
        "${SSAS_ROOT}/deploy/ssas-calibration-worker.service"
        "${SSAS_ROOT}/deploy/ssas-thumbnail-backfill.service"
    )
    for required_file in "${required_files[@]}"; do
        if [[ ! -f "${required_file}" ]]; then
            echo "Missing consolidated SSAS file: ${required_file}" >&2
            return 1
        fi
    done
}

verify_source() {
    verify_layout
    if [[ ! -x "${API_PYTHON_BIN}" ]]; then
        echo "Missing API Python runtime: ${API_PYTHON_BIN}" >&2
        return 1
    fi
    if [[ "$("${API_PYTHON_BIN}" -c 'import sys; print(f"{sys.version_info.major}.{sys.version_info.minor}")')" != "3.12" ]]; then
        echo "API Python runtime must use Python 3.12: ${API_PYTHON_BIN}" >&2
        return 1
    fi
    diff -u \
        <(LC_ALL=C sort "${API_REQUIREMENTS_LOCK}") \
        <("${API_PYTHON_BIN}" -m pip freeze | LC_ALL=C sort)
    "${API_PYTHON_BIN}" -m pip check
    while IFS= read -r script; do
        bash -n "${script}"
    done < <(find "${SSAS_ROOT}/deploy" -maxdepth 1 -type f -name '*.sh' -print | sort)

    MPLCONFIGDIR=/tmp/ssas-matplotlib-cache \
    PYTHONPATH="${SSAS_ROOT}:${API_ROOT}:${ANALYSIS_ROOT}" \
        "${PYTHON_BIN}" -m compileall -q \
        "${API_ROOT}/ssas_api" "${ANALYSIS_ROOT}" "${SSAS_ROOT}/workers" "${TEST_ROOT}"

    (
        cd "${TEST_ROOT}"
        MPLCONFIGDIR=/tmp/ssas-matplotlib-cache \
        PYTHONPATH="${SSAS_ROOT}:${API_ROOT}:${ANALYSIS_ROOT}" \
            "${PYTHON_BIN}" -m pytest -q
    )

    MPLCONFIGDIR=/tmp/ssas-matplotlib-cache \
    YOLO_CONFIG_DIR=/tmp/ssas-ultralytics-config \
        "${PYTHON_BIN}" "${SSAS_ROOT}/workers/analysis_healthcheck.py" \
        --analysis-root "${ANALYSIS_ROOT}" \
        --worker-root "${SSAS_ROOT}/workers" \
        --data-root "${DATA_ROOT}"
}

command="${1:---verify}"
case "${command}" in
    --verify)
        verify_source
        ;;
    --activate)
        verify_source
        if [[ ${EUID} -eq 0 ]]; then
            exec "${SSAS_ROOT}/deploy/activate-integrated-layout.sh" "${SSAS_ROOT}"
        fi
        exec sudo "${SSAS_ROOT}/deploy/activate-integrated-layout.sh" "${SSAS_ROOT}"
        ;;
    --audit-all-safety-metrics)
        exec "${SSAS_ROOT}/deploy/audit-all-safety-metrics.sh" \
            "${SSAS_ROOT}" "${2:-09d5d9e4-a14c-4c9c-a748-b3ff396f0189}"
        ;;
    --publish-sgap|--publish-tgap|--publish-drac|--publish-mdrac|--publish-br)
        metric="${command#--publish-}"
        exec "${SSAS_ROOT}/deploy/publish-${metric}.sh" \
            "${SSAS_ROOT}" \
            "${2:-09d5d9e4-a14c-4c9c-a748-b3ff396f0189}" \
            "${3:-publish}"
        ;;
    --publish-candidate-descriptions)
        exec "${SSAS_ROOT}/deploy/publish-candidate-descriptions.sh" \
            "${SSAS_ROOT}" \
            "${2:-09d5d9e4-a14c-4c9c-a748-b3ff396f0189}" \
            "${3:-publish}"
        ;;
    *)
        echo "Usage: $0 --verify|--activate|--audit-all-safety-metrics|--publish-{sgap,tgap,drac,mdrac,br,candidate-descriptions}" >&2
        exit 2
        ;;
esac
