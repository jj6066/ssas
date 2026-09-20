-- Versioned road-section TTC calculated from physical bumper clearance.
BEGIN;

CREATE TABLE IF NOT EXISTS analysis.ttc_analysis_run (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    run_id uuid NOT NULL REFERENCES core.processing_run(id) ON DELETE CASCADE,
    sumo_run_id uuid NOT NULL REFERENCES analysis.sumo_run(id) ON DELETE CASCADE,
    kinematics_run_id uuid NOT NULL REFERENCES analysis.kinematics_run(id) ON DELETE CASCADE,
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
    UNIQUE (run_id, version)
);

CREATE TABLE IF NOT EXISTS analysis.road_section_ttc_sample (
    ttc_analysis_run_id uuid NOT NULL
        REFERENCES analysis.ttc_analysis_run(id) ON DELETE CASCADE,
    run_id uuid NOT NULL,
    vehicle_id bigint NOT NULL,
    leader_vehicle_id bigint NOT NULL,
    frame_number bigint NOT NULL,
    time_seconds double precision NOT NULL CHECK (time_seconds >= 0),
    lane_id text NOT NULL,
    ego_front_position_m double precision,
    leader_front_position_m double precision,
    leader_length_m double precision,
    source_residual_gap_m double precision,
    physical_gap_m double precision,
    ego_speed_mps double precision,
    leader_speed_mps double precision,
    closing_speed_mps double precision,
    ttc_seconds double precision,
    applicability text NOT NULL CHECK (
        applicability IN ('computed', 'not_closing', 'nonpositive_gap', 'missing_input')
    ),
    quality_flags jsonb NOT NULL DEFAULT '[]'::jsonb,
    PRIMARY KEY (ttc_analysis_run_id, vehicle_id, frame_number),
    FOREIGN KEY (run_id, vehicle_id, frame_number)
        REFERENCES tracking.normalized_track_sample(run_id, vehicle_id, frame_number)
        ON DELETE CASCADE,
    FOREIGN KEY (run_id, leader_vehicle_id)
        REFERENCES tracking.normalized_track(run_id, vehicle_id),
    CHECK (leader_length_m IS NULL OR leader_length_m > 0),
    CHECK (ttc_seconds IS NULL OR ttc_seconds >= 0),
    CHECK (
        (applicability = 'computed' AND ttc_seconds IS NOT NULL)
        OR (applicability <> 'computed' AND ttc_seconds IS NULL)
    )
);

CREATE INDEX IF NOT EXISTS ttc_analysis_run_latest_idx
    ON analysis.ttc_analysis_run (run_id, status, version DESC);
CREATE INDEX IF NOT EXISTS road_section_ttc_run_time_idx
    ON analysis.road_section_ttc_sample
        (ttc_analysis_run_id, time_seconds, vehicle_id);
CREATE INDEX IF NOT EXISTS road_section_ttc_candidate_idx
    ON analysis.road_section_ttc_sample (ttc_analysis_run_id, ttc_seconds)
    WHERE ttc_seconds IS NOT NULL;

COMMENT ON TABLE analysis.ttc_analysis_run IS
    'Immutable version of TTC calculated from observed trajectories mapped to SUMO lanes.';
COMMENT ON TABLE analysis.road_section_ttc_sample IS
    'Per-frame TTC input and result; physical_gap_m is leader rear minus ego front and never subtracts SUMO minGap.';
COMMENT ON COLUMN analysis.road_section_ttc_sample.source_residual_gap_m IS
    'Legacy SUMO residual gap retained only for formula audit; it is not used by the TTC calculation.';
COMMENT ON COLUMN analysis.road_section_ttc_sample.physical_gap_m IS
    'leader_front_position_m - leader_length_m - ego_front_position_m.';

GRANT SELECT ON analysis.ttc_analysis_run, analysis.road_section_ttc_sample
TO ssas_api;

COMMIT;
