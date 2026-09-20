-- Document the video-only provenance used by immutable TGAP v2.
BEGIN;

COMMENT ON COLUMN analysis.tgap_analysis_run.source_sgap_analysis_run_id IS
    'Immutable longitudinal video SGAP version used as the TGAP numerator.';
COMMENT ON COLUMN analysis.tgap_analysis_run.source_ttc_analysis_run_id IS
    'Encounter/time-window provenance only; TTC values do not enter the TGAP formula.';

COMMIT;
