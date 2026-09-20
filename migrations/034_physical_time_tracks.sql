-- Versioned physical-time bases and immutable post-verify vehicle trajectories.
BEGIN;

CREATE TABLE IF NOT EXISTS core.video_time_basis (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    video_asset_id uuid NOT NULL REFERENCES core.video_asset(id) ON DELETE RESTRICT,
    version integer NOT NULL CHECK (version > 0),
    supersedes_id uuid REFERENCES core.video_time_basis(id) ON DELETE RESTRICT,
    status text NOT NULL CHECK (status IN ('candidate', 'confirmed', 'rejected', 'superseded')),
    source_kind text NOT NULL CHECK (
        source_kind IN ('burned_in_video_clock', 'user_supplied_capture_interval')
    ),
    mapping_kind text NOT NULL CHECK (
        mapping_kind IN ('linear_interval', 'piecewise_clock_anchors')
    ),
    video_checksum_sha256 text NOT NULL,
    actual_start_at timestamptz NOT NULL,
    actual_end_at timestamptz NOT NULL,
    actual_elapsed_seconds double precision NOT NULL CHECK (actual_elapsed_seconds > 0),
    decoded_frame_count bigint NOT NULL CHECK (decoded_frame_count >= 2),
    seconds_per_frame double precision NOT NULL CHECK (seconds_per_frame > 0),
    container_duration_seconds double precision CHECK (
        container_duration_seconds IS NULL OR container_duration_seconds > 0
    ),
    video_declared_fps double precision CHECK (
        video_declared_fps IS NULL OR video_declared_fps > 0
    ),
    time_scale_ratio double precision CHECK (
        time_scale_ratio IS NULL OR time_scale_ratio > 0
    ),
    uncertainty_seconds double precision NOT NULL DEFAULT 0 CHECK (uncertainty_seconds >= 0),
    ocr_evidence jsonb NOT NULL DEFAULT '{}'::jsonb,
    confirmed_by uuid REFERENCES iam.app_user(id),
    confirmed_at timestamptz,
    created_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (video_asset_id, version),
    CHECK (actual_end_at > actual_start_at),
    CHECK (
        (source_kind = 'burned_in_video_clock' AND mapping_kind = 'piecewise_clock_anchors')
        OR
        (source_kind = 'user_supplied_capture_interval' AND mapping_kind = 'linear_interval')
    ),
    CHECK (
        abs(
            actual_elapsed_seconds
            - extract(epoch FROM (actual_end_at - actual_start_at))
        ) <= greatest(1e-9, actual_elapsed_seconds * 1e-9)
    ),
    CHECK (
        abs(
            seconds_per_frame
            - actual_elapsed_seconds / (decoded_frame_count - 1)
        ) <= greatest(1e-12, seconds_per_frame * 1e-9)
    ),
    CHECK (
        time_scale_ratio IS NULL
        OR container_duration_seconds IS NULL
        OR abs(
            time_scale_ratio
            - actual_elapsed_seconds / container_duration_seconds
        ) <= greatest(1e-12, time_scale_ratio * 1e-9)
    ),
    CHECK (
        status <> 'confirmed'
        OR (confirmed_by IS NOT NULL AND confirmed_at IS NOT NULL)
    )
);

CREATE UNIQUE INDEX IF NOT EXISTS video_time_basis_one_confirmed_idx
    ON core.video_time_basis (video_asset_id)
    WHERE status = 'confirmed';

CREATE TABLE IF NOT EXISTS core.video_time_anchor (
    time_basis_id uuid NOT NULL
        REFERENCES core.video_time_basis(id) ON DELETE RESTRICT,
    frame_number bigint NOT NULL CHECK (frame_number >= 0),
    physical_timestamp timestamptz NOT NULL,
    confidence double precision CHECK (confidence IS NULL OR confidence BETWEEN 0 AND 1),
    evidence jsonb NOT NULL DEFAULT '{}'::jsonb,
    PRIMARY KEY (time_basis_id, frame_number),
    UNIQUE (time_basis_id, physical_timestamp)
);

