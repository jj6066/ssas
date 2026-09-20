-- Versioned PET calculated at observed, geometry-validated conflict points.
BEGIN;

CREATE TABLE IF NOT EXISTS analysis.pet_analysis_run (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    run_id uuid NOT NULL REFERENCES core.processing_run(id) ON DELETE CASCADE,
    source_conflict_analysis_run_id uuid NOT NULL
        REFERENCES analysis.conflict_analysis_run(id) ON DELETE CASCADE,
    kinematics_run_id uuid NOT NULL
        REFERENCES analysis.kinematics_run(id) ON DELETE CASCADE,
    metric_version_id uuid NOT NULL REFERENCES analysis.metric_version(id),
    version integer NOT NULL CHECK (version > 0),
    status text NOT NULL DEFAULT 'running'
        CHECK (status IN ('running', 'succeeded', 'failed')),
    method text NOT NULL,
    formula text NOT NULL,
    source_signature text NOT NULL,
    parameters jsonb NOT NULL DEFAULT '{}'::jsonb,
    summary jsonb NOT NULL DEFAULT '{}'::jsonb,
    error jsonb,
    started_at timestamptz NOT NULL DEFAULT now(),
    finished_at timestamptz,
    UNIQUE (run_id, version),
    UNIQUE (run_id, source_signature)
);

CREATE TABLE IF NOT EXISTS analysis.conflict_pet_result (
    pet_analysis_run_id uuid NOT NULL
        REFERENCES analysis.pet_analysis_run(id) ON DELETE CASCADE,
    source_conflict_analysis_run_id uuid NOT NULL
        REFERENCES analysis.conflict_analysis_run(id) ON DELETE CASCADE,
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
    encroaching_vehicle_id bigint,
    subsequent_vehicle_id bigint,
    encroaching_vehicle_length_m double precision,
    encroaching_arrival_time_seconds double precision,
    subsequent_arrival_time_seconds double precision,
    encroaching_departure_time_seconds double precision,
    reference_arrival_gap_seconds double precision,
    pet_seconds double precision,
    within_threshold boolean,
    applicability text NOT NULL CHECK (
        applicability IN (
            'geometry_invalid',
            'missing_participant',
            'missing_vehicle_length',
            'insufficient_trajectory',
            'overlapping_occupancy',
            'computed'
        )
    ),
    quality_flags jsonb NOT NULL DEFAULT '[]'::jsonb,
    PRIMARY KEY (pet_analysis_run_id, source_event_id),
    FOREIGN KEY (run_id, participant_1_vehicle_id)
        REFERENCES tracking.normalized_track(run_id, vehicle_id),
    FOREIGN KEY (run_id, participant_2_vehicle_id)
        REFERENCES tracking.normalized_track(run_id, vehicle_id),
    FOREIGN KEY (run_id, encroaching_vehicle_id)
        REFERENCES tracking.normalized_track(run_id, vehicle_id),
    FOREIGN KEY (run_id, subsequent_vehicle_id)
        REFERENCES tracking.normalized_track(run_id, vehicle_id),
    CHECK (path_separation_m IS NULL OR path_separation_m >= 0),
    CHECK (encroaching_vehicle_length_m IS NULL OR encroaching_vehicle_length_m > 0),
    CHECK (reference_arrival_gap_seconds IS NULL OR reference_arrival_gap_seconds >= 0),
    CHECK (pet_seconds IS NULL OR pet_seconds >= 0),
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
            AND pet_seconds IS NULL
        )
    ),
    CHECK (
        (pet_seconds IS NULL AND within_threshold IS NULL)
        OR (pet_seconds IS NOT NULL AND within_threshold IS NOT NULL)
    ),
    CHECK (
        (applicability IN ('computed', 'overlapping_occupancy'))
        = (pet_seconds IS NOT NULL)
    )
);

CREATE INDEX IF NOT EXISTS pet_analysis_run_latest_idx
    ON analysis.pet_analysis_run (run_id, status, version DESC);
CREATE INDEX IF NOT EXISTS conflict_pet_result_effective_idx
    ON analysis.conflict_pet_result (pet_analysis_run_id, pet_seconds)
    WHERE effective_conflict AND pet_seconds IS NOT NULL;
CREATE INDEX IF NOT EXISTS conflict_pet_result_source_event_idx
    ON analysis.conflict_pet_result (source_event_id, pet_analysis_run_id);

COMMENT ON TABLE analysis.pet_analysis_run IS
    'Immutable PET analysis version derived from one immutable conflict-analysis snapshot.';
COMMENT ON TABLE analysis.conflict_pet_result IS
    'One auditable PET result or explicit non-applicability outcome per TTC candidate event.';
COMMENT ON COLUMN analysis.conflict_pet_result.pet_seconds IS
    'Time from first vehicle rear-clearance to subsequent vehicle front-reference arrival at the validated conflict point; zero denotes occupancy overlap.';
COMMENT ON COLUMN analysis.conflict_pet_result.effective_conflict IS
    'True only when source geometry is valid and the source event QA snapshot is not rejected.';

GRANT SELECT ON analysis.pet_analysis_run, analysis.conflict_pet_result
TO ssas_api;

COMMIT;
