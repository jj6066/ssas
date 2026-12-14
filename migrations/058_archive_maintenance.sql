BEGIN;

CREATE EXTENSION IF NOT EXISTS pgstattuple WITH SCHEMA public;

-- Capture the real DELETE counts, including FK cascades, before the purge
-- transaction commits. A rolled-back purge cannot leave maintenance work.
CREATE TABLE IF NOT EXISTS core.archive_maintenance (
    project_id uuid NOT NULL REFERENCES core.archived_project_deletion(project_id),
    schema_name name NOT NULL,
    table_name name NOT NULL,
    deleted_rows bigint NOT NULL CHECK (deleted_rows > 0),
    attempts integer NOT NULL DEFAULT 0,
    last_attempt_at timestamptz,
    last_failure_at timestamptz,
    last_error text,
    finished_at timestamptz,
    result jsonb,
    PRIMARY KEY (project_id, schema_name, table_name),
    CHECK ((finished_at IS NULL) = (result IS NULL))
);

CREATE INDEX IF NOT EXISTS archive_maintenance_pending_idx
    ON core.archive_maintenance(project_id) WHERE finished_at IS NULL;

COMMIT;