CREATE TABLE IF NOT EXISTS tracking.physical_track_run (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    run_id uuid NOT NULL REFERENCES core.processing_run(id) ON DELETE RESTRICT,
    time_basis_id uuid NOT NULL REFERENCES core.video_time_basis(id) ON DELETE RESTRICT,
    version integer NOT NULL CHECK (version > 0),
    status text NOT NULL CHECK (status IN ('running', 'succeeded', 'failed')),
    source_checksum_sha256 text NOT NULL,
    parameters jsonb NOT NULL DEFAULT '{}'::jsonb,
    summary jsonb NOT NULL DEFAULT '{}'::jsonb,
    started_at timestamptz NOT NULL DEFAULT now(),
    finished_at timestamptz,
    error_summary text,
    UNIQUE (run_id, version),
    UNIQUE (run_id, time_basis_id),
    UNIQUE (id, run_id, time_basis_id)
);

CREATE TABLE IF NOT EXISTS tracking.physical_track_sample (
    physical_track_run_id uuid NOT NULL,
    run_id uuid NOT NULL,
    time_basis_id uuid NOT NULL REFERENCES core.video_time_basis(id) ON DELETE RESTRICT,
    vehicle_id bigint NOT NULL,
    frame_number bigint NOT NULL CHECK (frame_number >= 0),
    media_time_seconds double precision CHECK (media_time_seconds IS NULL OR media_time_seconds >= 0),
    physical_time_seconds double precision NOT NULL CHECK (physical_time_seconds >= 0),
    physical_timestamp timestamptz NOT NULL,
    aerial_x_m double precision NOT NULL,
    aerial_y_m double precision NOT NULL,
    source_kind text NOT NULL,
    synthetic boolean NOT NULL,
    quality_flags jsonb NOT NULL DEFAULT '[]'::jsonb,
    PRIMARY KEY (physical_track_run_id, vehicle_id, frame_number),
    FOREIGN KEY (physical_track_run_id, run_id, time_basis_id)
        REFERENCES tracking.physical_track_run(id, run_id, time_basis_id)
        ON DELETE RESTRICT,
    FOREIGN KEY (run_id, vehicle_id, frame_number)
        REFERENCES tracking.normalized_track_sample(run_id, vehicle_id, frame_number)
        ON DELETE RESTRICT
);

CREATE INDEX IF NOT EXISTS physical_track_sample_vehicle_time_idx
    ON tracking.physical_track_sample
    (physical_track_run_id, vehicle_id, physical_time_seconds);

CREATE INDEX IF NOT EXISTS physical_track_sample_timestamp_idx
    ON tracking.physical_track_sample (physical_track_run_id, physical_timestamp);

CREATE TABLE IF NOT EXISTS tracking.physical_kinematics_run (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    physical_track_run_id uuid NOT NULL
        REFERENCES tracking.physical_track_run(id) ON DELETE RESTRICT,
    version integer NOT NULL CHECK (version > 0),
    status text NOT NULL CHECK (status IN ('running', 'succeeded', 'failed')),
    source_checksum_sha256 text NOT NULL,
    formula_version text NOT NULL,
    parameters jsonb NOT NULL DEFAULT '{}'::jsonb,
    summary jsonb NOT NULL DEFAULT '{}'::jsonb,
    started_at timestamptz NOT NULL DEFAULT now(),
    finished_at timestamptz,
    error_summary text,
    UNIQUE (physical_track_run_id, version),
    UNIQUE (id, physical_track_run_id)
);

CREATE TABLE IF NOT EXISTS tracking.physical_kinematics_sample (
    physical_kinematics_run_id uuid NOT NULL,
    physical_track_run_id uuid NOT NULL,
    vehicle_id bigint NOT NULL,
    frame_number bigint NOT NULL CHECK (frame_number >= 0),
    physical_time_seconds double precision NOT NULL CHECK (physical_time_seconds >= 0),
    x_smooth_m double precision NOT NULL,
    y_smooth_m double precision NOT NULL,
    vx_mps double precision,
    vy_mps double precision,
    speed_mps double precision CHECK (speed_mps IS NULL OR speed_mps >= 0),
    ax_mps2 double precision,
    ay_mps2 double precision,
    acceleration_mps2 double precision CHECK (
        acceleration_mps2 IS NULL OR acceleration_mps2 >= 0
    ),
    longitudinal_acceleration_mps2 double precision,
    heading_rad double precision,
    derivative_valid boolean NOT NULL,
    quality_flags jsonb NOT NULL DEFAULT '[]'::jsonb,
    PRIMARY KEY (physical_kinematics_run_id, vehicle_id, frame_number),
    FOREIGN KEY (physical_kinematics_run_id, physical_track_run_id)
        REFERENCES tracking.physical_kinematics_run(id, physical_track_run_id)
        ON DELETE RESTRICT,
    FOREIGN KEY (physical_track_run_id, vehicle_id, frame_number)
        REFERENCES tracking.physical_track_sample(
            physical_track_run_id, vehicle_id, frame_number
        ) ON DELETE RESTRICT
);

