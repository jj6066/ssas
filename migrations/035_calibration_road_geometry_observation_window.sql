-- Separate fixed calibration road geometry from the mutable observation window.
BEGIN;

CREATE TABLE IF NOT EXISTS core.road_geometry (
    calibration_id uuid PRIMARY KEY REFERENCES core.calibration_version(id) ON DELETE CASCADE,
    site_id uuid NOT NULL REFERENCES core.site(id) ON DELETE CASCADE,
    direction_definition text NOT NULL DEFAULT 'lb_rb_to_lt_rt_is_up'
        CHECK (direction_definition = 'lb_rb_to_lt_rt_is_up'),
    source text NOT NULL DEFAULT 'calibration_stage',
    metadata jsonb NOT NULL DEFAULT '{}'::jsonb,
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS core.road_lane_geometry (
    calibration_id uuid NOT NULL REFERENCES core.road_geometry(calibration_id) ON DELETE CASCADE,
    lane_key text NOT NULL,
    name text NOT NULL,
    direction_key text CHECK (direction_key IS NULL OR direction_key IN ('up', 'down')),
    sumo_lane_id text,
    polygon geometry(Polygon),
    centerline geometry(LineString),
    sort_order integer NOT NULL DEFAULT 0,
    metadata jsonb NOT NULL DEFAULT '{}'::jsonb,
    PRIMARY KEY (calibration_id, lane_key),
    CHECK (polygon IS NULL OR ST_SRID(polygon) = 0),
    CHECK (centerline IS NULL OR ST_SRID(centerline) = 0)
);

-- Result rows keep the line geometry they actually used even after the
-- mutable observation window is overwritten.
ALTER TABLE analysis.traffic_line_crossing
    ADD COLUMN IF NOT EXISTS detection_line_snapshot jsonb;

UPDATE analysis.traffic_line_crossing AS crossing
SET detection_line_snapshot=jsonb_build_object(
    'id',line.id,
    'key',line.line_key,
    'name',line.name,
    'type',line.line_type,
    'direction',line.direction_mode,
    'geometry',ST_AsGeoJSON(line.line)::jsonb
)
FROM analysis.traffic_detection_line AS line
WHERE line.id=crossing.detection_line_id
  AND crossing.detection_line_snapshot IS NULL;

ALTER TABLE analysis.traffic_line_crossing
    DROP CONSTRAINT IF EXISTS traffic_line_crossing_detection_line_id_fkey;
ALTER TABLE analysis.traffic_line_crossing
    ALTER COLUMN detection_line_id DROP NOT NULL;
ALTER TABLE analysis.traffic_line_crossing
    ADD CONSTRAINT traffic_line_crossing_detection_line_id_fkey
    FOREIGN KEY (detection_line_id)
    REFERENCES analysis.traffic_detection_line(id) ON DELETE SET NULL;

CREATE OR REPLACE FUNCTION analysis.snapshot_traffic_detection_line()
RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF NEW.detection_line_snapshot IS NULL AND NEW.detection_line_id IS NOT NULL THEN
        SELECT jsonb_build_object(
            'id',line.id,
            'key',line.line_key,
            'name',line.name,
            'type',line.line_type,
            'direction',line.direction_mode,
            'geometry',ST_AsGeoJSON(line.line)::jsonb
        ) INTO NEW.detection_line_snapshot
        FROM analysis.traffic_detection_line AS line
        WHERE line.id=NEW.detection_line_id;
    END IF;
    RETURN NEW;
END;
$$;

DROP TRIGGER IF EXISTS traffic_line_crossing_snapshot_trg
    ON analysis.traffic_line_crossing;
CREATE TRIGGER traffic_line_crossing_snapshot_trg
BEFORE INSERT OR UPDATE OF detection_line_id
ON analysis.traffic_line_crossing
FOR EACH ROW EXECUTE FUNCTION analysis.snapshot_traffic_detection_line();

-- Preserve the observation window actually referenced by an existing result.
-- If none is referenced, preserve the current/latest row.
CREATE TEMP TABLE observation_window_keep ON COMMIT DROP AS
SELECT id,site_id,calibration_id
FROM (
    SELECT geometry.id,geometry.site_id,geometry.calibration_id,
           row_number() OVER (
               PARTITION BY geometry.site_id,geometry.calibration_id
               ORDER BY EXISTS (
                   SELECT 1 FROM analysis.traffic_analysis_run AS run
                   WHERE run.geometry_version_id=geometry.id
               ) DESC,
               (geometry.status='active') DESC,
               geometry.version DESC
           ) AS rank
    FROM analysis.traffic_geometry_version AS geometry
) AS ranked
WHERE rank=1;

INSERT INTO core.road_geometry (calibration_id,site_id,source,metadata)
SELECT keep.calibration_id,keep.site_id,'migrated_existing_geometry',
       jsonb_build_object(
           'recognition_status','fixed_existing_project_data',
           'migrated_from','analysis.traffic_lane_geometry'
       )
FROM observation_window_keep AS keep
ON CONFLICT (calibration_id) DO UPDATE
SET site_id=excluded.site_id,updated_at=now();

INSERT INTO core.road_lane_geometry (
    calibration_id,lane_key,name,direction_key,sumo_lane_id,
    polygon,centerline,sort_order,metadata
)
SELECT keep.calibration_id,lane.lane_key,lane.name,
       CASE lane.direction_key
           WHEN 'aerial_y_decreasing' THEN 'up'
           WHEN 'aerial_y_increasing' THEN 'down'
           ELSE lane.direction_key
       END,
       lane.sumo_lane_id,lane.polygon,lane.centerline,lane.sort_order,
       lane.metadata || jsonb_build_object('fixed_at_calibration_stage',true)
FROM observation_window_keep AS keep
JOIN analysis.traffic_lane_geometry AS lane ON lane.geometry_version_id=keep.id
ON CONFLICT (calibration_id,lane_key) DO UPDATE
SET name=excluded.name,
    direction_key=excluded.direction_key,
    sumo_lane_id=excluded.sumo_lane_id,
    polygon=excluded.polygon,
    centerline=excluded.centerline,
    sort_order=excluded.sort_order,
    metadata=excluded.metadata;

-- Delete only redundant window rows.  The retained row keeps historical result FKs valid.
DELETE FROM analysis.traffic_geometry_version AS geometry
WHERE NOT EXISTS (SELECT 1 FROM observation_window_keep AS keep WHERE keep.id=geometry.id);

UPDATE analysis.traffic_geometry_version AS geometry
SET version=1,
    status='active',
    name=site.name || '觀測窗口',
    direction_labels='{"up":"上行","down":"下行"}'::jsonb,
    parameters=(geometry.parameters
        - 'stop_speed_mps'
        - 'minimum_stop_seconds'
        - 'stop_maximum_gap_seconds'
        - 'resume_speed_mps'
        - 'minimum_resume_seconds'
        - 'free_flow_travel_time_seconds'
        - 'minimum_direction_displacement_m')
        || jsonb_build_object(
            'lane_count',(SELECT count(*) FROM core.road_lane_geometry AS lane
                          WHERE lane.calibration_id=geometry.calibration_id)
        ),
    activated_at=now()
FROM core.site AS site
WHERE site.id=geometry.site_id;

CREATE UNIQUE INDEX IF NOT EXISTS traffic_geometry_one_current_uq
    ON analysis.traffic_geometry_version (site_id,calibration_id);

ALTER TABLE analysis.traffic_detection_line
    DROP CONSTRAINT IF EXISTS traffic_detection_line_direction_mode_check;

UPDATE analysis.traffic_detection_line
SET direction_mode=CASE direction_mode
    WHEN 'aerial_y_decreasing' THEN 'up'
    WHEN 'aerial_y_increasing' THEN 'down'
    ELSE direction_mode
END;

ALTER TABLE analysis.traffic_detection_line
    ADD CONSTRAINT traffic_detection_line_direction_mode_check
    CHECK (direction_mode IN ('both','up','down'));

UPDATE analysis.traffic_analysis_area AS area
SET name=site.name || '分析區'
FROM analysis.traffic_geometry_version AS geometry,core.site AS site
WHERE area.geometry_version_id=geometry.id
  AND geometry.site_id=site.id
  AND area.area_type='spatial';

UPDATE analysis.vehicle_operation_summary SET direction_key='up' WHERE direction_key='aerial_y_decreasing';
UPDATE analysis.vehicle_operation_summary SET direction_key='down' WHERE direction_key='aerial_y_increasing';
UPDATE analysis.traffic_interval_summary SET direction_key='up' WHERE direction_key='aerial_y_decreasing';
UPDATE analysis.traffic_interval_summary SET direction_key='down' WHERE direction_key='aerial_y_increasing';
UPDATE analysis.traffic_line_crossing SET direction_key='up' WHERE direction_key='aerial_y_decreasing';
UPDATE analysis.traffic_line_crossing SET direction_key='down' WHERE direction_key='aerial_y_increasing';
UPDATE analysis.hard_braking_event SET direction_key='up' WHERE direction_key='aerial_y_decreasing';
UPDATE analysis.hard_braking_event SET direction_key='down' WHERE direction_key='aerial_y_increasing';
UPDATE analysis.hard_acceleration_event SET direction_key='up' WHERE direction_key='aerial_y_decreasing';
UPDATE analysis.hard_acceleration_event SET direction_key='down' WHERE direction_key='aerial_y_increasing';
UPDATE analysis.traffic_spatial_cell SET direction_key='up' WHERE direction_key='aerial_y_decreasing';
UPDATE analysis.traffic_spatial_cell SET direction_key='down' WHERE direction_key='aerial_y_increasing';

-- Lane geometry no longer belongs to the observation window.
DELETE FROM analysis.traffic_lane_geometry;

GRANT SELECT ON core.road_geometry,core.road_lane_geometry TO ssas_api;
GRANT DELETE ON analysis.traffic_detection_line,analysis.traffic_analysis_area TO ssas_api;
GRANT UPDATE (
    status,attempt,max_attempts,parameters,queued_at,started_at,finished_at,
    heartbeat_at,lease_expires_at,worker_id,error_summary,result_summary,updated_at
) ON core.analysis_job TO ssas_api;
GRANT UPDATE (status,error_summary,finished_at,parameters)
    ON core.processing_run TO ssas_api;

COMMIT;
