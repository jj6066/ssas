-- Canonical bottom-center coordinates for TTC and Conflict Point calculations.
BEGIN;

ALTER TABLE tracking.physical_kinematics_sample
    ADD COLUMN IF NOT EXISTS bottom_center_x_m double precision,
    ADD COLUMN IF NOT EXISTS bottom_center_y_m double precision;

UPDATE tracking.physical_kinematics_sample
SET bottom_center_x_m=x_smooth_m,
    bottom_center_y_m=y_smooth_m
WHERE bottom_center_x_m IS NULL OR bottom_center_y_m IS NULL;

ALTER TABLE tracking.physical_kinematics_sample
    ALTER COLUMN bottom_center_x_m SET NOT NULL,
    ALTER COLUMN bottom_center_y_m SET NOT NULL;

ALTER TABLE tracking.physical_kinematics_sample
    DROP CONSTRAINT IF EXISTS physical_kinematics_bottom_center_matches_smooth_ck,
    ADD CONSTRAINT physical_kinematics_bottom_center_matches_smooth_ck CHECK (
        bottom_center_x_m=x_smooth_m AND bottom_center_y_m=y_smooth_m
    );

COMMENT ON COLUMN tracking.physical_kinematics_sample.bottom_center_x_m IS
    'Canonical calibrated bottom-center X coordinate used by TTC and Conflict Point.';
COMMENT ON COLUMN tracking.physical_kinematics_sample.bottom_center_y_m IS
    'Canonical calibrated bottom-center Y coordinate used by TTC and Conflict Point.';

ALTER TABLE analysis.conflict_event
    ADD COLUMN IF NOT EXISTS ttc_predicted_position geometry(Point),
    ADD COLUMN IF NOT EXISTS observed_conflict_position geometry(Point);

WITH ttc_positions AS (
    SELECT value.event_id,
           (value.calculation_inputs->'predicted_collision_position_m'->>0)::double precision AS x,
           (value.calculation_inputs->'predicted_collision_position_m'->>1)::double precision AS y
    FROM analysis.conflict_metric_value AS value
    JOIN analysis.metric_version AS version ON version.id=value.metric_version_id
    JOIN analysis.metric_definition AS definition
      ON definition.id=version.metric_definition_id AND definition.code='TTC'
    WHERE value.aggregation='min'
      AND jsonb_array_length(value.calculation_inputs->'predicted_collision_position_m')=2
)
UPDATE analysis.conflict_event AS event
SET ttc_predicted_position=ST_MakePoint(source.x,source.y)
FROM ttc_positions AS source
WHERE event.id=source.event_id AND event.ttc_predicted_position IS NULL;

CREATE OR REPLACE FUNCTION analysis.prevent_ttc_predicted_position_update()
RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF OLD.ttc_predicted_position IS DISTINCT FROM NEW.ttc_predicted_position THEN
        RAISE EXCEPTION 'ttc_predicted_position is immutable; replace the current TTC result instead';
    END IF;
    RETURN NEW;
END;
$$;

DROP TRIGGER IF EXISTS conflict_event_ttc_predicted_position_immutable
    ON analysis.conflict_event;
CREATE TRIGGER conflict_event_ttc_predicted_position_immutable
BEFORE UPDATE OF ttc_predicted_position ON analysis.conflict_event
FOR EACH ROW EXECUTE FUNCTION analysis.prevent_ttc_predicted_position_update();

COMMENT ON COLUMN analysis.conflict_event.ttc_predicted_position IS
    'Immutable TTC-predicted collision position in canonical bottom-center coordinates.';
COMMENT ON COLUMN analysis.conflict_event.observed_conflict_position IS
    'Observed Conflict Point derived from canonical bottom-center trajectories; NULL when invalid.';

COMMIT;
