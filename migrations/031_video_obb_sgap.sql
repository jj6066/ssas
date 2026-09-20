-- Document the video-only SGAP provenance used by immutable SGAP v2.
BEGIN;

COMMENT ON COLUMN analysis.sgap_analysis_run.source_ttc_analysis_run_id IS
    'Encounter/time-window provenance for video OBB SGAP; TTC values do not enter the SGAP formula.';

COMMIT;
