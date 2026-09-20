-- Per-event, per-metric explanations and PostgreSQL-native FHWA PET.
BEGIN;

ALTER TABLE analysis.conflict_metric_value
    ADD COLUMN IF NOT EXISTS calculation_description varchar(100),
    ADD COLUMN IF NOT EXISTS calculation_inputs jsonb NOT NULL DEFAULT '{}'::jsonb;

ALTER TABLE analysis.conflict_pet_result
    ADD COLUMN IF NOT EXISTS calculation_description varchar(100),
    ADD COLUMN IF NOT EXISTS calculation_inputs jsonb NOT NULL DEFAULT '{}'::jsonb;

ALTER TABLE analysis.conflict_ppet_result
    ADD COLUMN IF NOT EXISTS calculation_description varchar(100),
    ADD COLUMN IF NOT EXISTS calculation_inputs jsonb NOT NULL DEFAULT '{}'::jsonb;

ALTER TABLE analysis.pet_analysis_run
    ALTER COLUMN kinematics_run_id DROP NOT NULL;

COMMENT ON COLUMN analysis.conflict_metric_value.calculation_description IS
    'At most 100 characters explaining this metric calculation for this event; never combines other metrics.';
COMMENT ON COLUMN analysis.conflict_metric_value.calculation_inputs IS
    'Versioned machine-readable inputs supporting the metric-specific description.';
COMMENT ON COLUMN analysis.conflict_pet_result.calculation_description IS
    'At most 100 characters explaining this event PET calculation only.';
COMMENT ON COLUMN analysis.conflict_pet_result.calculation_inputs IS
    'Versioned machine-readable inputs supporting the PET description.';
COMMENT ON COLUMN analysis.conflict_ppet_result.calculation_description IS
    'At most 100 characters explaining this event PPET calculation only.';
COMMENT ON COLUMN analysis.pet_analysis_run.kinematics_run_id IS
    'Nullable legacy provenance; FHWA video-trajectory OBB PET stores NULL.';

GRANT SELECT ON analysis.conflict_metric_value,
                analysis.conflict_pet_result,
                analysis.conflict_ppet_result
TO ssas_api;

COMMIT;
