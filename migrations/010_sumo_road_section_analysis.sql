-- Road-section SUMO/TraCI analysis schema.
BEGIN;

CREATE TABLE IF NOT EXISTS analysis.sumo_run (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    run_id uuid NOT NULL REFERENCES core.processing_run(id) ON DELETE CASCADE,
    version integer NOT NULL DEFAULT 1 CHECK (version > 0),
    site_context text NOT NULL CHECK (
        site_context IN ('road_section', 'intersection', 'roundabout', 'other')
    ),
    sumo_version text NOT NULL,
    source_signature text NOT NULL,
    network_checksum_sha256 text NOT NULL,
    parameters jsonb NOT NULL DEFAULT '{}'::jsonb,
    status text NOT NULL DEFAULT 'running' CHECK (
        status IN ('running', 'succeeded', 'failed')
    ),
    summary jsonb NOT NULL DEFAULT '{}'::jsonb,
    error jsonb,
    started_at timestamptz NOT NULL DEFAULT now(),
    finished_at timestamptz,
    UNIQUE (run_id, version)
);

ALTER TABLE analysis.sumo_run
    ADD COLUMN IF NOT EXISTS kinematics_run_id uuid
        REFERENCES analysis.kinematics_run(id) ON DELETE SET NULL;

CREATE UNIQUE INDEX IF NOT EXISTS sumo_run_kinematics_run_uq
    ON analysis.sumo_run (kinematics_run_id)
    WHERE kinematics_run_id IS NOT NULL;

CREATE TABLE IF NOT EXISTS analysis.road_section_safety_sample (
    sumo_run_id uuid NOT NULL REFERENCES analysis.sumo_run(id) ON DELETE CASCADE,
    run_id uuid NOT NULL,
    vehicle_id bigint NOT NULL,
    frame_number bigint NOT NULL,
    time_seconds double precision NOT NULL CHECK (time_seconds >= 0),
    lane_id text NOT NULL,
    lane_position_m double precision,
    leader_vehicle_id bigint,
    follower_vehicle_id bigint,
    leader_speed_mps double precision,
    follower_speed_mps double precision,
    relative_speed_mps double precision,
    follower_relative_speed_mps double precision,
    space_gap_m double precision,
    follower_space_gap_m double precision,
    time_gap_seconds double precision,
    ttc_seconds double precision,
    drac_mps2 double precision,
    mdrac_mps2 double precision,
    brake_rate_mps2 double precision NOT NULL DEFAULT 0.0,
    quality_flags jsonb NOT NULL DEFAULT '[]'::jsonb,
    PRIMARY KEY (sumo_run_id, vehicle_id, frame_number),
    FOREIGN KEY (run_id, vehicle_id, frame_number)
        REFERENCES tracking.normalized_track_sample(run_id, vehicle_id, frame_number)
        ON DELETE CASCADE,
    FOREIGN KEY (run_id, leader_vehicle_id)
        REFERENCES tracking.normalized_track(run_id, vehicle_id),
    FOREIGN KEY (run_id, follower_vehicle_id)
        REFERENCES tracking.normalized_track(run_id, vehicle_id),
    CHECK (ttc_seconds IS NULL OR ttc_seconds >= 0),
    CHECK (drac_mps2 IS NULL OR drac_mps2 >= 0),
    CHECK (mdrac_mps2 IS NULL OR mdrac_mps2 >= 0),
    CHECK (brake_rate_mps2 >= 0)
);

CREATE INDEX IF NOT EXISTS sumo_run_run_status_idx
    ON analysis.sumo_run (run_id, status, version DESC);
CREATE INDEX IF NOT EXISTS road_section_safety_run_frame_idx
    ON analysis.road_section_safety_sample (run_id, frame_number);
CREATE INDEX IF NOT EXISTS road_section_safety_leader_idx
    ON analysis.road_section_safety_sample (run_id, leader_vehicle_id, frame_number)
    WHERE leader_vehicle_id IS NOT NULL;
CREATE INDEX IF NOT EXISTS road_section_safety_ttc_idx
    ON analysis.road_section_safety_sample (run_id, ttc_seconds)
    WHERE ttc_seconds IS NOT NULL;

COMMENT ON TABLE analysis.sumo_run IS
    'Immutable SUMO/TraCI analysis execution for one processing run.';
COMMENT ON TABLE analysis.road_section_safety_sample IS
    'Per-frame road-section leader/follower and SSM-equivalent values obtained from SUMO TraCI.';
COMMENT ON COLUMN analysis.road_section_safety_sample.space_gap_m IS
    'SUMO getLeader-equivalent distance reconstructed from one TraCI lane-position, length, and minGap snapshot.';
COMMENT ON COLUMN analysis.road_section_safety_sample.relative_speed_mps IS
    'Ego speed minus leader speed; positive means the ego vehicle is closing.';
COMMENT ON COLUMN analysis.road_section_safety_sample.follower_relative_speed_mps IS
    'Follower speed minus ego speed; positive means the follower is closing.';

GRANT USAGE ON SCHEMA analysis TO ssas_api;
GRANT SELECT ON analysis.sumo_run, analysis.road_section_safety_sample,
    analysis.kinematics_run, analysis.vehicle_kinematics_summary,
    analysis.kinematics_sample TO ssas_api;

COMMIT;
