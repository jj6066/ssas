-- Durable full-analysis jobs created after a project video upload.
BEGIN;

CREATE TABLE IF NOT EXISTS core.analysis_job (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    run_id uuid NOT NULL UNIQUE
        REFERENCES core.processing_run(id) ON DELETE CASCADE,
    source_video_artifact_id uuid NOT NULL
        REFERENCES storage.artifact(id),
    status text NOT NULL DEFAULT 'queued' CHECK (
        status IN ('queued', 'running', 'succeeded', 'failed', 'cancelled')
    ),
    attempt integer NOT NULL DEFAULT 0 CHECK (attempt >= 0),
    max_attempts integer NOT NULL DEFAULT 3 CHECK (max_attempts > 0),
    worker_id text,
    lease_expires_at timestamptz,
    heartbeat_at timestamptz,
    parameters jsonb NOT NULL DEFAULT '{}'::jsonb,
    result_summary jsonb NOT NULL DEFAULT '{}'::jsonb,
    error_summary text,
    queued_at timestamptz NOT NULL DEFAULT now(),
    started_at timestamptz,
    finished_at timestamptz,
    updated_at timestamptz NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS analysis_job_claim_idx
    ON core.analysis_job (status, queued_at)
    WHERE status IN ('queued', 'running');

COMMENT ON TABLE core.analysis_job IS
    'Durable queue and lease state for the complete post-upload analysis pipeline.';
COMMENT ON COLUMN core.analysis_job.lease_expires_at IS
    'A running job can be reclaimed after this time so a host or worker restart does not lose it.';

GRANT SELECT, INSERT ON
    core.project,
    core.video_asset,
    core.processing_run,
    core.analysis_job
TO ssas_api;

GRANT SELECT ON core.run_stage TO ssas_api;
GRANT SELECT ON core.aerialdata_dataset TO ssas_api;

GRANT UPDATE (project_id, run_id, metadata) ON storage.artifact TO ssas_api;

COMMIT;
