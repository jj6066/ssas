-- Video-path MDRAC retains DRAC/TTC provenance but has no SGAP dependency.
BEGIN;

ALTER TABLE analysis.mdrac_analysis_run
    ALTER COLUMN source_sgap_analysis_run_id DROP NOT NULL;

COMMENT ON COLUMN analysis.mdrac_analysis_run.source_sgap_analysis_run_id IS
    'Nullable legacy provenance; video-path OBB MDRAC stores NULL.';
COMMENT ON COLUMN analysis.mdrac_analysis_run.source_drac_analysis_run_id IS
    'Immutable immediate-reaction video-path DRAC version used as MDRAC provenance.';

COMMIT;
