-- FHWA trajectory-path OBB TTC, independent of SUMO, lanes and leaders.
BEGIN;

ALTER TABLE analysis.ttc_analysis_run
    ALTER COLUMN sumo_run_id DROP NOT NULL,
    ALTER COLUMN kinematics_run_id DROP NOT NULL;

ALTER TABLE analysis.conflict_analysis_run
    ALTER COLUMN sumo_run_id DROP NOT NULL,
    ALTER COLUMN kinematics_run_id DROP NOT NULL;

ALTER TABLE analysis.ttc_analysis_run
    ADD COLUMN IF NOT EXISTS supersedes_id uuid
        REFERENCES analysis.ttc_analysis_run(id);

ALTER TABLE analysis.conflict_analysis_run
    ADD COLUMN IF NOT EXISTS supersedes_id uuid
        REFERENCES analysis.conflict_analysis_run(id);

CREATE TABLE IF NOT EXISTS analysis.fhwa_ttc_sample (
    ttc_analysis_run_id uuid NOT NULL
        REFERENCES analysis.ttc_analysis_run(id) ON DELETE CASCADE,
    run_id uuid NOT NULL REFERENCES core.processing_run(id) ON DELETE CASCADE,
    vehicle_1_id bigint NOT NULL,
    vehicle_2_id bigint NOT NULL,
    frame_number bigint NOT NULL CHECK (frame_number >= 0),
    observation_time_seconds double precision NOT NULL CHECK (observation_time_seconds >= 0),
    ttc_seconds double precision NOT NULL CHECK (ttc_seconds > 0),
    predicted_collision_time_seconds double precision NOT NULL,
    predicted_collision_x_m double precision NOT NULL,
    predicted_collision_y_m double precision NOT NULL,
    vehicle_1_observation_x_m double precision NOT NULL,
    vehicle_1_observation_y_m double precision NOT NULL,
    vehicle_1_speed_mps double precision NOT NULL CHECK (vehicle_1_speed_mps >= 0),
    vehicle_1_heading_rad double precision NOT NULL,
    vehicle_1_class_id integer NOT NULL,
    vehicle_1_length_m double precision NOT NULL CHECK (vehicle_1_length_m > 0),
    vehicle_1_width_m double precision NOT NULL CHECK (vehicle_1_width_m > 0),
    vehicle_2_observation_x_m double precision NOT NULL,
    vehicle_2_observation_y_m double precision NOT NULL,
    vehicle_2_speed_mps double precision NOT NULL CHECK (vehicle_2_speed_mps >= 0),
    vehicle_2_heading_rad double precision NOT NULL,
    vehicle_2_class_id integer NOT NULL,
    vehicle_2_length_m double precision NOT NULL CHECK (vehicle_2_length_m > 0),
    vehicle_2_width_m double precision NOT NULL CHECK (vehicle_2_width_m > 0),
    vehicle_1_collision_x_m double precision NOT NULL,
    vehicle_1_collision_y_m double precision NOT NULL,
    vehicle_1_collision_heading_rad double precision NOT NULL,
    vehicle_2_collision_x_m double precision NOT NULL,
    vehicle_2_collision_y_m double precision NOT NULL,
    vehicle_2_collision_heading_rad double precision NOT NULL,
    encounter_type text NOT NULL,
    applicability text NOT NULL DEFAULT 'computed'
        CHECK (applicability = 'computed'),
    quality_flags jsonb NOT NULL DEFAULT '[]'::jsonb,
    PRIMARY KEY (ttc_analysis_run_id,vehicle_1_id,vehicle_2_id,frame_number),
    FOREIGN KEY (run_id,vehicle_1_id,frame_number)
        REFERENCES tracking.normalized_track_sample(run_id,vehicle_id,frame_number),
    FOREIGN KEY (run_id,vehicle_2_id,frame_number)
        REFERENCES tracking.normalized_track_sample(run_id,vehicle_id,frame_number),
    CHECK (vehicle_1_id < vehicle_2_id),
    CHECK (predicted_collision_time_seconds >= observation_time_seconds)
);

CREATE INDEX IF NOT EXISTS fhwa_ttc_sample_time_idx
    ON analysis.fhwa_ttc_sample
        (ttc_analysis_run_id,observation_time_seconds,vehicle_1_id,vehicle_2_id);
CREATE INDEX IF NOT EXISTS fhwa_ttc_sample_value_idx
    ON analysis.fhwa_ttc_sample (ttc_analysis_run_id,ttc_seconds);

COMMENT ON TABLE analysis.fhwa_ttc_sample IS
    'Per-frame FHWA trajectory-path OBB TTC for symmetric vehicle pairs; contains no SUMO lane or leader fields.';
COMMENT ON COLUMN analysis.fhwa_ttc_sample.predicted_collision_x_m IS
    'Predicted first OBB-contact position in native calibrated aerial metric coordinates.';
COMMENT ON COLUMN analysis.ttc_analysis_run.sumo_run_id IS
    'Nullable legacy provenance only; FHWA trajectory TTC must store NULL.';
COMMENT ON COLUMN analysis.conflict_analysis_run.sumo_run_id IS
    'Nullable legacy provenance only; FHWA trajectory conflict analysis must store NULL.';

GRANT SELECT ON analysis.fhwa_ttc_sample TO ssas_api;

COMMIT;
