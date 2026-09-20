BEGIN;

CREATE EXTENSION IF NOT EXISTS pgcrypto;
CREATE EXTENSION IF NOT EXISTS postgis;

CREATE SCHEMA IF NOT EXISTS iam;
CREATE SCHEMA IF NOT EXISTS core;
CREATE SCHEMA IF NOT EXISTS tracking;
CREATE SCHEMA IF NOT EXISTS analysis;
CREATE SCHEMA IF NOT EXISTS storage;
CREATE SCHEMA IF NOT EXISTS reporting;
CREATE SCHEMA IF NOT EXISTS review;
CREATE SCHEMA IF NOT EXISTS audit;

CREATE TABLE iam.app_user (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    email text NOT NULL,
    password_hash text,
    display_name text,
    status text NOT NULL DEFAULT 'active' CHECK (status IN ('pending', 'active', 'suspended', 'disabled')),
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now(),
    last_login_at timestamptz
);
CREATE UNIQUE INDEX app_user_email_lower_uq ON iam.app_user (lower(email));

CREATE TABLE iam.external_identity (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id uuid NOT NULL REFERENCES iam.app_user(id) ON DELETE CASCADE,
    provider text NOT NULL,
    provider_user_id text NOT NULL,
    provider_email text,
    created_at timestamptz NOT NULL DEFAULT now(),
    last_login_at timestamptz,
    UNIQUE (provider, provider_user_id)
);

