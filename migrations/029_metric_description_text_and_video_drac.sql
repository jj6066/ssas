-- Metric descriptions are application-templated text; video-path DRAC has no SGAP run.
BEGIN;

ALTER TABLE analysis.conflict_metric_value
    ALTER COLUMN calculation_description TYPE text;
ALTER TABLE analysis.conflict_pet_result
    ALTER COLUMN calculation_description TYPE text;
ALTER TABLE analysis.conflict_ppet_result
    ALTER COLUMN calculation_description TYPE text;

ALTER TABLE analysis.drac_analysis_run
    ALTER COLUMN source_sgap_analysis_run_id DROP NOT NULL;

COMMENT ON COLUMN analysis.conflict_metric_value.calculation_description IS
    'Metric-specific fixed-template explanation; application code controls presentation length.';
COMMENT ON COLUMN analysis.conflict_pet_result.calculation_description IS
    'PET-only fixed-template explanation; application code controls presentation length.';
COMMENT ON COLUMN analysis.conflict_ppet_result.calculation_description IS
    'PPET-only fixed-template explanation; application code controls presentation length.';
COMMENT ON COLUMN analysis.drac_analysis_run.source_sgap_analysis_run_id IS
    'Nullable legacy provenance; video-path OBB DRAC stores NULL.';

COMMIT;
