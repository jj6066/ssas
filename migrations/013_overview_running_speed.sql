-- Make generic overview speed fields mean running speed and retain travel speed explicitly.
BEGIN;

ALTER TABLE analysis.traffic_interval_summary
    ADD COLUMN IF NOT EXISTS travel_speed_mps double precision;

COMMENT ON COLUMN analysis.traffic_interval_summary.mean_speed_mps IS
    'For methodology v2 overview rows, complete-traversal running space-mean speed.';
COMMENT ON COLUMN analysis.traffic_interval_summary.travel_speed_mps IS
    'Complete-traversal space-mean speed including signal and congestion delay.';

COMMIT;