CREATE TABLE iam.user_profile (
    user_id uuid PRIMARY KEY REFERENCES iam.app_user(id) ON DELETE CASCADE,
    organization text,
    title text,
    contact jsonb NOT NULL DEFAULT '{}'::jsonb,
    language text NOT NULL DEFAULT 'zh-TW',
    timezone text NOT NULL DEFAULT 'Asia/Taipei',
    preferences jsonb NOT NULL DEFAULT '{}'::jsonb,
    updated_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE iam.workspace (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    owner_user_id uuid NOT NULL REFERENCES iam.app_user(id),
    name text NOT NULL,
    storage_quota_bytes bigint CHECK (storage_quota_bytes IS NULL OR storage_quota_bytes >= 0),
    processing_quota integer CHECK (processing_quota IS NULL OR processing_quota >= 0),
    status text NOT NULL DEFAULT 'active' CHECK (status IN ('active', 'suspended', 'archived')),
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE iam.workspace_member (
    workspace_id uuid NOT NULL REFERENCES iam.workspace(id) ON DELETE CASCADE,
    user_id uuid NOT NULL REFERENCES iam.app_user(id) ON DELETE CASCADE,
    role text NOT NULL CHECK (role IN ('owner', 'admin', 'analyst', 'reviewer', 'viewer')),
    joined_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (workspace_id, user_id)
);

CREATE TABLE public._systeminfo (
    config_key text PRIMARY KEY,
    config_value jsonb NOT NULL,
    category text NOT NULL DEFAULT 'system',
    description text,
    updated_at timestamptz NOT NULL DEFAULT now(),
    updated_by uuid REFERENCES iam.app_user(id),
    version integer NOT NULL DEFAULT 1 CHECK (version > 0)
);

CREATE TABLE core.site (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    workspace_id uuid NOT NULL REFERENCES iam.workspace(id),
    casename text NOT NULL,
    name text NOT NULL,
    address text,
    city text,
    district text,
    road text,
    location geometry(Point, 4326),
    road_description text,
    timezone text NOT NULL DEFAULT 'Asia/Taipei',
    status text NOT NULL DEFAULT 'active' CHECK (status IN ('draft', 'active', 'archived')),
    notes text,
    created_by uuid REFERENCES iam.app_user(id),
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (workspace_id, casename)
);

CREATE TABLE core.camera (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    site_id uuid NOT NULL UNIQUE REFERENCES core.site(id) ON DELETE CASCADE,
    name text NOT NULL,
    resolution_width integer CHECK (resolution_width IS NULL OR resolution_width > 0),
    resolution_height integer CHECK (resolution_height IS NULL OR resolution_height > 0),
    installation_position text,
    view_direction text,
    status text NOT NULL DEFAULT 'active' CHECK (status IN ('active', 'inactive', 'removed')),
    active_calibration_id uuid,
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE core.calibration_version (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    camera_id uuid NOT NULL REFERENCES core.camera(id) ON DELETE CASCADE,
    version integer NOT NULL CHECK (version > 0),
    status text NOT NULL DEFAULT 'draft' CHECK (status IN ('draft', 'validating', 'approved', 'active', 'rejected', 'superseded')),
    supersedes_id uuid REFERENCES core.calibration_version(id),
    image_control_points jsonb NOT NULL DEFAULT '{}'::jsonb,
    geographic_control_points jsonb NOT NULL DEFAULT '{}'::jsonb,
    lt_image_x integer,
    lt_image_y integer,
    lb_image_x integer,
    lb_image_y integer,
    rt_image_x integer,
    rt_image_y integer,
    rb_image_x integer,
    rb_image_y integer,
    lte_latitude double precision,
    lte_longitude double precision,
    lbe_latitude double precision,
    lbe_longitude double precision,
    rte_latitude double precision,
    rte_longitude double precision,
    rbe_latitude double precision,
    rbe_longitude double precision,
    homography_matrix jsonb,
    aerial_grid_width integer,
    aerial_grid_height integer,
    grid_meters double precision,
    registration_matches integer,
    registration_inliers integer,
    registration_inlier_ratio double precision,
    registration_rmse_px double precision,
    warnings jsonb NOT NULL DEFAULT '[]'::jsonb,
    validated_at timestamptz,
    approved_by uuid REFERENCES iam.app_user(id),
    approved_at timestamptz,
    approval_reason text,
    created_by uuid REFERENCES iam.app_user(id),
    created_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (camera_id, version),
    CHECK (registration_inlier_ratio IS NULL OR registration_inlier_ratio BETWEEN 0 AND 1),
    CHECK (grid_meters IS NULL OR grid_meters > 0),
    CHECK (
        (lt_image_x IS NULL OR lt_image_x >= 0) AND (lt_image_y IS NULL OR lt_image_y >= 0) AND
        (lb_image_x IS NULL OR lb_image_x >= 0) AND (lb_image_y IS NULL OR lb_image_y >= 0) AND
        (rt_image_x IS NULL OR rt_image_x >= 0) AND (rt_image_y IS NULL OR rt_image_y >= 0) AND
        (rb_image_x IS NULL OR rb_image_x >= 0) AND (rb_image_y IS NULL OR rb_image_y >= 0)
    ),
    CHECK (
        (lte_latitude IS NULL OR lte_latitude BETWEEN -90 AND 90) AND
        (lte_longitude IS NULL OR lte_longitude BETWEEN -180 AND 180) AND
        (lbe_latitude IS NULL OR lbe_latitude BETWEEN -90 AND 90) AND
        (lbe_longitude IS NULL OR lbe_longitude BETWEEN -180 AND 180) AND
        (rte_latitude IS NULL OR rte_latitude BETWEEN -90 AND 90) AND
        (rte_longitude IS NULL OR rte_longitude BETWEEN -180 AND 180) AND
        (rbe_latitude IS NULL OR rbe_latitude BETWEEN -90 AND 90) AND
        (rbe_longitude IS NULL OR rbe_longitude BETWEEN -180 AND 180)
    )
);
CREATE UNIQUE INDEX calibration_one_active_per_camera_uq
    ON core.calibration_version (camera_id) WHERE status = 'active';
ALTER TABLE core.camera ADD CONSTRAINT camera_active_calibration_fk
    FOREIGN KEY (active_calibration_id) REFERENCES core.calibration_version(id);

CREATE TABLE core.project (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    site_id uuid NOT NULL REFERENCES core.site(id) ON DELETE CASCADE,
    calibration_id uuid NOT NULL REFERENCES core.calibration_version(id),
    name text NOT NULL,
    survey_date date,
    period tstzrange,
    weather text,
    road_condition text,
    status text NOT NULL DEFAULT 'draft' CHECK (status IN ('draft', 'ready', 'processing', 'completed', 'archived')),
    created_by uuid REFERENCES iam.app_user(id),
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (site_id, name)
);

CREATE TABLE core.video_asset (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    project_id uuid NOT NULL UNIQUE REFERENCES core.project(id) ON DELETE CASCADE,
    artifact_id uuid,
    checksum_sha256 text,
    size_bytes bigint CHECK (size_bytes IS NULL OR size_bytes >= 0),
    mime_type text,
    width integer,
    height integer,
    fps double precision CHECK (fps IS NULL OR fps > 0),
    frame_count bigint CHECK (frame_count IS NULL OR frame_count >= 0),
    duration_seconds double precision CHECK (duration_seconds IS NULL OR duration_seconds >= 0),
    captured_at timestamptz,
    time_source text,
    metadata jsonb NOT NULL DEFAULT '{}'::jsonb,
    created_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE core.processing_run (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    project_id uuid NOT NULL REFERENCES core.project(id) ON DELETE CASCADE,
    calibration_id uuid NOT NULL REFERENCES core.calibration_version(id),
    supersedes_run_id uuid REFERENCES core.processing_run(id),
    status text NOT NULL DEFAULT 'queued' CHECK (status IN ('uploading', 'uploaded', 'queued', 'processing', 'qa_required', 'approved', 'failed', 'superseded', 'cancelled')),
    git_commit text,
    model_name text,
    model_version text,
    tracker_name text,
    tracker_version text,
    metric_registry_version text,
    parameters jsonb NOT NULL DEFAULT '{}'::jsonb,
    manifest_id uuid,
    queued_at timestamptz NOT NULL DEFAULT now(),
    started_at timestamptz,
    finished_at timestamptz,
    approved_at timestamptz,
    created_by uuid REFERENCES iam.app_user(id),
    error_summary text
);

CREATE TABLE core.run_stage (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    run_id uuid NOT NULL REFERENCES core.processing_run(id) ON DELETE CASCADE,
    name text NOT NULL,
    sequence integer NOT NULL CHECK (sequence >= 0),
    attempt integer NOT NULL DEFAULT 1 CHECK (attempt > 0),
    status text NOT NULL DEFAULT 'pending' CHECK (status IN ('pending', 'queued', 'running', 'succeeded', 'failed', 'skipped', 'cancelled')),
    started_at timestamptz,
    finished_at timestamptz,
    warning jsonb NOT NULL DEFAULT '[]'::jsonb,
    error jsonb,
    quality_summary jsonb NOT NULL DEFAULT '{}'::jsonb,
    UNIQUE (run_id, name, attempt)
);

CREATE TABLE tracking.raw_track_sample (
    run_id uuid NOT NULL REFERENCES core.processing_run(id) ON DELETE CASCADE,
    raw_track_id bigint NOT NULL,
    frame_number bigint NOT NULL CHECK (frame_number >= 0),
    time_seconds double precision NOT NULL CHECK (time_seconds >= 0),
    class_id integer,
    confidence double precision,
    bbox_x1 double precision,
    bbox_y1 double precision,
    bbox_x2 double precision,
    bbox_y2 double precision,
    image_x double precision,
    image_y double precision,
    aerial_x_m double precision,
    aerial_y_m double precision,
    geographic_position geometry(Point, 4326),
    source_data jsonb NOT NULL DEFAULT '{}'::jsonb,
    PRIMARY KEY (run_id, raw_track_id, frame_number)
);

CREATE TABLE tracking.normalized_track (
    run_id uuid NOT NULL REFERENCES core.processing_run(id) ON DELETE CASCADE,
    vehicle_id bigint NOT NULL,
    class_id integer,
    first_frame bigint NOT NULL,
    last_frame bigint NOT NULL,
    observation_count integer NOT NULL DEFAULT 0,
    detected_observations integer NOT NULL DEFAULT 0,
    interpolated_observations integer NOT NULL DEFAULT 0,
    duration_seconds double precision,
    displacement_meters double precision,
    path_length_meters double precision,
    source_track_count integer,
    quality_score double precision,
    quality_flags jsonb NOT NULL DEFAULT '[]'::jsonb,
    unusable_reason text,
    PRIMARY KEY (run_id, vehicle_id),
    CHECK (last_frame >= first_frame)
);

CREATE TABLE tracking.normalized_track_sample (
    run_id uuid NOT NULL,
    vehicle_id bigint NOT NULL,
    frame_number bigint NOT NULL CHECK (frame_number >= 0),
    time_seconds double precision NOT NULL CHECK (time_seconds >= 0),
    class_id integer,
    aerial_x_m double precision,
    aerial_y_m double precision,
    geographic_position geometry(Point, 4326),
    source_kind text NOT NULL CHECK (source_kind IN ('detected', 'interpolated', 'merged', 'corrected')),
    quality_flags jsonb NOT NULL DEFAULT '[]'::jsonb,
    PRIMARY KEY (run_id, vehicle_id, frame_number),
    FOREIGN KEY (run_id, vehicle_id) REFERENCES tracking.normalized_track(run_id, vehicle_id) ON DELETE CASCADE
);

CREATE TABLE tracking.track_sample_source (
    run_id uuid NOT NULL,
    vehicle_id bigint NOT NULL,
    frame_number bigint NOT NULL,
    raw_track_id bigint NOT NULL,
    raw_segment_id text NOT NULL DEFAULT '',
    synthetic boolean NOT NULL DEFAULT false,
    contribution_weight double precision,
    PRIMARY KEY (run_id, vehicle_id, frame_number, raw_track_id, raw_segment_id),
    FOREIGN KEY (run_id, vehicle_id, frame_number)
        REFERENCES tracking.normalized_track_sample(run_id, vehicle_id, frame_number) ON DELETE CASCADE
);

CREATE TABLE tracking.track_identity_map (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    run_id uuid NOT NULL REFERENCES core.processing_run(id) ON DELETE CASCADE,
    raw_track_id bigint NOT NULL,
    raw_segment_id text,
    vehicle_id bigint,
    predecessor_raw_track_id bigint,
    decision text NOT NULL CHECK (decision IN ('kept', 'split', 'merged', 'rejected')),
    match_cost double precision,
    reason text,
    metadata jsonb NOT NULL DEFAULT '{}'::jsonb
);

CREATE TABLE analysis.kinematics_run (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    run_id uuid NOT NULL REFERENCES core.processing_run(id) ON DELETE CASCADE,
    version integer NOT NULL DEFAULT 1 CHECK (version > 0),
    source_signature text NOT NULL,
    smoothing_method text,
    parameters jsonb NOT NULL DEFAULT '{}'::jsonb,
    code_version text,
    created_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (run_id, version)
);

CREATE TABLE analysis.vehicle_kinematics_summary (
    kinematics_run_id uuid NOT NULL REFERENCES analysis.kinematics_run(id) ON DELETE CASCADE,
    run_id uuid NOT NULL REFERENCES core.processing_run(id) ON DELETE CASCADE,
    vehicle_id bigint NOT NULL,
    total_points integer NOT NULL DEFAULT 0,
    detected_points integer NOT NULL DEFAULT 0,
    interpolated_points integer NOT NULL DEFAULT 0,
    interpolation_ratio double precision,
    mean_speed_mps double precision,
    median_speed_mps double precision,
    p85_speed_mps double precision,
    max_speed_mps double precision,
    mean_acceleration_mps2 double precision,
    max_acceleration_mps2 double precision,
    min_longitudinal_acceleration_mps2 double precision,
    smoothed_distance_m double precision,
    usable boolean NOT NULL DEFAULT true,
    quality_score double precision,
    quality_flags jsonb NOT NULL DEFAULT '[]'::jsonb,
    PRIMARY KEY (kinematics_run_id, vehicle_id),
    FOREIGN KEY (run_id, vehicle_id) REFERENCES tracking.normalized_track(run_id, vehicle_id)
);

CREATE TABLE analysis.kinematics_sample (
    kinematics_run_id uuid NOT NULL REFERENCES analysis.kinematics_run(id) ON DELETE CASCADE,
    run_id uuid NOT NULL,
    vehicle_id bigint NOT NULL,
    frame_number bigint NOT NULL,
    time_seconds double precision NOT NULL,
    x_smooth_m double precision,
    y_smooth_m double precision,
    vx_mps double precision,
    vy_mps double precision,
    speed_mps double precision,
    ax_mps2 double precision,
    ay_mps2 double precision,
    longitudinal_acceleration_mps2 double precision,
    heading_rad double precision,
    source_kind text,
    position_weight double precision,
    speed_valid boolean NOT NULL DEFAULT false,
    acceleration_valid boolean NOT NULL DEFAULT false,
    quality_flags jsonb NOT NULL DEFAULT '[]'::jsonb,
    PRIMARY KEY (kinematics_run_id, vehicle_id, frame_number),
    FOREIGN KEY (run_id, vehicle_id, frame_number)
        REFERENCES tracking.normalized_track_sample(run_id, vehicle_id, frame_number) ON DELETE CASCADE
);

CREATE TABLE analysis.video_traffic_summary (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    run_id uuid NOT NULL UNIQUE REFERENCES core.processing_run(id) ON DELETE CASCADE,
    observation_seconds double precision NOT NULL CHECK (observation_seconds >= 0),
    vehicle_count bigint NOT NULL DEFAULT 0,
    crossing_count bigint,
    class_composition jsonb NOT NULL DEFAULT '{}'::jsonb,
    speed_distribution jsonb NOT NULL DEFAULT '{}'::jsonb,
    exposure jsonb NOT NULL DEFAULT '{}'::jsonb,
    counting_method text NOT NULL DEFAULT 'crossing_event',
    created_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE analysis.metric_definition (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    code text NOT NULL UNIQUE,
    name text NOT NULL,
    unit text,
    danger_direction text CHECK (danger_direction IN ('lower', 'higher', 'two_sided', 'contextual')),
    applicable_encounters jsonb NOT NULL DEFAULT '[]'::jsonb,
    source_system text NOT NULL CHECK (source_system IN ('observed', 'sumo', 'custom', 'multiple')),
    validation_status text NOT NULL DEFAULT 'draft' CHECK (validation_status IN ('draft', 'validated', 'deprecated')),
    description text
);

CREATE TABLE analysis.metric_version (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    metric_definition_id uuid NOT NULL REFERENCES analysis.metric_definition(id),
    version text NOT NULL,
    formula text,
    threshold jsonb NOT NULL DEFAULT '{}'::jsonb,
    parameters jsonb NOT NULL DEFAULT '{}'::jsonb,
    sumo_version text,
    effective_from timestamptz,
    approved_by uuid REFERENCES iam.app_user(id),
    approved_at timestamptz,
    UNIQUE (metric_definition_id, version)
);

CREATE TABLE analysis.conflict_event (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    run_id uuid NOT NULL REFERENCES core.processing_run(id) ON DELETE CASCADE,
    event_type text NOT NULL,
    encounter_type text,
    begin_time_seconds double precision NOT NULL,
    critical_time_seconds double precision,
    end_time_seconds double precision NOT NULL,
    geographic_position geometry(Point, 4326),
    aerial_position geometry(Point),
    severity text,
    evidence_artifact_id uuid,
    qa_status text NOT NULL DEFAULT 'pending' CHECK (qa_status IN ('pending', 'approved', 'rejected', 'needs_review')),
    source_system text NOT NULL CHECK (source_system IN ('observed', 'sumo', 'custom')),
    metadata jsonb NOT NULL DEFAULT '{}'::jsonb,
    created_at timestamptz NOT NULL DEFAULT now(),
    CHECK (end_time_seconds >= begin_time_seconds)
);

CREATE TABLE analysis.conflict_participant (
    event_id uuid NOT NULL REFERENCES analysis.conflict_event(id) ON DELETE CASCADE,
    run_id uuid NOT NULL,
    vehicle_id bigint NOT NULL,
    role text NOT NULL CHECK (role IN ('ego', 'foe', 'other')),
    participant_order smallint NOT NULL DEFAULT 1,
    PRIMARY KEY (event_id, vehicle_id, role),
    FOREIGN KEY (run_id, vehicle_id) REFERENCES tracking.normalized_track(run_id, vehicle_id)
);

CREATE TABLE analysis.conflict_metric_value (
    event_id uuid NOT NULL REFERENCES analysis.conflict_event(id) ON DELETE CASCADE,
    metric_version_id uuid NOT NULL REFERENCES analysis.metric_version(id),
    aggregation text NOT NULL CHECK (aggregation IN ('min', 'max', 'mean', 'event_value')),
    value double precision,
    value_time_seconds double precision,
    quality_flags jsonb NOT NULL DEFAULT '[]'::jsonb,
    PRIMARY KEY (event_id, metric_version_id, aggregation)
);

CREATE TABLE analysis.conflict_metric_sample (
    event_id uuid NOT NULL REFERENCES analysis.conflict_event(id) ON DELETE CASCADE,
    metric_version_id uuid NOT NULL REFERENCES analysis.metric_version(id),
    frame_number bigint NOT NULL,
    time_seconds double precision NOT NULL,
    value double precision,
    quality_flags jsonb NOT NULL DEFAULT '[]'::jsonb,
    PRIMARY KEY (event_id, metric_version_id, frame_number)
);

CREATE TABLE storage.artifact (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    site_id uuid REFERENCES core.site(id) ON DELETE CASCADE,
    project_id uuid REFERENCES core.project(id) ON DELETE CASCADE,
    run_id uuid REFERENCES core.processing_run(id) ON DELETE CASCADE,
    calibration_id uuid REFERENCES core.calibration_version(id) ON DELETE CASCADE,
    artifact_type text NOT NULL,
    stage text,
    storage_backend text NOT NULL DEFAULT 'local' CHECK (storage_backend IN ('local', 'minio', 's3')),
    storage_key text,
    relative_path text,
    checksum_sha256 text,
    size_bytes bigint CHECK (size_bytes IS NULL OR size_bytes >= 0),
    mime_type text,
    version integer NOT NULL DEFAULT 1 CHECK (version > 0),
    access_level text NOT NULL DEFAULT 'workspace' CHECK (access_level IN ('private', 'workspace', 'public')),
    retention_class text,
    available boolean NOT NULL DEFAULT true,
    metadata jsonb NOT NULL DEFAULT '{}'::jsonb,
    created_by uuid REFERENCES iam.app_user(id),
    created_at timestamptz NOT NULL DEFAULT now(),
    CHECK (storage_key IS NOT NULL OR relative_path IS NOT NULL),
    UNIQUE (storage_backend, storage_key, version)
);

CREATE TABLE storage.run_manifest (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    run_id uuid NOT NULL UNIQUE REFERENCES core.processing_run(id) ON DELETE CASCADE,
    artifact_id uuid REFERENCES storage.artifact(id),
    schema_version text NOT NULL,
    manifest jsonb NOT NULL,
    checksum_sha256 text NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now()
);

ALTER TABLE core.video_asset ADD CONSTRAINT video_asset_artifact_fk
    FOREIGN KEY (artifact_id) REFERENCES storage.artifact(id);
ALTER TABLE core.processing_run ADD CONSTRAINT processing_run_manifest_fk
    FOREIGN KEY (manifest_id) REFERENCES storage.run_manifest(id);
ALTER TABLE analysis.conflict_event ADD CONSTRAINT conflict_event_evidence_artifact_fk
    FOREIGN KEY (evidence_artifact_id) REFERENCES storage.artifact(id);

CREATE TABLE core.aerialdata_dataset (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    calibration_id uuid NOT NULL UNIQUE REFERENCES core.calibration_version(id) ON DELETE CASCADE,
    status text NOT NULL DEFAULT 'draft' CHECK (status IN ('draft', 'importing', 'ready', 'failed', 'superseded')),
    row_count bigint NOT NULL DEFAULT 0 CHECK (row_count >= 0),
    image_x_min integer,
    image_x_max integer,
    image_y_min integer,
    image_y_max integer,
    aerial_x_min integer,
    aerial_x_max integer,
    aerial_y_min integer,
    aerial_y_max integer,
    latitude_min double precision,
    latitude_max double precision,
    longitude_min double precision,
    longitude_max double precision,
    checksum_sha256 text,
    source_artifact_id uuid REFERENCES storage.artifact(id),
    metadata jsonb NOT NULL DEFAULT '{}'::jsonb,
    imported_at timestamptz,
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now(),
    CHECK (image_x_min IS NULL OR image_x_max IS NULL OR image_x_max >= image_x_min),
    CHECK (image_y_min IS NULL OR image_y_max IS NULL OR image_y_max >= image_y_min),
    CHECK (aerial_x_min IS NULL OR aerial_x_max IS NULL OR aerial_x_max >= aerial_x_min),
    CHECK (aerial_y_min IS NULL OR aerial_y_max IS NULL OR aerial_y_max >= aerial_y_min),
    CHECK (latitude_min IS NULL OR latitude_min BETWEEN -90 AND 90),
    CHECK (latitude_max IS NULL OR latitude_max BETWEEN -90 AND 90),
    CHECK (longitude_min IS NULL OR longitude_min BETWEEN -180 AND 180),
    CHECK (longitude_max IS NULL OR longitude_max BETWEEN -180 AND 180)
);

CREATE TABLE core.aerialdata (
    dataset_id uuid NOT NULL REFERENCES core.aerialdata_dataset(id) ON DELETE CASCADE,
    x integer NOT NULL,
    y integer NOT NULL,
    latitude double precision NOT NULL CHECK (latitude BETWEEN -90 AND 90),
    longitude double precision NOT NULL CHECK (longitude BETWEEN -180 AND 180),
    image_x integer NOT NULL CHECK (image_x >= 0),
    image_y integer NOT NULL CHECK (image_y >= 0),
    PRIMARY KEY (dataset_id, image_x, image_y)
);

CREATE INDEX aerialdata_dataset_aerial_xy_idx ON core.aerialdata (dataset_id, x, y);
CREATE INDEX aerialdata_dataset_lat_lon_idx ON core.aerialdata (dataset_id, latitude, longitude);
CREATE INDEX aerialdata_geographic_gix ON core.aerialdata USING gist (
    ST_SetSRID(ST_MakePoint(longitude, latitude), 4326)
);

CREATE OR REPLACE FUNCTION core.enforce_ready_calibration()
RETURNS trigger
LANGUAGE plpgsql
AS $$
DECLARE
    dataset_uuid uuid;
BEGIN
    IF NEW.status NOT IN ('approved', 'active') THEN
        RETURN NEW;
    END IF;

    IF NEW.lt_image_x IS NULL OR NEW.lt_image_y IS NULL OR
       NEW.lb_image_x IS NULL OR NEW.lb_image_y IS NULL OR
       NEW.rt_image_x IS NULL OR NEW.rt_image_y IS NULL OR
       NEW.rb_image_x IS NULL OR NEW.rb_image_y IS NULL OR
       NEW.lte_latitude IS NULL OR NEW.lte_longitude IS NULL OR
       NEW.lbe_latitude IS NULL OR NEW.lbe_longitude IS NULL OR
       NEW.rte_latitude IS NULL OR NEW.rte_longitude IS NULL OR
       NEW.rbe_latitude IS NULL OR NEW.rbe_longitude IS NULL THEN
        RAISE EXCEPTION 'approved/active calibration % requires LT/LB/RT/RB and LTE/LBE/RTE/RBE', NEW.id;
    END IF;

    SELECT id INTO dataset_uuid
    FROM core.aerialdata_dataset
    WHERE calibration_id = NEW.id AND status = 'ready';

    IF dataset_uuid IS NULL OR NOT EXISTS (
        SELECT 1 FROM core.aerialdata WHERE dataset_id = dataset_uuid
    ) THEN
        RAISE EXCEPTION 'approved/active calibration % requires one ready, non-empty aerialdata dataset', NEW.id;
    END IF;

    RETURN NEW;
END;
$$;

CREATE CONSTRAINT TRIGGER calibration_ready_dataset_ck
AFTER INSERT OR UPDATE OF status, lt_image_x, lt_image_y, lb_image_x, lb_image_y,
    rt_image_x, rt_image_y, rb_image_x, rb_image_y,
    lte_latitude, lte_longitude, lbe_latitude, lbe_longitude,
    rte_latitude, rte_longitude, rbe_latitude, rbe_longitude
ON core.calibration_version
DEFERRABLE INITIALLY DEFERRED
FOR EACH ROW EXECUTE FUNCTION core.enforce_ready_calibration();

CREATE TABLE reporting.site_analysis_period (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    site_id uuid NOT NULL REFERENCES core.site(id) ON DELETE CASCADE,
    name text NOT NULL,
    period daterange NOT NULL,
    total_video_seconds double precision NOT NULL DEFAULT 0,
    total_vehicle_count bigint NOT NULL DEFAULT 0,
    exposure jsonb NOT NULL DEFAULT '{}'::jsonb,
    status text NOT NULL DEFAULT 'draft' CHECK (status IN ('draft', 'calculated', 'approved', 'superseded')),
    calculated_at timestamptz,
    created_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (site_id, name)
);

CREATE TABLE reporting.site_analysis_period_run (
    period_id uuid NOT NULL REFERENCES reporting.site_analysis_period(id) ON DELETE CASCADE,
    run_id uuid NOT NULL REFERENCES core.processing_run(id),
    included boolean NOT NULL DEFAULT true,
    exclusion_reason text,
    PRIMARY KEY (period_id, run_id)
);

CREATE TABLE reporting.site_metric_summary (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    period_id uuid NOT NULL REFERENCES reporting.site_analysis_period(id) ON DELETE CASCADE,
    metric_version_id uuid NOT NULL REFERENCES analysis.metric_version(id),
    time_bucket text,
    vehicle_class integer,
    event_count bigint NOT NULL DEFAULT 0,
    conflict_rate_per_1000_vehicles double precision,
    distribution jsonb NOT NULL DEFAULT '{}'::jsonb,
    trend jsonb NOT NULL DEFAULT '{}'::jsonb,
    hotspot geometry,
    metadata jsonb NOT NULL DEFAULT '{}'::jsonb
);

CREATE TABLE reporting.long_term_report (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    site_id uuid NOT NULL REFERENCES core.site(id) ON DELETE CASCADE,
    period_id uuid REFERENCES reporting.site_analysis_period(id),
    version integer NOT NULL CHECK (version > 0),
    status text NOT NULL DEFAULT 'draft' CHECK (status IN ('draft', 'review', 'approved', 'published', 'superseded')),
    data_cutoff_at timestamptz NOT NULL,
    version_boundaries jsonb NOT NULL DEFAULT '{}'::jsonb,
    json_artifact_id uuid REFERENCES storage.artifact(id),
    html_artifact_id uuid REFERENCES storage.artifact(id),
    pdf_artifact_id uuid REFERENCES storage.artifact(id),
    approved_by uuid REFERENCES iam.app_user(id),
    approved_at timestamptz,
    created_by uuid REFERENCES iam.app_user(id),
    created_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (site_id, version)
);

CREATE TABLE reporting.recommendation (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    report_id uuid NOT NULL REFERENCES reporting.long_term_report(id) ON DELETE CASCADE,
    recommendation_type text NOT NULL,
    problem_statement text NOT NULL,
    evidence jsonb NOT NULL DEFAULT '[]'::jsonb,
    related_metrics jsonb NOT NULL DEFAULT '[]'::jsonb,
    measure text NOT NULL,
    expected_effect text,
    priority text CHECK (priority IN ('low', 'medium', 'high', 'critical')),
    source text NOT NULL CHECK (source IN ('ai', 'human', 'hybrid')),
    status text NOT NULL DEFAULT 'draft' CHECK (status IN ('draft', 'approved', 'rejected', 'implemented')),
    approved_by uuid REFERENCES iam.app_user(id),
    approved_at timestamptz,
    created_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE review.review_task (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    workspace_id uuid NOT NULL REFERENCES iam.workspace(id),
    object_type text NOT NULL CHECK (object_type IN ('calibration', 'track', 'kinematics', 'conflict', 'metric', 'run', 'report', 'recommendation')),
    object_id uuid NOT NULL,
    status text NOT NULL DEFAULT 'open' CHECK (status IN ('open', 'assigned', 'completed', 'cancelled')),
    assigned_to uuid REFERENCES iam.app_user(id),
    due_at timestamptz,
    created_by uuid REFERENCES iam.app_user(id),
    created_at timestamptz NOT NULL DEFAULT now(),
    completed_at timestamptz
);

CREATE TABLE review.review_decision (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    task_id uuid NOT NULL REFERENCES review.review_task(id) ON DELETE CASCADE,
    decision text NOT NULL CHECK (decision IN ('approved', 'changes_requested', 'rejected')),
    reason text,
    details jsonb NOT NULL DEFAULT '{}'::jsonb,
    reviewer_id uuid NOT NULL REFERENCES iam.app_user(id),
    reviewed_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE audit.audit_event (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    workspace_id uuid REFERENCES iam.workspace(id),
    actor_user_id uuid REFERENCES iam.app_user(id),
    actor_type text NOT NULL DEFAULT 'user' CHECK (actor_type IN ('user', 'worker', 'system', 'migration')),
    action text NOT NULL,
    object_type text NOT NULL,
    object_id text,
    before_summary jsonb,
    after_summary jsonb,
    ip_address inet,
    request_id text,
    created_at timestamptz NOT NULL DEFAULT now()
);

CREATE INDEX workspace_member_user_idx ON iam.workspace_member (user_id);
CREATE INDEX site_workspace_status_idx ON core.site (workspace_id, status);
CREATE INDEX site_location_gix ON core.site USING gist (location);
CREATE INDEX project_site_date_idx ON core.project (site_id, survey_date DESC);
CREATE INDEX processing_run_project_status_idx ON core.processing_run (project_id, status, queued_at DESC);
CREATE INDEX run_stage_run_sequence_idx ON core.run_stage (run_id, sequence, attempt);
CREATE INDEX raw_track_frame_idx ON tracking.raw_track_sample (run_id, frame_number);
CREATE INDEX raw_track_geographic_gix ON tracking.raw_track_sample USING gist (geographic_position);
CREATE INDEX normalized_sample_frame_idx ON tracking.normalized_track_sample (run_id, frame_number);
CREATE INDEX normalized_sample_geographic_gix ON tracking.normalized_track_sample USING gist (geographic_position);
CREATE INDEX kinematics_sample_run_frame_idx ON analysis.kinematics_sample (run_id, frame_number);
CREATE INDEX conflict_event_run_time_idx ON analysis.conflict_event (run_id, critical_time_seconds);
CREATE INDEX conflict_event_geographic_gix ON analysis.conflict_event USING gist (geographic_position);
CREATE INDEX conflict_metric_sample_event_time_idx ON analysis.conflict_metric_sample (event_id, time_seconds);
CREATE INDEX artifact_run_type_idx ON storage.artifact (run_id, artifact_type, available);
CREATE INDEX artifact_site_project_idx ON storage.artifact (site_id, project_id);
CREATE INDEX artifact_checksum_idx ON storage.artifact (checksum_sha256);
CREATE INDEX site_metric_period_metric_idx ON reporting.site_metric_summary (period_id, metric_version_id);
CREATE INDEX site_metric_hotspot_gix ON reporting.site_metric_summary USING gist (hotspot);
CREATE INDEX review_task_assignee_status_idx ON review.review_task (assigned_to, status);
CREATE INDEX audit_workspace_created_idx ON audit.audit_event (workspace_id, created_at DESC);
CREATE INDEX audit_object_idx ON audit.audit_event (object_type, object_id, created_at DESC);

INSERT INTO public._systeminfo (config_key, config_value, category, description)
VALUES
    ('root_path', '"/home/eric/data"'::jsonb, 'storage', '本機資料根目錄'),
    ('trans_directory', '"trans"'::jsonb, 'storage', '案例資料目錄名稱'),
    ('system_timezone', '"Asia/Taipei"'::jsonb, 'system', '系統顯示與排程預設時區'),
    ('signed_url_ttl_seconds', '900'::jsonb, 'storage', '短效下載或上傳 URL 秒數'),
    ('worker_gpu_concurrency', '1'::jsonb, 'processing', 'GPU worker 同時執行數'),
    ('artifact_backend', '"local"'::jsonb, 'storage', '大型檔案儲存後端'),
    ('report_formats', '["json", "pdf", "csv"]'::jsonb, 'reporting', '允許的正式報告格式')
ON CONFLICT (config_key) DO NOTHING;

INSERT INTO analysis.metric_definition
    (code, name, unit, danger_direction, source_system, validation_status, description)
VALUES
    ('TTC', 'Time to Collision', 's', 'lower', 'multiple', 'draft', '碰撞時間'),
    ('PET', 'Post-Encroachment Time', 's', 'lower', 'multiple', 'draft', '後侵入時間'),
    ('PPET', 'Predictive Post-Encroachment Time', 's', 'lower', 'multiple', 'draft', '預測後侵入時間'),
    ('DRAC', 'Deceleration Rate to Avoid a Crash', 'm/s²', 'higher', 'multiple', 'draft', '避免碰撞所需減速度'),
    ('MDRAC', 'Modified DRAC', 'm/s²', 'higher', 'multiple', 'draft', '含反應時間的修正 DRAC'),
    ('BR', 'Brake Rate', 'm/s²', 'higher', 'sumo', 'draft', '煞車率'),
    ('SGAP', 'Space Gap', 'm', 'lower', 'sumo', 'draft', '空間間距'),
    ('TGAP', 'Time Gap', 's', 'lower', 'sumo', 'draft', '時間車頭距')
ON CONFLICT (code) DO NOTHING;

COMMIT;
