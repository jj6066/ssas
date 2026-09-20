-- Geometry-first conflict zones from automatically qualified trajectories.
BEGIN;

CREATE TABLE IF NOT EXISTS analysis.conflict_zone_run (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    run_id uuid NOT NULL REFERENCES core.processing_run(id) ON DELETE RESTRICT,
    physical_track_run_id uuid NOT NULL
        REFERENCES tracking.physical_track_run(id) ON DELETE RESTRICT,
    physical_kinematics_run_id uuid NOT NULL
        REFERENCES tracking.physical_kinematics_run(id) ON DELETE RESTRICT,
    version integer NOT NULL DEFAULT 1 CHECK (version=1),
    status text NOT NULL CHECK (status IN ('running','succeeded','failed')),
    method text NOT NULL,
    source_signature text NOT NULL,
    parameters jsonb NOT NULL DEFAULT '{}'::jsonb,
    summary jsonb NOT NULL DEFAULT '{}'::jsonb,
    started_at timestamptz NOT NULL DEFAULT now(),
    finished_at timestamptz,
    error_summary text,
    UNIQUE (run_id)
);

CREATE TABLE IF NOT EXISTS analysis.conflict_zone (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    conflict_zone_run_id uuid NOT NULL
        REFERENCES analysis.conflict_zone_run(id) ON DELETE CASCADE,
    zone_number integer NOT NULL CHECK (zone_number>0),
    geometry_kind text NOT NULL CHECK (
        geometry_kind IN ('transverse_conflict_zone','shared_corridor_zone')
    ),
    representative_position geometry(Point) NOT NULL,
    precision_radius_m double precision NOT NULL CHECK (precision_radius_m>=0),
    support_pair_count integer NOT NULL CHECK (support_pair_count>0),
    measurement_status text NOT NULL CHECK (
        measurement_status IN ('stable','boundary_sensitive','precision_unvalidated')
    ),
    evidence jsonb NOT NULL DEFAULT '{}'::jsonb,
    UNIQUE (conflict_zone_run_id,zone_number)
);

CREATE TABLE IF NOT EXISTS analysis.conflict_zone_observation (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    conflict_zone_id uuid NOT NULL
        REFERENCES analysis.conflict_zone(id) ON DELETE CASCADE,
    run_id uuid NOT NULL REFERENCES core.processing_run(id) ON DELETE RESTRICT,
    vehicle_1_id bigint NOT NULL,
    vehicle_2_id bigint NOT NULL,
    representative_position geometry(Point) NOT NULL,
    path_separation_m double precision NOT NULL CHECK (path_separation_m>=0),
    vehicle_1_arrival_time_seconds double precision NOT NULL,
    vehicle_2_arrival_time_seconds double precision NOT NULL,
    arrival_time_gap_seconds double precision NOT NULL CHECK (arrival_time_gap_seconds>=0),
    segment_angle_degrees double precision NOT NULL CHECK (
        segment_angle_degrees BETWEEN 0 AND 180
    ),
    exact_path_intersection boolean NOT NULL,
    measurement_status text NOT NULL CHECK (
        measurement_status IN ('stable','boundary_sensitive','precision_unvalidated')
    ),
    evidence jsonb NOT NULL DEFAULT '{}'::jsonb,
    UNIQUE (conflict_zone_id,vehicle_1_id,vehicle_2_id),
    CHECK (vehicle_1_id < vehicle_2_id),
    FOREIGN KEY (run_id,vehicle_1_id)
        REFERENCES tracking.normalized_track(run_id,vehicle_id) ON DELETE RESTRICT,
    FOREIGN KEY (run_id,vehicle_2_id)
        REFERENCES tracking.normalized_track(run_id,vehicle_id) ON DELETE RESTRICT
);

CREATE INDEX IF NOT EXISTS conflict_zone_position_gix
    ON analysis.conflict_zone USING gist (representative_position);
CREATE INDEX IF NOT EXISTS conflict_zone_observation_pair_idx
    ON analysis.conflict_zone_observation
    (run_id,vehicle_1_id,vehicle_2_id);

COMMENT ON TABLE analysis.conflict_zone_run IS
    'Current geometry-first Conflict Zone result calculated before TTC from automatically qualified physical trajectories.';
COMMENT ON TABLE analysis.conflict_zone IS
    'Repeated or single observed shared road regions; a zone is not itself a crash or a TTC event.';
COMMENT ON TABLE analysis.conflict_zone_observation IS
    'Vehicle-pair evidence that both qualified paths reach the same road location before TTC is calculated.';
COMMENT ON COLUMN analysis.conflict_zone.precision_radius_m IS
    'Observed track-fit precision envelope; not an absolute accuracy bound or statistical confidence interval.';

GRANT SELECT,INSERT,DELETE ON analysis.conflict_zone_run,
    analysis.conflict_zone,analysis.conflict_zone_observation TO ssas_api;
GRANT UPDATE (status,summary,finished_at,error_summary)
    ON analysis.conflict_zone_run TO ssas_api;

COMMIT;
