-- Allow the local SSAS API to persist reversible, audited manual conflict QA.
BEGIN;

CREATE INDEX IF NOT EXISTS review_conflict_history_idx
    ON review.review_task (object_id, created_at DESC)
    WHERE object_type='conflict';

GRANT USAGE ON SCHEMA review TO ssas_api;
GRANT SELECT, INSERT, UPDATE ON review.review_task, review.review_decision
TO ssas_api;
GRANT UPDATE (qa_status) ON analysis.conflict_event TO ssas_api;
GRANT USAGE ON SCHEMA audit TO ssas_api;
GRANT INSERT ON audit.audit_event TO ssas_api;
GRANT USAGE, SELECT ON SEQUENCE audit.audit_event_id_seq TO ssas_api;

COMMENT ON INDEX review.review_conflict_history_idx IS
    'Supports newest-first manual QA history for one conflict event.';

COMMIT;
