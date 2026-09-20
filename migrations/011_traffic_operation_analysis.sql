-- Whole-video traffic-operation analysis. PostgreSQL is the only data store.
BEGIN;

CREATE TABLE IF NOT EXISTS analysis.traffic_geometry_version (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    site_id uuid NOT NULL REFERENCES core.site(id) ON DELETE CASCADE,
    calibration_id uuid NOT NULL REFERENCES core.calibration_version(id) ON DELETE CASCADE,
    version integer NOT NULL CHECK (version > 0),
    name text NOT NULL DEFAULT '交通運行幾何',
    status text NOT NULL DEFAULT 'draft' CHECK (status IN ('draft', 'active', 'superseded')),
    coordinate_system text NOT NULL DEFAULT 'aerial_meters'
        CHECK (coordinate_system = 'aerial_meters'),
    direction_labels jsonb NOT NULL DEFAULT
        '{"aerial_y_increasing":"正向","aerial_y_decreasing":"反向"}'::jsonb,
    parameters jsonb NOT NULL DEFAULT '{}'::jsonb,
    created_by uuid REFERENCES iam.app_user(id),
    created_at timestamptz NOT NULL DEFAULT now(),
    activated_at timestamptz,
    UNIQUE (site_id, calibration_id, version)
);

CREATE UNIQUE INDEX IF NOT EXISTS traffic_geometry_one_active_uq
    ON analysis.traffic_geometry_version (site_id, calibration_id)
    WHERE status = 'active';

CREATE TABLE IF NOT EXISTS analysis.traffic_lane_geometry (
    geometry_version_id uuid NOT NULL
        REFERENCES analysis.traffic_geometry_version(id) ON DELETE CASCADE,
    lane_key text NOT NULL,
    name text NOT NULL,
    direction_key text,
    sumo_lane_id text,
    polygon geometry(Polygon),
    centerline geometry(LineString),
    sort_order integer NOT NULL DEFAULT 0,
    metadata jsonb NOT NULL DEFAULT '{}'::jsonb,
    PRIMARY KEY (geometry_version_id, lane_key),
    CHECK (polygon IS NULL OR ST_SRID(polygon) = 0),
    CHECK (centerline IS NULL OR ST_SRID(centerline) = 0)
);

CREATE TABLE IF NOT EXISTS analysis.traffic_detection_line (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    geometry_version_id uuid NOT NULL
        REFERENCES analysis.traffic_geometry_version(id) ON DELETE CASCADE,
    line_key text NOT NULL,
    name text NOT NULL,
    line_type text NOT NULL CHECK (line_type IN ('counting', 'entry', 'exit', 'stop')),
    direction_mode text NOT NULL DEFAULT 'both'
        CHECK (direction_mode IN ('both', 'aerial_y_increasing', 'aerial_y_decreasing')),
    line geometry(LineString) NOT NULL,
    metadata jsonb NOT NULL DEFAULT '{}'::jsonb,
    UNIQUE (geometry_version_id, line_key),
    CHECK (ST_SRID(line) = 0)
);

CREATE TABLE IF NOT EXISTS analysis.traffic_analysis_area (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    geometry_version_id uuid NOT NULL
        REFERENCES analysis.traffic_geometry_version(id) ON DELETE CASCADE,
    area_key text NOT NULL,
    name text NOT NULL,
    area_type text NOT NULL CHECK (area_type IN ('observation', 'spatial', 'queue')),
    polygon geometry(Polygon) NOT NULL,
    metadata jsonb NOT NULL DEFAULT '{}'::jsonb,
    UNIQUE (geometry_version_id, area_key),
    CHECK (ST_SRID(polygon) = 0)
);

CREATE TABLE IF NOT EXISTS analysis.traffic_analysis_run (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    run_id uuid NOT NULL REFERENCES core.processing_run(id) ON DELETE CASCADE,
    kinematics_run_id uuid NOT NULL REFERENCES analysis.kinematics_run(id) ON DELETE CASCADE,
    sumo_run_id uuid REFERENCES analysis.sumo_run(id) ON DELETE SET NULL,
    geometry_version_id uuid REFERENCES analysis.traffic_geometry_version(id) ON DELETE SET NULL,
    version integer NOT NULL CHECK (version > 0),
    status text NOT NULL DEFAULT 'running' CHECK (status IN ('running', 'succeeded', 'failed')),
    source_signature text NOT NULL,
    parameters jsonb NOT NULL DEFAULT '{}'::jsonb,
    availability jsonb NOT NULL DEFAULT '{}'::jsonb,
    summary jsonb NOT NULL DEFAULT '{}'::jsonb,
    error jsonb,
    started_at timestamptz NOT NULL DEFAULT now(),
    finished_at timestamptz,
    UNIQUE (run_id, version)
);

