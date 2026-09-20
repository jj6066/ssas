-- Permit immutable video-only BR provenance and correct metric source metadata.
BEGIN;

ALTER TABLE analysis.br_analysis_run
    ALTER COLUMN source_kinematics_run_id DROP NOT NULL,
    ALTER COLUMN source_sumo_run_id DROP NOT NULL;

COMMENT ON COLUMN analysis.br_analysis_run.source_kinematics_run_id IS
    'Nullable legacy provenance; video BR reads the versioned normalized trajectory export directly.';
COMMENT ON COLUMN analysis.br_analysis_run.source_sumo_run_id IS
    'Nullable legacy provenance; video BR stores NULL and has no SUMO dependency.';
COMMENT ON COLUMN analysis.br_analysis_run.source_ttc_analysis_run_id IS
    'Encounter/time-window provenance only; TTC values do not enter the BR formula.';

UPDATE analysis.metric_definition
SET source_system='multiple'
WHERE code IN ('SGAP','TGAP','BR') AND source_system='sumo';

COMMIT;
