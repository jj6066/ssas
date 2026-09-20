-- Auditable road-section speed methodology.
-- Primary speed is complete-traversal space mean; signal delay is retained.
BEGIN;

ALTER TABLE analysis.vehicle_operation_summary
    ADD COLUMN IF NOT EXISTS reference_distance_m double precision,
    ADD COLUMN IF NOT EXISTS travel_speed_mps double precision,
    ADD COLUMN IF NOT EXISTS trip_moving_time_seconds double precision,
    ADD COLUMN IF NOT EXISTS trip_stopped_time_seconds double precision,
    ADD COLUMN IF NOT EXISTS running_speed_mps double precision,
    ADD COLUMN IF NOT EXISTS eligible_for_speed boolean NOT NULL DEFAULT false,
    ADD COLUMN IF NOT EXISTS speed_exclusion_reason text,
    ADD COLUMN IF NOT EXISTS travel_time_modified_z double precision;

CREATE TABLE IF NOT EXISTS analysis.vehicle_stop_episode (
    traffic_analysis_run_id uuid NOT NULL
        REFERENCES analysis.traffic_analysis_run(id) ON DELETE CASCADE,
    run_id uuid NOT NULL,
    vehicle_id bigint NOT NULL,
    sequence_number integer NOT NULL CHECK (sequence_number > 0),
    begin_time_seconds double precision NOT NULL CHECK (begin_time_seconds >= 0),
    end_time_seconds double precision NOT NULL CHECK (end_time_seconds >= begin_time_seconds),
    duration_seconds double precision NOT NULL CHECK (duration_seconds >= 0),
    centroid_x_m double precision,
    centroid_y_m double precision,
    classification text NOT NULL CHECK (
        classification IN ('traffic_control_or_congestion', 'long_dwell_non_traffic')
    ),
    included_in_travel_speed boolean NOT NULL,
    evidence jsonb NOT NULL DEFAULT '{}'::jsonb,
    PRIMARY KEY (traffic_analysis_run_id, vehicle_id, sequence_number),
    FOREIGN KEY (run_id, vehicle_id)
        REFERENCES tracking.normalized_track(run_id, vehicle_id) ON DELETE CASCADE
);

ALTER TABLE analysis.traffic_line_crossing
    ADD COLUMN IF NOT EXISTS crossing_speed_mps double precision;

ALTER TABLE analysis.traffic_interval_summary
    ADD COLUMN IF NOT EXISTS eligible_trip_count bigint NOT NULL DEFAULT 0,
    ADD COLUMN IF NOT EXISTS running_speed_mps double precision,
    ADD COLUMN IF NOT EXISTS sample_exposure_mean_speed_mps double precision,
    ADD COLUMN IF NOT EXISTS speed_method text NOT NULL DEFAULT 'legacy_sample_mean';

CREATE INDEX IF NOT EXISTS vehicle_operation_speed_eligibility_idx
    ON analysis.vehicle_operation_summary
    (traffic_analysis_run_id, eligible_for_speed, direction_key);
CREATE INDEX IF NOT EXISTS vehicle_stop_episode_classification_idx
    ON analysis.vehicle_stop_episode
    (traffic_analysis_run_id, classification, duration_seconds DESC);

COMMENT ON COLUMN analysis.vehicle_operation_summary.travel_speed_mps IS
    'Reference-line distance divided by entry-to-exit travel time; includes signal and congestion delay.';
COMMENT ON COLUMN analysis.vehicle_operation_summary.running_speed_mps IS
    'Reference-line distance divided by entry-to-exit time above the configured stop threshold.';
COMMENT ON COLUMN analysis.vehicle_operation_summary.eligible_for_speed IS
    'True only for a complete reference traversal without classified non-traffic dwell.';
COMMENT ON COLUMN analysis.vehicle_operation_summary.travel_time_modified_z IS
    'Robust log-travel-time QA score; the score alone does not exclude a traversal.';
COMMENT ON COLUMN analysis.traffic_interval_summary.mean_speed_mps IS
    'For methodology v2 rows, distance-weighted space mean of eligible trips entering in the interval.';
COMMENT ON COLUMN analysis.traffic_interval_summary.sample_exposure_mean_speed_mps IS
    'Diagnostic vehicle-time/sample mean; not the road-section headline speed.';

GRANT SELECT ON
    analysis.vehicle_stop_episode TO ssas_api;

COMMIT;
