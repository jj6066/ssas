-- PostgreSQL-native PPET uses calibrated video trajectories, not a SUMO kinematics run.
BEGIN;

ALTER TABLE analysis.ppet_analysis_run
    ALTER COLUMN kinematics_run_id DROP NOT NULL;

ALTER TABLE analysis.conflict_ppet_sample
    DROP CONSTRAINT IF EXISTS conflict_ppet_sample_first_speed_mps_check,
    DROP CONSTRAINT IF EXISTS conflict_ppet_sample_subsequent_speed_mps_check;
ALTER TABLE analysis.conflict_ppet_sample
    ADD CONSTRAINT conflict_ppet_sample_first_speed_mps_check
        CHECK (first_speed_mps >= 0),
    ADD CONSTRAINT conflict_ppet_sample_subsequent_speed_mps_check
        CHECK (subsequent_speed_mps >= 0);

COMMENT ON COLUMN analysis.ppet_analysis_run.kinematics_run_id IS
    'Nullable legacy provenance; video-trajectory OBB PPET stores NULL.';
COMMENT ON COLUMN analysis.conflict_ppet_result.minimum_ppet_seconds IS
    'Minimum predicted gap between the first OBB exit and subsequent OBB entry at the PET-selected contact position.';
COMMENT ON TABLE analysis.conflict_ppet_sample IS
    'Pre-encroachment OBB occupancy predictions at the PET-selected contact position.';

COMMIT;
