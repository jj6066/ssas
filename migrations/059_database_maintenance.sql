BEGIN;

-- Durable administrator requests. Progress and results outlive the browser
-- session, the worker, and any individual project.
CREATE TABLE IF NOT EXISTS core.database_maintenance_job (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    requested_by uuid NOT NULL REFERENCES iam.app_user(id),
    operation text NOT NULL CHECK (operation IN ('check','reindex','vacuum_full')),
    status text NOT NULL DEFAULT 'queued'
        CHECK (status IN ('queued','running','succeeded','failed')),
    requested_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    started_at timestamptz,
    finished_at timestamptz,
    total_tables integer NOT NULL DEFAULT 0,
    current_table text,
    current_index text,
    results jsonb NOT NULL DEFAULT '[]'::jsonb CHECK (jsonb_typeof(results)='array'),
    error_code text,
    error text
);
CREATE UNIQUE INDEX IF NOT EXISTS database_maintenance_one_active
    ON core.database_maintenance_job ((true)) WHERE status IN ('queued','running');

COMMIT;
