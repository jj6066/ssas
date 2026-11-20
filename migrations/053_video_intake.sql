-- Durable post-upload validation/OCR; no Project exists before decode succeeds.
BEGIN;
CREATE TABLE IF NOT EXISTS core.video_intake (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    site_id uuid NOT NULL REFERENCES core.site(id) ON DELETE CASCADE,
    artifact_id uuid NOT NULL UNIQUE REFERENCES storage.artifact(id) ON DELETE CASCADE,
    video_asset_id uuid UNIQUE REFERENCES core.video_asset(id) ON DELETE CASCADE,
    created_by uuid NOT NULL REFERENCES iam.app_user(id),
    status text NOT NULL CHECK (status IN
        ('validating','invalid','recognizing_time','input_required','time_confirmed','failed')),
    reference_id uuid NOT NULL DEFAULT gen_random_uuid(),
    metadata jsonb NOT NULL DEFAULT '{}'::jsonb,
    error jsonb,
    analysis_job_id uuid REFERENCES core.analysis_job(id) ON DELETE SET NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS video_intake_pending_idx ON core.video_intake(created_at)
    WHERE status IN ('validating','recognizing_time','time_confirmed');
COMMENT ON TABLE core.video_intake IS
    'Upload receipt and durable validation/OCR state. Worker session advisory lock protects recovery; invalid uploads have no video asset or Project.';
COMMIT;
