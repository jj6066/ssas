-- SSAS services connect to PostgreSQL as postgres.  Keep the application
-- login role free of direct database object grants; do not change PUBLIC ACLs.
BEGIN;

REVOKE ALL PRIVILEGES ON DATABASE ssas FROM ssas_api;
REVOKE ALL PRIVILEGES ON SCHEMA analysis, audit, core, iam, public, review, storage, tracking
    FROM ssas_api;

REVOKE ALL PRIVILEGES ON ALL TABLES IN SCHEMA analysis, audit, core, iam, public, review, storage, tracking
    FROM ssas_api;
REVOKE ALL PRIVILEGES ON ALL SEQUENCES IN SCHEMA analysis, audit, core, iam, public, review, storage, tracking
    FROM ssas_api;
REVOKE ALL PRIVILEGES ON ALL FUNCTIONS IN SCHEMA analysis, audit, core, iam, public, review, storage, tracking
    FROM ssas_api;

-- Table-level REVOKE does not remove column-level grants.
REVOKE UPDATE (qa_status)
    ON TABLE analysis.conflict_event FROM ssas_api;
REVOKE UPDATE (error_summary, finished_at, status, summary)
    ON TABLE analysis.conflict_zone_run FROM ssas_api;
REVOKE UPDATE (attempt, error_summary, finished_at, heartbeat_at, lease_expires_at,
               max_attempts, parameters, queued_at, result_summary, started_at,
               status, updated_at, worker_id)
    ON TABLE core.analysis_job FROM ssas_api;
REVOKE UPDATE (analysis_job_id, attempt, error_summary, finished_at, heartbeat_at,
               lease_expires_at, output_artifact_id, run_id, started_at, status,
               updated_at, worker_id)
    ON TABLE core.calibration_job FROM ssas_api;
REVOKE UPDATE (aerial_grid_height, aerial_grid_width, etag, geographic_control_points,
               grid_meters, homography_matrix, image_control_points, lb_image_x,
               lb_image_y, lbe_latitude, lbe_longitude, lt_image_x, lt_image_y,
               lte_latitude, lte_longitude, rb_image_x, rb_image_y, rbe_latitude,
               rbe_longitude, rt_image_x, rt_image_y, rte_latitude, rte_longitude,
               status, updated_at, validated_at, warnings)
    ON TABLE core.calibration_version FROM ssas_api;
REVOKE UPDATE (error_summary, finished_at, parameters, status)
    ON TABLE core.processing_run FROM ssas_api;
REVOKE UPDATE (analysis_stale, calibration_id, current_run_id, pending_run_id,
               status, updated_at)
    ON TABLE core.project FROM ssas_api;
REVOKE UPDATE (status)
    ON TABLE core.video_time_basis FROM ssas_api;
REVOKE UPDATE (available, checksum_sha256, metadata, mime_type, project_id,
               relative_path, run_id, size_bytes, updated_at)
    ON TABLE storage.artifact FROM ssas_api;
REVOKE UPDATE (error_summary, finished_at, status, summary)
    ON TABLE tracking.physical_kinematics_run FROM ssas_api;
REVOKE UPDATE (error_summary, finished_at, status, summary)
    ON TABLE tracking.physical_track_run FROM ssas_api;

COMMIT;