CREATE INDEX IF NOT EXISTS physical_kinematics_sample_vehicle_time_idx
    ON tracking.physical_kinematics_sample
    (physical_kinematics_run_id, vehicle_id, physical_time_seconds);

-- Traffic-operation summaries may be derived from either the legacy
-- frame/FPS kinematics or the new physical-time kinematics.  Existing rows
-- remain attached to their original legacy source; new rows must select
-- exactly one immutable source.
ALTER TABLE analysis.traffic_analysis_run
    ADD COLUMN IF NOT EXISTS physical_kinematics_run_id uuid
        REFERENCES tracking.physical_kinematics_run(id) ON DELETE RESTRICT;

ALTER TABLE analysis.traffic_analysis_run
    ALTER COLUMN kinematics_run_id DROP NOT NULL;

ALTER TABLE analysis.traffic_analysis_run
    DROP CONSTRAINT IF EXISTS traffic_analysis_one_kinematics_source_ck;

ALTER TABLE analysis.traffic_analysis_run
    ADD CONSTRAINT traffic_analysis_one_kinematics_source_ck
    CHECK (num_nonnulls(kinematics_run_id, physical_kinematics_run_id) = 1);

CREATE INDEX IF NOT EXISTS traffic_analysis_physical_kinematics_idx
    ON analysis.traffic_analysis_run (physical_kinematics_run_id)
    WHERE physical_kinematics_run_id IS NOT NULL;

COMMENT ON TABLE core.video_time_basis IS
    'Versioned confirmed mapping from decoded source-video frames to real elapsed camera time.';
COMMENT ON TABLE core.video_time_anchor IS
    'Immutable burned-in-clock observations used for piecewise frame-to-physical-time mapping.';
COMMENT ON TABLE tracking.physical_track_run IS
    'Immutable post-verify publication that adds physical time without changing tracking identity or position.';
COMMENT ON COLUMN tracking.physical_track_sample.media_time_seconds IS
    'Container/player time used only for media seeking; never used as formal physical time.';
COMMENT ON COLUMN tracking.physical_track_sample.physical_time_seconds IS
    'Elapsed real-world time from the confirmed time basis, used by formal calculations.';
COMMENT ON TABLE tracking.physical_kinematics_run IS
    'Immutable variable-time kinematics version derived from one physical-track publication.';
COMMENT ON TABLE tracking.physical_kinematics_sample IS
    'Velocity and acceleration calculated from physical time rather than container FPS.';
COMMENT ON COLUMN analysis.traffic_analysis_run.physical_kinematics_run_id IS
    'Immutable physical-time kinematics source; mutually exclusive with legacy kinematics_run_id.';

GRANT SELECT, INSERT ON core.video_time_basis TO ssas_api;
GRANT UPDATE (status) ON core.video_time_basis TO ssas_api;
GRANT SELECT, INSERT ON core.video_time_anchor TO ssas_api;
GRANT SELECT, INSERT ON tracking.physical_track_run, tracking.physical_track_sample TO ssas_api;
GRANT SELECT, INSERT ON tracking.physical_kinematics_run,
    tracking.physical_kinematics_sample TO ssas_api;
GRANT UPDATE (status, summary, finished_at, error_summary)
    ON tracking.physical_track_run TO ssas_api;
GRANT UPDATE (status, summary, finished_at, error_summary)
    ON tracking.physical_kinematics_run TO ssas_api;
REVOKE INSERT ON analysis.traffic_analysis_run FROM ssas_api;
GRANT SELECT ON analysis.traffic_analysis_run TO ssas_api;

COMMIT;
