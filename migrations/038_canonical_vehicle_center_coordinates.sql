-- Preserve the calibrated detection anchor and add the vehicle-centre layer
-- consumed by TTC and observed Conflict Point geometry.
BEGIN;

ALTER TABLE tracking.physical_kinematics_sample
    ADD COLUMN IF NOT EXISTS center_x_m double precision,
    ADD COLUMN IF NOT EXISTS center_y_m double precision;

WITH ranked AS (
    SELECT sample.*,
           row_number() OVER (
               PARTITION BY physical_kinematics_run_id,vehicle_id
               ORDER BY frame_number
           ) AS first_rank,
           row_number() OVER (
               PARTITION BY physical_kinematics_run_id,vehicle_id
               ORDER BY frame_number DESC
           ) AS last_rank,
           count(*) OVER (
               PARTITION BY physical_kinematics_run_id,vehicle_id
           ) AS sample_count
    FROM tracking.physical_kinematics_sample AS sample
    WHERE sample.derivative_valid
), endpoints AS (
    SELECT physical_kinematics_run_id,vehicle_id,
           percentile_cont(0.5) WITHIN GROUP (ORDER BY bottom_center_x_m)
               FILTER (WHERE first_rank <= least(10,greatest(1,(sample_count / 4)::integer))) AS first_x,
           percentile_cont(0.5) WITHIN GROUP (ORDER BY bottom_center_y_m)
               FILTER (WHERE first_rank <= least(10,greatest(1,(sample_count / 4)::integer))) AS first_y,
           percentile_cont(0.5) WITHIN GROUP (ORDER BY bottom_center_x_m)
               FILTER (WHERE last_rank <= least(10,greatest(1,(sample_count / 4)::integer))) AS last_x,
           percentile_cont(0.5) WITHIN GROUP (ORDER BY bottom_center_y_m)
               FILTER (WHERE last_rank <= least(10,greatest(1,(sample_count / 4)::integer))) AS last_y
    FROM ranked
    GROUP BY physical_kinematics_run_id,vehicle_id
), reference AS (
    SELECT endpoints.*,
           last_x-first_x AS dx,
           last_y-first_y AS dy,
           sqrt(power(last_x-first_x,2)+power(last_y-first_y,2)) AS magnitude
    FROM endpoints
), offsets AS (
    SELECT reference.physical_kinematics_run_id,reference.vehicle_id,
           CASE track.class_id
               WHEN 2 THEN 4.5 WHEN 3 THEN 2.1
               WHEN 5 THEN 12.0 WHEN 7 THEN 8.0
           END AS length_m,
           reference.dx,reference.dy,reference.magnitude,
           CASE WHEN reference.dy >= 0 THEN -1.0 ELSE 1.0 END AS centre_sign
    FROM reference
    JOIN tracking.physical_kinematics_run AS kinematics
      ON kinematics.id=reference.physical_kinematics_run_id
    JOIN tracking.physical_track_run AS physical_track
      ON physical_track.id=kinematics.physical_track_run_id
    JOIN tracking.normalized_track AS track
      ON track.run_id=physical_track.run_id AND track.vehicle_id=reference.vehicle_id
    WHERE track.class_id IN (2,3,5,7) AND reference.magnitude >= 1.0
)
UPDATE tracking.physical_kinematics_sample AS sample
SET center_x_m=sample.bottom_center_x_m
        + offsets.centre_sign * offsets.dx / offsets.magnitude * offsets.length_m / 2.0,
    center_y_m=sample.bottom_center_y_m
        + offsets.centre_sign * offsets.dy / offsets.magnitude * offsets.length_m / 2.0
FROM offsets
WHERE offsets.physical_kinematics_run_id=sample.physical_kinematics_run_id
  AND offsets.vehicle_id=sample.vehicle_id;

DO $$
BEGIN
    IF EXISTS (
        SELECT 1 FROM tracking.physical_kinematics_sample
        WHERE center_x_m IS NULL OR center_y_m IS NULL
    ) THEN
        RAISE EXCEPTION 'cannot derive vehicle centre for every physical kinematics sample';
    END IF;
END;
$$;

ALTER TABLE tracking.physical_kinematics_sample
    ALTER COLUMN center_x_m SET NOT NULL,
    ALTER COLUMN center_y_m SET NOT NULL;

COMMENT ON COLUMN tracking.physical_kinematics_sample.bottom_center_x_m IS
    'Calibrated source detection-anchor X; retained for tracking lineage and QA.';
COMMENT ON COLUMN tracking.physical_kinematics_sample.bottom_center_y_m IS
    'Calibrated source detection-anchor Y; retained for tracking lineage and QA.';
COMMENT ON COLUMN tracking.physical_kinematics_sample.center_x_m IS
    'Canonical vehicle-centre X for safety analysis, derived from bottom center, trajectory direction, and half vehicle length.';
COMMENT ON COLUMN tracking.physical_kinematics_sample.center_y_m IS
    'Canonical vehicle-centre Y for safety analysis, derived from bottom center, trajectory direction, and half vehicle length.';
COMMENT ON COLUMN analysis.conflict_event.ttc_predicted_position IS
    'Immutable TTC-predicted collision position in canonical vehicle-centre coordinates.';
COMMENT ON COLUMN analysis.conflict_event.observed_conflict_position IS
    'Observed Conflict Point derived from canonical vehicle-centre trajectories; NULL when invalid.';

COMMIT;
