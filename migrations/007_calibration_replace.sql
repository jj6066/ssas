BEGIN;

ALTER TABLE core.calibration_job
    DROP CONSTRAINT calibration_job_calibration_id_key;

ALTER TABLE core.calibration_job
    ADD COLUMN operation text NOT NULL DEFAULT 'new'
        CHECK (operation IN ('new', 'replace')),
    ADD COLUMN previous_calibration jsonb;

CREATE INDEX calibration_job_calibration_created_idx
    ON core.calibration_job (calibration_id, queued_at DESC);

GRANT DELETE ON core.aerialdata_dataset TO ssas_api;

COMMIT;
