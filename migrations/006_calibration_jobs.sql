BEGIN;

CREATE TABLE core.calibration_job (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    site_id uuid NOT NULL REFERENCES core.site(id) ON DELETE CASCADE,
    camera_id uuid NOT NULL REFERENCES core.camera(id) ON DELETE CASCADE,
    calibration_id uuid NOT NULL UNIQUE REFERENCES core.calibration_version(id) ON DELETE CASCADE,
    reference_video_artifact_id uuid NOT NULL REFERENCES storage.artifact(id),
    output_artifact_id uuid REFERENCES storage.artifact(id),
    status text NOT NULL DEFAULT 'queued'
        CHECK (status IN ('queued', 'processing', 'completed', 'failed', 'cancelled')),
    error_summary text,
    created_by uuid REFERENCES iam.app_user(id),
    queued_at timestamptz NOT NULL DEFAULT now(),
    started_at timestamptz,
    finished_at timestamptz,
    updated_at timestamptz NOT NULL DEFAULT now()
);

CREATE INDEX calibration_job_status_queued_idx
    ON core.calibration_job (status, queued_at);
CREATE INDEX calibration_job_site_created_idx
    ON core.calibration_job (site_id, queued_at DESC);

GRANT SELECT, INSERT, UPDATE ON core.calibration_version TO ssas_api;
GRANT SELECT, UPDATE ON core.camera TO ssas_api;
GRANT SELECT, INSERT, UPDATE ON core.calibration_job TO ssas_api;
GRANT SELECT, INSERT, UPDATE ON core.aerialdata_dataset TO ssas_api;
GRANT SELECT, INSERT, DELETE ON core.aerialdata TO ssas_api;
GRANT SELECT, INSERT, UPDATE ON storage.artifact TO ssas_api;

COMMIT;