CREATE TABLE IF NOT EXISTS analysis.vehicle_operation_summary (
    traffic_analysis_run_id uuid NOT NULL
        REFERENCES analysis.traffic_analysis_run(id) ON DELETE CASCADE,
    run_id uuid NOT NULL,
    vehicle_id bigint NOT NULL,
    class_id integer,
    direction_key text,
    first_time_seconds double precision NOT NULL,
    last_time_seconds double precision NOT NULL,
    observation_seconds double precision NOT NULL CHECK (observation_seconds >= 0),
    path_length_m double precision,
    mean_speed_mps double precision,
    median_speed_mps double precision,
    p85_speed_mps double precision,
    min_speed_mps double precision,
    max_speed_mps double precision,
    mean_acceleration_mps2 double precision,
    min_acceleration_mps2 double precision,
    max_acceleration_mps2 double precision,
    moving_time_seconds double precision NOT NULL DEFAULT 0 CHECK (moving_time_seconds >= 0),
    stopped_time_seconds double precision NOT NULL DEFAULT 0 CHECK (stopped_time_seconds >= 0),
    stop_episode_count integer NOT NULL DEFAULT 0 CHECK (stop_episode_count >= 0),
    stop_go_count integer NOT NULL DEFAULT 0 CHECK (stop_go_count >= 0),
    hard_braking_count integer NOT NULL DEFAULT 0 CHECK (hard_braking_count >= 0),
    hard_acceleration_count integer NOT NULL DEFAULT 0 CHECK (hard_acceleration_count >= 0),
    counted boolean NOT NULL DEFAULT false,
    counting_line_id uuid REFERENCES analysis.traffic_detection_line(id) ON DELETE SET NULL,
    entry_line_id uuid REFERENCES analysis.traffic_detection_line(id) ON DELETE SET NULL,
    exit_line_id uuid REFERENCES analysis.traffic_detection_line(id) ON DELETE SET NULL,
    travel_time_seconds double precision,
    delay_seconds double precision,
    dominant_lane_id text,
    lane_change_count integer,
    quality_flags jsonb NOT NULL DEFAULT '[]'::jsonb,
    PRIMARY KEY (traffic_analysis_run_id, vehicle_id),
    FOREIGN KEY (run_id, vehicle_id)
        REFERENCES tracking.normalized_track(run_id, vehicle_id) ON DELETE CASCADE,
    CHECK (last_time_seconds >= first_time_seconds),
    CHECK (travel_time_seconds IS NULL OR travel_time_seconds >= 0),
    CHECK (delay_seconds IS NULL OR delay_seconds >= 0)
);

CREATE TABLE IF NOT EXISTS analysis.traffic_interval_summary (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    traffic_analysis_run_id uuid NOT NULL
        REFERENCES analysis.traffic_analysis_run(id) ON DELETE CASCADE,
    bucket_seconds integer NOT NULL CHECK (bucket_seconds IN (60, 300, 900)),
    interval_start_seconds double precision NOT NULL CHECK (interval_start_seconds >= 0),
    interval_end_seconds double precision NOT NULL CHECK (interval_end_seconds > interval_start_seconds),
    direction_key text,
    class_id integer,
    lane_id text,
    observed_vehicle_count bigint NOT NULL DEFAULT 0,
    crossing_count bigint,
    cumulative_crossing_count bigint,
    mean_speed_mps double precision,
    median_speed_mps double precision,
    p85_speed_mps double precision,
    min_speed_mps double precision,
    max_speed_mps double precision,
    mean_acceleration_mps2 double precision,
    hard_braking_event_count bigint NOT NULL DEFAULT 0,
    hard_acceleration_event_count bigint NOT NULL DEFAULT 0,
    metadata jsonb NOT NULL DEFAULT '{}'::jsonb
);

