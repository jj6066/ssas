-- carlist stores only calculation inputs/results.  It is not a generic QA log.
-- Migration 047 was applied before any carlist writer, so these drops cannot
-- discard carlist observations.

BEGIN;

ALTER TABLE tracking.carlist
    DROP COLUMN IF EXISTS physical_timestamp,
    DROP COLUMN IF EXISTS time_basis_id,
    DROP COLUMN IF EXISTS source_data,
    DROP COLUMN IF EXISTS synthetic,
    DROP COLUMN IF EXISTS quality_flags,
    DROP COLUMN IF EXISTS physical_track_run_id,
    DROP COLUMN IF EXISTS physical_kinematics_run_id,
    DROP COLUMN IF EXISTS heading_rad,
    DROP COLUMN IF EXISTS longitudinal_acceleration_mps2,
    DROP COLUMN IF EXISTS pose_quality_flags;

COMMIT;
