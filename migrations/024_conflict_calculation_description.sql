-- Deterministic, calculation-time Traditional Chinese explanation per candidate event.
BEGIN;

ALTER TABLE analysis.conflict_event
    ADD COLUMN IF NOT EXISTS calculation_description text;

COMMENT ON COLUMN analysis.conflict_event.calculation_description IS
    'Short multiline zh-TW explanation generated from the versioned metric inputs, geometry result, quality flags, and current QA decision. It never changes the stored metric values.';

GRANT SELECT ON analysis.conflict_event TO ssas_api;

COMMIT;
