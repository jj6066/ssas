BEGIN;

-- Intentionally independent of project, run and site lifetime. A committed
-- files_pending row is the durable hand-off from PostgreSQL to the filesystem.
CREATE TABLE IF NOT EXISTS core.archived_project_deletion (
    project_id uuid PRIMARY KEY,
    project_name text NOT NULL,
    site_name text NOT NULL,
    archived_at timestamptz NOT NULL,
    started_by uuid NOT NULL,
    started_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    updated_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    status text NOT NULL CHECK (status IN ('files_pending','deleted')),
    manifest jsonb,
    last_error text,
    CHECK ((status='files_pending' AND manifest IS NOT NULL)
        OR (status='deleted' AND manifest IS NULL AND last_error IS NULL))
);

COMMIT;
