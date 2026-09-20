-- Versioned predicted Post-Encroachment Time at validated conflict points.
BEGIN;

CREATE TABLE IF NOT EXISTS analysis.ppet_analysis_run (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    run_id uuid NOT NULL REFERENCES core.processing_run(id) ON DELETE CASCADE,
    source_conflict_analysis_run_id uuid NOT NULL
        REFERENCES analysis.conflict_analysis_run(id) ON DELETE CASCADE,
    source_pet_analysis_run_id uuid NOT NULL
        REFERENCES analysis.pet_analysis_run(id) ON DELETE CASCADE,
    kinematics_run_id uuid NOT NULL
        REFERENCES analysis.kinematics_run(id) ON DELETE CASCADE,
    metric_version_id uuid NOT NULL REFERENCES analysis.metric_version(id),
    version integer NOT NULL CHECK (version > 0),
    status text NOT NULL DEFAULT 'running'
        CHECK (status IN ('running', 'succeeded', 'failed')),
    method text NOT NULL,
    formula text NOT NULL,
    prediction_model text NOT NULL,
    source_signature text NOT NULL,
    parameters jsonb NOT NULL DEFAULT '{}'::jsonb,
    summary jsonb NOT NULL DEFAULT '{}'::jsonb,
    error jsonb,
    started_at timestamptz NOT NULL DEFAULT now(),
    finished_at timestamptz,
    UNIQUE (run_id, version),
    UNIQUE (run_id, source_signature)
);

CREATE TABLE IF NOT EXISTS analysis.conflict_ppet_result (
    ppet_analysis_run_id uuid NOT NULL
        REFERENCES analysis.ppet_analysis_run(id) ON DELETE CASCADE,
    source_conflict_analysis_run_id uuid NOT NULL
        REFERENCES analysis.conflict_analysis_run(id) ON DELETE CASCADE,
    source_pet_analysis_run_id uuid NOT NULL
        REFERENCES analysis.pet_analysis_run(id) ON DELETE CASCADE,
    source_event_id uuid NOT NULL
        REFERENCES analysis.conflict_event(id) ON DELETE CASCADE,
    run_id uuid NOT NULL REFERENCES core.processing_run(id) ON DELETE CASCADE,
    encounter_type text,
    qa_status_snapshot text NOT NULL
        CHECK (qa_status_snapshot IN ('pending', 'approved', 'rejected', 'needs_review')),
    participant_1_vehicle_id bigint,
    participant_2_vehicle_id bigint,
    geometry_valid boolean NOT NULL,
    effective_conflict boolean NOT NULL,
    conflict_x_m double precision,
    conflict_y_m double precision,
    path_separation_m double precision,
    participant_1_observed_arrival_time_seconds double precision,
    participant_2_observed_arrival_time_seconds double precision,
    prediction_sample_count integer NOT NULL DEFAULT 0
        CHECK (prediction_sample_count >= 0),
    first_prediction_time_seconds double precision,
    last_prediction_time_seconds double precision,
    minimum_ppet_seconds double precision,
    minimum_ppet_time_seconds double precision,
    within_threshold boolean,
    overlap_at_minimum boolean,
    minimum_predicted_first_vehicle_id bigint,
    minimum_predicted_subsequent_vehicle_id bigint,
    minimum_first_remaining_distance_m double precision,
    minimum_subsequent_remaining_distance_m double precision,
    minimum_first_speed_mps double precision,
    minimum_subsequent_speed_mps double precision,
    minimum_first_predicted_arrival_time_seconds double precision,
    minimum_first_predicted_clearance_time_seconds double precision,
    minimum_subsequent_predicted_arrival_time_seconds double precision,
    applicability text NOT NULL CHECK (
        applicability IN (
            'geometry_invalid',
            'missing_participant',
            'missing_vehicle_length',
            'missing_observed_arrival',
            'insufficient_prediction',
            'predicted_occupancy_overlap',
            'computed'
        )
    ),
    quality_flags jsonb NOT NULL DEFAULT '[]'::jsonb,
    PRIMARY KEY (ppet_analysis_run_id, source_event_id),
    FOREIGN KEY (run_id, participant_1_vehicle_id)
        REFERENCES tracking.normalized_track(run_id, vehicle_id),
    FOREIGN KEY (run_id, participant_2_vehicle_id)
        REFERENCES tracking.normalized_track(run_id, vehicle_id),
    FOREIGN KEY (run_id, minimum_predicted_first_vehicle_id)
        REFERENCES tracking.normalized_track(run_id, vehicle_id),
    FOREIGN KEY (run_id, minimum_predicted_subsequent_vehicle_id)
        REFERENCES tracking.normalized_track(run_id, vehicle_id),
    CHECK (path_separation_m IS NULL OR path_separation_m >= 0),
    CHECK (minimum_ppet_seconds IS NULL OR minimum_ppet_seconds >= 0),
    CHECK (
        effective_conflict = (
            geometry_valid AND qa_status_snapshot <> 'rejected'
        )
    ),
    CHECK (
        (geometry_valid AND conflict_x_m IS NOT NULL AND conflict_y_m IS NOT NULL)
        OR (
            NOT geometry_valid
            AND conflict_x_m IS NULL
            AND conflict_y_m IS NULL
            AND minimum_ppet_seconds IS NULL
        )
    ),
    CHECK (
        (minimum_ppet_seconds IS NULL
         AND minimum_ppet_time_seconds IS NULL
         AND within_threshold IS NULL
         AND overlap_at_minimum IS NULL
         AND prediction_sample_count=0)
        OR
        (minimum_ppet_seconds IS NOT NULL
         AND minimum_ppet_time_seconds IS NOT NULL
         AND within_threshold IS NOT NULL
         AND overlap_at_minimum IS NOT NULL
         AND prediction_sample_count>0)
    ),
    CHECK (
        (applicability IN ('computed', 'predicted_occupancy_overlap'))
        = (minimum_ppet_seconds IS NOT NULL)
    ),
    CHECK (
        minimum_ppet_seconds IS NULL
        OR overlap_at_minimum=(minimum_ppet_seconds <= 1e-12)
    ),
    CHECK (
        first_prediction_time_seconds IS NULL
        OR last_prediction_time_seconds >= first_prediction_time_seconds
    )
);

