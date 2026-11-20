BEGIN;
ALTER TABLE iam.app_user ADD COLUMN IF NOT EXISTS is_system_admin boolean NOT NULL DEFAULT false;
CREATE TABLE IF NOT EXISTS core.system_resource_settings (
    singleton boolean PRIMARY KEY DEFAULT true CHECK(singleton),
    concurrency_limit integer NOT NULL CHECK(concurrency_limit >= 1),
    time_acquisition_mode text NOT NULL CHECK(time_acquisition_mode IN ('ocr_only','ocr_with_manual_fallback')),
    updated_by uuid REFERENCES iam.app_user(id),
    updated_at timestamptz NOT NULL DEFAULT now()
);
-- Preserve the pre-migration sequential dispatcher and manual fallback behavior.
INSERT INTO core.system_resource_settings(singleton,concurrency_limit,time_acquisition_mode)
VALUES (true,1,'ocr_with_manual_fallback') ON CONFLICT DO NOTHING;
ALTER TABLE core.video_intake ADD COLUMN IF NOT EXISTS time_acquisition_mode text
    NOT NULL DEFAULT 'ocr_with_manual_fallback'
    CHECK(time_acquisition_mode IN ('ocr_only','ocr_with_manual_fallback'));
ALTER TABLE core.video_intake DROP CONSTRAINT IF EXISTS video_intake_status_check;
ALTER TABLE core.video_intake ADD CONSTRAINT video_intake_status_check CHECK(status IN
    ('validating','invalid','recognizing_time','input_required','time_confirmed','failed','time_recognition_failed'));
CREATE TABLE IF NOT EXISTS core.job_execution (
    kind text NOT NULL CHECK(kind IN ('intake','analysis','calibration')),
    job_id uuid NOT NULL,
    backend_pid integer NOT NULL,
    backend_start timestamptz NOT NULL,
    started_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY(kind,job_id)
);
CREATE OR REPLACE VIEW core.active_job_execution AS
SELECT e.* FROM core.job_execution e JOIN pg_stat_activity a
 ON a.pid=e.backend_pid AND a.backend_start=e.backend_start
 AND a.datid=(SELECT oid FROM pg_database WHERE datname=current_database());
COMMIT;
