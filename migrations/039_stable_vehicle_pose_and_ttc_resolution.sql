-- Stable safety pose and explicit TTC solver/reporting resolution.
BEGIN;

ALTER TABLE tracking.physical_kinematics_sample
    ADD COLUMN IF NOT EXISTS safety_heading_rad double precision,
    ADD COLUMN IF NOT EXISTS pose_quality_flags jsonb NOT NULL DEFAULT '[]'::jsonb;

ALTER TABLE analysis.fhwa_ttc_sample
    ADD COLUMN IF NOT EXISTS solver_ttc_seconds double precision,
    ADD COLUMN IF NOT EXISTS ttc_resolution_seconds double precision,
    ADD COLUMN IF NOT EXISTS ttc_interval_censored boolean NOT NULL DEFAULT false;

UPDATE analysis.fhwa_ttc_sample
SET solver_ttc_seconds=ttc_seconds,
    ttc_resolution_seconds=COALESCE(ttc_resolution_seconds,0.001)
WHERE solver_ttc_seconds IS NULL OR ttc_resolution_seconds IS NULL;

ALTER TABLE analysis.fhwa_ttc_sample
    ALTER COLUMN solver_ttc_seconds SET NOT NULL,
    ALTER COLUMN ttc_resolution_seconds SET NOT NULL;

ALTER TABLE analysis.fhwa_ttc_sample
    DROP CONSTRAINT IF EXISTS fhwa_ttc_sample_solver_positive_ck,
    ADD CONSTRAINT fhwa_ttc_sample_solver_positive_ck CHECK (solver_ttc_seconds > 0),
    DROP CONSTRAINT IF EXISTS fhwa_ttc_sample_resolution_positive_ck,
    ADD CONSTRAINT fhwa_ttc_sample_resolution_positive_ck CHECK (ttc_resolution_seconds > 0),
    DROP CONSTRAINT IF EXISTS fhwa_ttc_sample_censor_consistency_ck,
    ADD CONSTRAINT fhwa_ttc_sample_censor_consistency_ck CHECK (
        (ttc_interval_censored AND solver_ttc_seconds < ttc_resolution_seconds
            AND ttc_seconds=ttc_resolution_seconds)
        OR
        (NOT ttc_interval_censored AND solver_ttc_seconds=ttc_seconds)
    );

COMMENT ON COLUMN tracking.physical_kinematics_sample.safety_heading_rad IS
    'Continuous body heading used by safety OBB analysis; stopped jitter is inherited and yaw is physically bounded.';
COMMENT ON COLUMN tracking.physical_kinematics_sample.pose_quality_flags IS
    'Quality conditions from canonical bottom-center to vehicle-pose derivation.';
COMMENT ON COLUMN tracking.physical_kinematics_sample.center_x_m IS
    'Canonical vehicle-centre X derived per sample from bottom center, stable body heading, and half vehicle length.';
COMMENT ON COLUMN tracking.physical_kinematics_sample.center_y_m IS
    'Canonical vehicle-centre Y derived per sample from bottom center, stable body heading, and half vehicle length.';
COMMENT ON COLUMN analysis.fhwa_ttc_sample.solver_ttc_seconds IS
    'Continuous collision-search estimate before observation-resolution censoring.';
COMMENT ON COLUMN analysis.fhwa_ttc_sample.ttc_seconds IS
    'Published TTC; values below observation resolution are reported at the resolution bound, not as false millisecond precision.';
COMMENT ON COLUMN analysis.fhwa_ttc_sample.ttc_interval_censored IS
    'True when solver TTC is below the observation resolution and published TTC is an upper bound.';

COMMIT;
