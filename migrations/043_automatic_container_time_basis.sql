-- Automatically-created Project video timelines are valid elapsed-time bases.
-- Their provenance records whether the origin came from capture metadata or
-- from the upload timestamp; consumers must not present the latter as a camera
-- wall-clock observation.
BEGIN;

DO $$
DECLARE
    candidate record;
BEGIN
    -- Migration 034 used an unnamed table CHECK, so its generated constraint
    -- name differs between databases.  Remove only that source/mapping rule.
    FOR candidate IN
        SELECT constraints.constraint_name
        FROM information_schema.table_constraints AS constraints
        JOIN information_schema.check_constraints AS checks
          ON checks.constraint_catalog=constraints.constraint_catalog
         AND checks.constraint_schema=constraints.constraint_schema
         AND checks.constraint_name=constraints.constraint_name
        WHERE constraints.table_schema='core'
          AND constraints.table_name='video_time_basis'
          AND checks.check_clause LIKE '%burned_in_video_clock%'
          AND checks.check_clause LIKE '%user_supplied_capture_interval%'
    LOOP
        EXECUTE format(
            'ALTER TABLE core.video_time_basis DROP CONSTRAINT %I',
            candidate.constraint_name
        );
    END LOOP;
END $$;

ALTER TABLE core.video_time_basis
    ADD CONSTRAINT video_time_basis_source_kind_mapping_kind_check CHECK (
        (source_kind = 'burned_in_video_clock' AND mapping_kind = 'piecewise_clock_anchors')
        OR (source_kind IN (
            'user_supplied_capture_interval',
            'container_capture_interval',
            'container_upload_interval'
        ) AND mapping_kind = 'linear_interval')
    );

COMMIT;
