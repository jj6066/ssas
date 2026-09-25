-- A fixed camera owns exactly one current calibration/homography.  Projects
-- reference that one row; they never create or clone a Project calibration.
BEGIN;

-- Remove migration 042's Project-ownership enforcement before retargeting
-- Projects to the shared camera Calibration; its deferred events would reject
-- that deliberately shared relationship at commit.
DROP TRIGGER IF EXISTS project_calibration_link_ck ON core.project;
DROP TRIGGER IF EXISTS calibration_project_link_ck ON core.calibration_version;
DROP INDEX IF EXISTS core.calibration_one_per_project_uq;
DROP INDEX IF EXISTS core.calibration_job_one_active_per_project_uq;

-- Migration 042 made cloned Project calibrations.  Keep the camera's active
-- row as canonical and preserve Project/Run/worker/Artifact lineage by
-- retargeting foreign keys.  Calibration-image Artifacts remain as historical
-- Job outputs; they are no longer independent Calibration versions.
WITH duplicate AS (
    SELECT calibration.id AS calibration_id
    FROM core.calibration_version AS calibration
    JOIN core.camera AS camera ON camera.id=calibration.camera_id
    WHERE calibration.id<>camera.active_calibration_id
)
UPDATE storage.artifact AS artifact
SET available=false,updated_at=now()
FROM duplicate
WHERE artifact.calibration_id=duplicate.calibration_id
  AND artifact.artifact_type='calibration_aerialmap'
  AND artifact.available;

WITH duplicate AS (
    SELECT calibration.id AS calibration_id, camera.active_calibration_id AS canonical_id
    FROM core.calibration_version AS calibration
    JOIN core.camera AS camera ON camera.id=calibration.camera_id
    WHERE calibration.id<>camera.active_calibration_id
)
UPDATE storage.artifact AS artifact
SET calibration_id=duplicate.canonical_id,updated_at=now()
FROM duplicate
WHERE artifact.calibration_id=duplicate.calibration_id;

WITH duplicate AS (
    SELECT calibration.id AS calibration_id, camera.active_calibration_id AS canonical_id
    FROM core.calibration_version AS calibration
    JOIN core.camera AS camera ON camera.id=calibration.camera_id
    WHERE calibration.id<>camera.active_calibration_id
)
UPDATE core.processing_run AS run
SET calibration_id=duplicate.canonical_id
FROM duplicate
WHERE run.calibration_id=duplicate.calibration_id;

WITH duplicate AS (
    SELECT calibration.id AS calibration_id, camera.active_calibration_id AS canonical_id
    FROM core.calibration_version AS calibration
    JOIN core.camera AS camera ON camera.id=calibration.camera_id
    WHERE calibration.id<>camera.active_calibration_id
)
UPDATE core.project AS project
SET calibration_id=duplicate.canonical_id,updated_at=now()
FROM duplicate
WHERE project.calibration_id=duplicate.calibration_id;

WITH duplicate AS (
    SELECT calibration.id AS calibration_id, camera.active_calibration_id AS canonical_id
    FROM core.calibration_version AS calibration
    JOIN core.camera AS camera ON camera.id=calibration.camera_id
    WHERE calibration.id<>camera.active_calibration_id
)
UPDATE core.calibration_job AS job
SET calibration_id=duplicate.canonical_id,updated_at=now()
FROM duplicate
WHERE job.calibration_id=duplicate.calibration_id;

-- The duplicate datasets and road geometry were cloned from the same fixed
-- camera.  They are calibration-derived data, so deleting their old owner is
-- intentional; the canonical row already has its own ready dataset/geometry.
DELETE FROM core.calibration_version AS calibration
USING core.camera AS camera
WHERE calibration.camera_id=camera.id
  AND calibration.id<>camera.active_calibration_id;

ALTER TABLE core.calibration_version
    DROP CONSTRAINT IF EXISTS calibration_project_fk,
    DROP CONSTRAINT IF EXISTS calibration_project_v1_ck;

-- `project_id` is retained temporarily for binary/API compatibility but is
-- deliberately empty: the camera, not a Project, owns the calibration.
UPDATE core.calibration_version SET project_id=NULL,updated_at=now();

CREATE UNIQUE INDEX calibration_one_per_camera_uq
    ON core.calibration_version(camera_id);

CREATE UNIQUE INDEX calibration_job_one_active_per_camera_uq
    ON core.calibration_job(camera_id)
    WHERE status IN ('queued','processing');

CREATE OR REPLACE FUNCTION core.enforce_project_camera_calibration_link()
RETURNS trigger
LANGUAGE plpgsql
AS $$
DECLARE
    calibration_site uuid;
BEGIN
    SELECT camera.site_id INTO calibration_site
    FROM core.calibration_version AS calibration
    JOIN core.camera AS camera ON camera.id=calibration.camera_id
    WHERE calibration.id=NEW.calibration_id;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'Calibration % does not exist',NEW.calibration_id;
    END IF;
    IF calibration_site IS DISTINCT FROM NEW.site_id THEN
        RAISE EXCEPTION 'Project and Calibration camera must belong to the same Site';
    END IF;
    RETURN NEW;
END;
$$;

CREATE CONSTRAINT TRIGGER project_camera_calibration_link_ck
AFTER INSERT OR UPDATE OF calibration_id,site_id ON core.project
DEFERRABLE INITIALLY DEFERRED
FOR EACH ROW EXECUTE FUNCTION core.enforce_project_camera_calibration_link();

COMMIT;