CREATE TABLE IF NOT EXISTS analysis.conflict_ppet_sample (
    ppet_analysis_run_id uuid NOT NULL,
    source_event_id uuid NOT NULL,
    run_id uuid NOT NULL REFERENCES core.processing_run(id) ON DELETE CASCADE,
    frame_number bigint NOT NULL,
    time_seconds double precision NOT NULL CHECK (time_seconds >= 0),
    predicted_first_vehicle_id bigint NOT NULL,
    predicted_subsequent_vehicle_id bigint NOT NULL,
    first_remaining_distance_m double precision NOT NULL
        CHECK (first_remaining_distance_m >= 0),
    subsequent_remaining_distance_m double precision NOT NULL
        CHECK (subsequent_remaining_distance_m >= 0),
    first_speed_mps double precision NOT NULL CHECK (first_speed_mps > 0),
    subsequent_speed_mps double precision NOT NULL CHECK (subsequent_speed_mps > 0),
    first_predicted_arrival_time_seconds double precision NOT NULL,
    first_predicted_clearance_time_seconds double precision NOT NULL,
    subsequent_predicted_arrival_time_seconds double precision NOT NULL,
    predicted_reference_arrival_gap_seconds double precision NOT NULL
        CHECK (predicted_reference_arrival_gap_seconds >= 0),
    ppet_seconds double precision NOT NULL CHECK (ppet_seconds >= 0),
    within_threshold boolean NOT NULL,
    occupancy_overlap boolean NOT NULL,
    quality_flags jsonb NOT NULL DEFAULT '[]'::jsonb,
    PRIMARY KEY (ppet_analysis_run_id, source_event_id, frame_number),
    FOREIGN KEY (ppet_analysis_run_id, source_event_id)
        REFERENCES analysis.conflict_ppet_result(
            ppet_analysis_run_id, source_event_id
        ) ON DELETE CASCADE,
    FOREIGN KEY (run_id, predicted_first_vehicle_id)
        REFERENCES tracking.normalized_track(run_id, vehicle_id),
    FOREIGN KEY (run_id, predicted_subsequent_vehicle_id)
        REFERENCES tracking.normalized_track(run_id, vehicle_id),
    CHECK (predicted_first_vehicle_id <> predicted_subsequent_vehicle_id),
    CHECK (
        first_predicted_clearance_time_seconds
            >= first_predicted_arrival_time_seconds
    ),
    CHECK (
        subsequent_predicted_arrival_time_seconds
            >= first_predicted_arrival_time_seconds
    ),
    CHECK (
        abs(
            ppet_seconds - GREATEST(
                0::double precision,
                subsequent_predicted_arrival_time_seconds
                    - first_predicted_clearance_time_seconds
            )
        ) <= 1e-8
    ),
    CHECK (
        occupancy_overlap = (
            subsequent_predicted_arrival_time_seconds
                <= first_predicted_clearance_time_seconds + 1e-12
        )
    )
);

CREATE INDEX IF NOT EXISTS ppet_analysis_run_latest_idx
    ON analysis.ppet_analysis_run (run_id, status, version DESC);
CREATE INDEX IF NOT EXISTS conflict_ppet_result_effective_idx
    ON analysis.conflict_ppet_result (ppet_analysis_run_id, minimum_ppet_seconds)
    WHERE effective_conflict AND minimum_ppet_seconds IS NOT NULL;
CREATE INDEX IF NOT EXISTS conflict_ppet_result_source_event_idx
    ON analysis.conflict_ppet_result (source_event_id, ppet_analysis_run_id);
CREATE INDEX IF NOT EXISTS conflict_ppet_sample_time_idx
    ON analysis.conflict_ppet_sample
        (ppet_analysis_run_id, source_event_id, time_seconds);

COMMENT ON TABLE analysis.ppet_analysis_run IS
    'Immutable PPET analysis version derived from immutable conflict and PET geometry snapshots.';
COMMENT ON TABLE analysis.conflict_ppet_result IS
    'Event-level minimum PPET or explicit non-applicability outcome for each source TTC candidate.';
COMMENT ON TABLE analysis.conflict_ppet_sample IS
    'Pre-encroachment PPET prediction series using current speed and realized observed-path distance to the validated conflict point.';
COMMENT ON COLUMN analysis.conflict_ppet_result.minimum_ppet_seconds IS
    'Minimum predicted time from first vehicle rear clearance to subsequent vehicle front-reference arrival; zero denotes predicted occupancy overlap.';

GRANT SELECT ON
    analysis.ppet_analysis_run,
    analysis.conflict_ppet_result,
    analysis.conflict_ppet_sample
TO ssas_api;

COMMIT;