CREATE TABLE IF NOT EXISTS analysis.traffic_line_crossing (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    traffic_analysis_run_id uuid NOT NULL
        REFERENCES analysis.traffic_analysis_run(id) ON DELETE CASCADE,
    run_id uuid NOT NULL,
    vehicle_id bigint NOT NULL,
    detection_line_id uuid NOT NULL
        REFERENCES analysis.traffic_detection_line(id) ON DELETE CASCADE,
    line_type text NOT NULL CHECK (line_type IN ('counting', 'entry', 'exit', 'stop')),
    frame_number bigint NOT NULL,
    crossing_time_seconds double precision NOT NULL CHECK (crossing_time_seconds >= 0),
    direction_key text NOT NULL,
    metadata jsonb NOT NULL DEFAULT '{}'::jsonb,
    UNIQUE (traffic_analysis_run_id, vehicle_id, detection_line_id),
    FOREIGN KEY (run_id, vehicle_id)
        REFERENCES tracking.normalized_track(run_id, vehicle_id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS analysis.hard_braking_event (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    traffic_analysis_run_id uuid NOT NULL
        REFERENCES analysis.traffic_analysis_run(id) ON DELETE CASCADE,
    run_id uuid NOT NULL,
    vehicle_id bigint NOT NULL,
    class_id integer,
    begin_frame bigint NOT NULL,
    critical_frame bigint NOT NULL,
    end_frame bigint NOT NULL,
    begin_time_seconds double precision NOT NULL,
    critical_time_seconds double precision NOT NULL,
    end_time_seconds double precision NOT NULL,
    threshold_mps2 double precision NOT NULL CHECK (threshold_mps2 < 0),
    minimum_acceleration_mps2 double precision NOT NULL,
    mean_acceleration_mps2 double precision NOT NULL,
    duration_seconds double precision NOT NULL CHECK (duration_seconds >= 0),
    aerial_x_m double precision,
    aerial_y_m double precision,
    direction_key text,
    lane_id text,
    quality_flags jsonb NOT NULL DEFAULT '[]'::jsonb,
    FOREIGN KEY (run_id, vehicle_id)
        REFERENCES tracking.normalized_track(run_id, vehicle_id) ON DELETE CASCADE,
    CHECK (end_frame >= begin_frame),
    CHECK (end_time_seconds >= begin_time_seconds)
);

CREATE TABLE IF NOT EXISTS analysis.hard_acceleration_event (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    traffic_analysis_run_id uuid NOT NULL
        REFERENCES analysis.traffic_analysis_run(id) ON DELETE CASCADE,
    run_id uuid NOT NULL,
    vehicle_id bigint NOT NULL,
    class_id integer,
    begin_frame bigint NOT NULL,
    critical_frame bigint NOT NULL,
    end_frame bigint NOT NULL,
    begin_time_seconds double precision NOT NULL,
    critical_time_seconds double precision NOT NULL,
    end_time_seconds double precision NOT NULL,
    threshold_mps2 double precision NOT NULL CHECK (threshold_mps2 > 0),
    maximum_acceleration_mps2 double precision NOT NULL,
    mean_acceleration_mps2 double precision NOT NULL,
    duration_seconds double precision NOT NULL CHECK (duration_seconds >= 0),
    aerial_x_m double precision,
    aerial_y_m double precision,
    direction_key text,
    lane_id text,
    quality_flags jsonb NOT NULL DEFAULT '[]'::jsonb,
    FOREIGN KEY (run_id, vehicle_id)
        REFERENCES tracking.normalized_track(run_id, vehicle_id) ON DELETE CASCADE,
    CHECK (end_frame >= begin_frame),
    CHECK (end_time_seconds >= begin_time_seconds)
);

CREATE TABLE IF NOT EXISTS analysis.traffic_spatial_cell (
    traffic_analysis_run_id uuid NOT NULL
        REFERENCES analysis.traffic_analysis_run(id) ON DELETE CASCADE,
    cell_size_m double precision NOT NULL CHECK (cell_size_m > 0),
    cell_x integer NOT NULL,
    cell_y integer NOT NULL,
    class_id integer NOT NULL DEFAULT -1,
    direction_key text NOT NULL DEFAULT '',
    sample_count bigint NOT NULL DEFAULT 0,
    exposure_seconds double precision NOT NULL DEFAULT 0 CHECK (exposure_seconds >= 0),
    distance_traveled_m double precision NOT NULL DEFAULT 0 CHECK (distance_traveled_m >= 0),
    mean_speed_time_weighted_mps double precision,
    mean_speed_distance_weighted_mps double precision,
    mean_acceleration_time_weighted_mps2 double precision,
    stopped_exposure_seconds double precision NOT NULL DEFAULT 0 CHECK (stopped_exposure_seconds >= 0),
    metadata jsonb NOT NULL DEFAULT '{}'::jsonb,
    PRIMARY KEY (traffic_analysis_run_id, cell_size_m, cell_x, cell_y, class_id, direction_key)
);

CREATE TABLE IF NOT EXISTS analysis.queue_episode (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    traffic_analysis_run_id uuid NOT NULL
        REFERENCES analysis.traffic_analysis_run(id) ON DELETE CASCADE,
    stop_line_id uuid NOT NULL REFERENCES analysis.traffic_detection_line(id) ON DELETE CASCADE,
    queue_area_id uuid REFERENCES analysis.traffic_analysis_area(id) ON DELETE SET NULL,
    begin_time_seconds double precision NOT NULL,
    end_time_seconds double precision NOT NULL,
    maximum_vehicle_count integer NOT NULL CHECK (maximum_vehicle_count >= 0),
    maximum_queue_length_m double precision,
    mean_wait_seconds double precision,
    metadata jsonb NOT NULL DEFAULT '{}'::jsonb,
    CHECK (end_time_seconds >= begin_time_seconds)
);

CREATE INDEX IF NOT EXISTS traffic_geometry_site_idx
    ON analysis.traffic_geometry_version (site_id, calibration_id, version DESC);
CREATE INDEX IF NOT EXISTS traffic_analysis_run_processing_idx
    ON analysis.traffic_analysis_run (run_id, status, version DESC);
CREATE INDEX IF NOT EXISTS vehicle_operation_class_direction_idx
    ON analysis.vehicle_operation_summary (traffic_analysis_run_id, class_id, direction_key);
CREATE INDEX IF NOT EXISTS traffic_interval_run_bucket_idx
    ON analysis.traffic_interval_summary (traffic_analysis_run_id, bucket_seconds, interval_start_seconds);
CREATE INDEX IF NOT EXISTS traffic_line_crossing_run_time_idx
    ON analysis.traffic_line_crossing (traffic_analysis_run_id, detection_line_id, crossing_time_seconds);
CREATE INDEX IF NOT EXISTS hard_braking_run_time_idx
    ON analysis.hard_braking_event (traffic_analysis_run_id, critical_time_seconds);
CREATE INDEX IF NOT EXISTS hard_acceleration_run_time_idx
    ON analysis.hard_acceleration_event (traffic_analysis_run_id, critical_time_seconds);

COMMENT ON TABLE analysis.traffic_analysis_run IS
    'Versioned whole-video traffic-operation aggregation; excludes conflict metrics such as TTC, PET and DRAC.';
COMMENT ON COLUMN analysis.vehicle_operation_summary.counted IS
    'True only when a configured counting line was crossed; track count alone is never formal traffic volume.';
COMMENT ON COLUMN analysis.traffic_spatial_cell.mean_speed_distance_weighted_mps IS
    'Distance-normalized speed used for the spatial heatmap so slow/stopped vehicles do not dominate by sample count.';

GRANT USAGE ON SCHEMA analysis TO ssas_api;
GRANT SELECT, INSERT, UPDATE ON
    analysis.traffic_geometry_version,
    analysis.traffic_lane_geometry,
    analysis.traffic_detection_line,
    analysis.traffic_analysis_area TO ssas_api;
GRANT SELECT ON
    analysis.traffic_analysis_run,
    analysis.vehicle_operation_summary,
    analysis.traffic_interval_summary,
    analysis.traffic_line_crossing,
    analysis.hard_braking_event,
    analysis.hard_acceleration_event,
    analysis.traffic_spatial_cell,
    analysis.queue_episode TO ssas_api;
GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA analysis TO ssas_api;

COMMIT;
