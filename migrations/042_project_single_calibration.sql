-- One Project owns one mutable Calibration v1. Calibration jobs stage their
-- inputs and publish current Calibration/Artifact data only after success.
BEGIN;

ALTER TABLE core.project
    ALTER COLUMN calibration_id DROP NOT NULL,
    ADD COLUMN IF NOT EXISTS current_run_id uuid,
    ADD COLUMN IF NOT EXISTS pending_run_id uuid,
    ADD COLUMN IF NOT EXISTS analysis_stale boolean NOT NULL DEFAULT false;

ALTER TABLE core.calibration_version
    ADD COLUMN IF NOT EXISTS project_id uuid,
    ADD COLUMN IF NOT EXISTS etag uuid NOT NULL DEFAULT gen_random_uuid(),
    ADD COLUMN IF NOT EXISTS updated_at timestamptz NOT NULL DEFAULT now();

ALTER TABLE storage.artifact
    ADD COLUMN IF NOT EXISTS updated_at timestamptz NOT NULL DEFAULT now();

ALTER TABLE core.calibration_version
    DROP CONSTRAINT IF EXISTS calibration_version_camera_id_version_key;
DROP INDEX IF EXISTS core.calibration_one_active_per_camera_uq;

-- Assign every existing Project a distinct Calibration. The first Project
-- using a legacy Calibration adopts it; additional Projects receive an exact
-- v1 clone so subsequent edits cannot affect another Project.
CREATE TEMP TABLE project_calibration_assignment ON COMMIT DROP AS
SELECT project.id AS project_id,
       project.calibration_id AS old_calibration_id,
       CASE
           WHEN row_number() OVER (
               PARTITION BY project.calibration_id
               ORDER BY project.created_at,project.id
           )=1 THEN project.calibration_id
           ELSE gen_random_uuid()
       END AS new_calibration_id
FROM core.project AS project
WHERE project.calibration_id IS NOT NULL;

UPDATE core.calibration_version AS calibration
SET project_id=assignment.project_id,
    version=1,
    supersedes_id=NULL,
    updated_at=now()
FROM project_calibration_assignment AS assignment
WHERE assignment.new_calibration_id=assignment.old_calibration_id
  AND calibration.id=assignment.old_calibration_id
  AND (
      calibration.project_id IS DISTINCT FROM assignment.project_id
      OR calibration.version<>1
      OR calibration.supersedes_id IS NOT NULL
  );

INSERT INTO core.calibration_version (
    id,camera_id,project_id,version,status,supersedes_id,
    image_control_points,geographic_control_points,
    lt_image_x,lt_image_y,lb_image_x,lb_image_y,
    rt_image_x,rt_image_y,rb_image_x,rb_image_y,
    lte_latitude,lte_longitude,lbe_latitude,lbe_longitude,
    rte_latitude,rte_longitude,rbe_latitude,rbe_longitude,
    homography_matrix,aerial_grid_width,aerial_grid_height,grid_meters,
    registration_matches,registration_inliers,registration_inlier_ratio,
    registration_rmse_px,warnings,validated_at,approved_by,approved_at,
    approval_reason,created_by,created_at,etag,updated_at
)
SELECT assignment.new_calibration_id,source.camera_id,assignment.project_id,
       1,source.status,NULL,
       source.image_control_points,source.geographic_control_points,
       source.lt_image_x,source.lt_image_y,source.lb_image_x,source.lb_image_y,
       source.rt_image_x,source.rt_image_y,source.rb_image_x,source.rb_image_y,
       source.lte_latitude,source.lte_longitude,
       source.lbe_latitude,source.lbe_longitude,
       source.rte_latitude,source.rte_longitude,
       source.rbe_latitude,source.rbe_longitude,
       source.homography_matrix,source.aerial_grid_width,
       source.aerial_grid_height,source.grid_meters,
       source.registration_matches,source.registration_inliers,
       source.registration_inlier_ratio,source.registration_rmse_px,
       source.warnings,source.validated_at,source.approved_by,
       source.approved_at,source.approval_reason,source.created_by,
       source.created_at,gen_random_uuid(),now()
FROM project_calibration_assignment AS assignment
JOIN core.calibration_version AS source
  ON source.id=assignment.old_calibration_id
WHERE assignment.new_calibration_id<>assignment.old_calibration_id;

CREATE TEMP TABLE cloned_dataset_assignment ON COMMIT DROP AS
SELECT assignment.old_calibration_id,assignment.new_calibration_id,
       dataset.id AS old_dataset_id,gen_random_uuid() AS new_dataset_id
FROM project_calibration_assignment AS assignment
JOIN core.aerialdata_dataset AS dataset
  ON dataset.calibration_id=assignment.old_calibration_id
WHERE assignment.new_calibration_id<>assignment.old_calibration_id;

INSERT INTO core.aerialdata_dataset (
    id,calibration_id,status,row_count,
    image_x_min,image_x_max,image_y_min,image_y_max,
    aerial_x_min,aerial_x_max,aerial_y_min,aerial_y_max,
    latitude_min,latitude_max,longitude_min,longitude_max,
    checksum_sha256,source_artifact_id,metadata,imported_at,created_at,updated_at
)
SELECT assignment.new_dataset_id,assignment.new_calibration_id,
       source.status,source.row_count,
       source.image_x_min,source.image_x_max,source.image_y_min,source.image_y_max,
       source.aerial_x_min,source.aerial_x_max,source.aerial_y_min,source.aerial_y_max,
       source.latitude_min,source.latitude_max,
       source.longitude_min,source.longitude_max,
       source.checksum_sha256,source.source_artifact_id,
       source.metadata || jsonb_build_object(
           'cloned_from_calibration_id',assignment.old_calibration_id
       ),
       source.imported_at,source.created_at,now()
FROM cloned_dataset_assignment AS assignment
JOIN core.aerialdata_dataset AS source ON source.id=assignment.old_dataset_id;

INSERT INTO core.aerialdata (
    dataset_id,x,y,latitude,longitude,image_x,image_y
)
SELECT assignment.new_dataset_id,data.x,data.y,data.latitude,data.longitude,
       data.image_x,data.image_y
FROM cloned_dataset_assignment AS assignment
JOIN core.aerialdata AS data ON data.dataset_id=assignment.old_dataset_id;

-- Artifacts are database references to immutable files; cloning the reference
-- does not copy video/image bytes.
INSERT INTO storage.artifact (
    id,site_id,project_id,run_id,calibration_id,artifact_type,stage,
    storage_backend,storage_key,relative_path,checksum_sha256,size_bytes,
    mime_type,version,access_level,retention_class,available,metadata,
    created_by,created_at
)
SELECT gen_random_uuid(),artifact.site_id,assignment.project_id,NULL,
       assignment.new_calibration_id,artifact.artifact_type,artifact.stage,
       artifact.storage_backend,NULL,artifact.relative_path,
       artifact.checksum_sha256,artifact.size_bytes,artifact.mime_type,1,
       artifact.access_level,artifact.retention_class,artifact.available,
       artifact.metadata || jsonb_build_object(
           'cloned_from_calibration_id',assignment.old_calibration_id
       ),artifact.created_by,artifact.created_at
FROM project_calibration_assignment AS assignment
JOIN LATERAL (
    SELECT candidate.*
    FROM storage.artifact AS candidate
    WHERE candidate.calibration_id=assignment.old_calibration_id
      AND candidate.artifact_type='calibration_aerialmap'
      AND candidate.available
    ORDER BY candidate.created_at DESC,candidate.id DESC
    LIMIT 1
) AS artifact ON true
WHERE assignment.new_calibration_id<>assignment.old_calibration_id;

UPDATE storage.artifact AS artifact
SET project_id=calibration.project_id,updated_at=now()
FROM core.calibration_version AS calibration
WHERE artifact.calibration_id=calibration.id
  AND artifact.artifact_type='calibration_aerialmap'
  AND artifact.available
  AND calibration.project_id IS NOT NULL
  AND artifact.project_id IS DISTINCT FROM calibration.project_id;

WITH ranked AS (
    SELECT artifact.id,
           row_number() OVER (
               PARTITION BY artifact.calibration_id
               ORDER BY artifact.created_at DESC,artifact.id DESC
           ) AS position
    FROM storage.artifact AS artifact
    WHERE artifact.artifact_type='calibration_aerialmap'
      AND artifact.available
      AND artifact.calibration_id IS NOT NULL
)
UPDATE storage.artifact AS artifact
SET available=false,updated_at=now()
FROM ranked
WHERE artifact.id=ranked.id AND ranked.position>1;

CREATE UNIQUE INDEX IF NOT EXISTS calibration_one_current_aerialmap_uq
    ON storage.artifact(calibration_id)
    WHERE artifact_type='calibration_aerialmap' AND available;

INSERT INTO core.road_geometry (
    calibration_id,site_id,direction_definition,source,metadata,created_at,updated_at
)
SELECT assignment.new_calibration_id,geometry.site_id,
       geometry.direction_definition,geometry.source,
       geometry.metadata || jsonb_build_object(
           'cloned_from_calibration_id',assignment.old_calibration_id
       ),geometry.created_at,now()
FROM project_calibration_assignment AS assignment
JOIN core.road_geometry AS geometry
  ON geometry.calibration_id=assignment.old_calibration_id
WHERE assignment.new_calibration_id<>assignment.old_calibration_id;

INSERT INTO core.road_lane_geometry (
    calibration_id,lane_key,name,direction_key,sumo_lane_id,
    polygon,centerline,sort_order,metadata
)
SELECT assignment.new_calibration_id,lane.lane_key,lane.name,
       lane.direction_key,lane.sumo_lane_id,lane.polygon,lane.centerline,
       lane.sort_order,lane.metadata
FROM project_calibration_assignment AS assignment
JOIN core.road_lane_geometry AS lane
  ON lane.calibration_id=assignment.old_calibration_id
WHERE assignment.new_calibration_id<>assignment.old_calibration_id;

UPDATE core.project AS project
SET calibration_id=assignment.new_calibration_id,updated_at=now()
FROM project_calibration_assignment AS assignment
WHERE project.id=assignment.project_id
  AND project.calibration_id IS DISTINCT FROM assignment.new_calibration_id;

UPDATE core.processing_run AS run
SET calibration_id=assignment.new_calibration_id
FROM project_calibration_assignment AS assignment
WHERE run.project_id=assignment.project_id
  AND run.calibration_id IS DISTINCT FROM assignment.new_calibration_id;

-- Flush the pre-existing deferred ready-dataset trigger before PostgreSQL
-- rebuilds indexes on calibration_version.
SET CONSTRAINTS ALL IMMEDIATE;
SET CONSTRAINTS ALL DEFERRED;

ALTER TABLE core.project ALTER COLUMN calibration_id SET NOT NULL;

CREATE UNIQUE INDEX IF NOT EXISTS calibration_one_per_project_uq
    ON core.calibration_version(project_id)
    WHERE project_id IS NOT NULL;

ALTER TABLE core.calibration_version
    DROP CONSTRAINT IF EXISTS calibration_project_fk,
    ADD CONSTRAINT calibration_project_fk
        FOREIGN KEY (project_id) REFERENCES core.project(id)
        ON DELETE CASCADE DEFERRABLE INITIALLY DEFERRED,
    DROP CONSTRAINT IF EXISTS calibration_project_v1_ck,
    ADD CONSTRAINT calibration_project_v1_ck CHECK (
        project_id IS NULL OR (version=1 AND supersedes_id IS NULL)
    );

ALTER TABLE core.project
    DROP CONSTRAINT IF EXISTS project_current_run_fk,
    ADD CONSTRAINT project_current_run_fk
        FOREIGN KEY (current_run_id) REFERENCES core.processing_run(id)
        ON DELETE SET NULL DEFERRABLE INITIALLY DEFERRED,
    DROP CONSTRAINT IF EXISTS project_pending_run_fk,
    ADD CONSTRAINT project_pending_run_fk
        FOREIGN KEY (pending_run_id) REFERENCES core.processing_run(id)
        ON DELETE SET NULL DEFERRABLE INITIALLY DEFERRED;

WITH ranked AS (
    SELECT run.id,run.project_id,
           row_number() OVER (
               PARTITION BY run.project_id
               ORDER BY
                   (run.status='approved') DESC,
                   (run.status='qa_required') DESC,
                   (run.status NOT IN ('failed','cancelled','superseded')) DESC,
                   COALESCE(run.finished_at,run.started_at,run.queued_at) DESC,
                   run.id DESC
           ) AS position
    FROM core.processing_run AS run
    WHERE run.status IN ('approved','qa_required')
       OR EXISTS (
           SELECT 1 FROM tracking.normalized_track AS track
           WHERE track.run_id=run.id
       )
)
UPDATE core.project AS project
SET current_run_id=ranked.id
FROM ranked
WHERE ranked.project_id=project.id
  AND ranked.position=1
  AND project.current_run_id IS NULL;

ALTER TABLE core.calibration_job
    ADD COLUMN IF NOT EXISTS project_id uuid,
    ADD COLUMN IF NOT EXISTS base_etag uuid,
    ADD COLUMN IF NOT EXISTS input_snapshot jsonb,
    ADD COLUMN IF NOT EXISTS analysis_job_id uuid,
    ADD COLUMN IF NOT EXISTS run_id uuid,
    ADD COLUMN IF NOT EXISTS attempt integer NOT NULL DEFAULT 0,
    ADD COLUMN IF NOT EXISTS max_attempts integer NOT NULL DEFAULT 3,
    ADD COLUMN IF NOT EXISTS worker_id text,
    ADD COLUMN IF NOT EXISTS lease_expires_at timestamptz,
    ADD COLUMN IF NOT EXISTS heartbeat_at timestamptz;

UPDATE core.calibration_job AS job
SET project_id=calibration.project_id
FROM core.calibration_version AS calibration
WHERE calibration.id=job.calibration_id
  AND job.project_id IS NULL
  AND calibration.project_id IS NOT NULL;

-- Pre-migration queued/processing jobs have no immutable snapshot or lease and
-- therefore cannot safely publish under the new contract.
UPDATE core.calibration_job
SET status='failed',finished_at=now(),updated_at=now(),
    error_summary='Migration cancelled legacy Calibration job without immutable input snapshot'
WHERE project_id IS NOT NULL
  AND status IN ('queued','processing')
  AND (base_etag IS NULL OR input_snapshot IS NULL);

ALTER TABLE core.calibration_job
    DROP CONSTRAINT IF EXISTS calibration_job_project_fk,
    ADD CONSTRAINT calibration_job_project_fk
        FOREIGN KEY (project_id) REFERENCES core.project(id) ON DELETE CASCADE,
    DROP CONSTRAINT IF EXISTS calibration_job_analysis_job_fk,
    ADD CONSTRAINT calibration_job_analysis_job_fk
        FOREIGN KEY (analysis_job_id) REFERENCES core.analysis_job(id) ON DELETE SET NULL,
    DROP CONSTRAINT IF EXISTS calibration_job_run_fk,
    ADD CONSTRAINT calibration_job_run_fk
        FOREIGN KEY (run_id) REFERENCES core.processing_run(id) ON DELETE SET NULL,
    DROP CONSTRAINT IF EXISTS calibration_job_attempt_ck,
    ADD CONSTRAINT calibration_job_attempt_ck CHECK (attempt >= 0),
    DROP CONSTRAINT IF EXISTS calibration_job_max_attempts_ck,
    ADD CONSTRAINT calibration_job_max_attempts_ck CHECK (max_attempts > 0),
    DROP CONSTRAINT IF EXISTS calibration_job_project_input_ck,
    ADD CONSTRAINT calibration_job_project_input_ck CHECK (
        project_id IS NULL
        OR status NOT IN ('queued','processing')
        OR (base_etag IS NOT NULL AND input_snapshot IS NOT NULL)
    );

CREATE UNIQUE INDEX IF NOT EXISTS calibration_job_one_active_per_project_uq
    ON core.calibration_job(project_id)
    WHERE project_id IS NOT NULL AND status IN ('queued','processing');

CREATE INDEX IF NOT EXISTS calibration_job_claim_v2_idx
    ON core.calibration_job(status,queued_at)
    WHERE status IN ('queued','processing');

CREATE OR REPLACE FUNCTION core.enforce_project_calibration_link()
RETURNS trigger
LANGUAGE plpgsql
AS $$
DECLARE
    calibration_project uuid;
    calibration_version_number integer;
    calibration_supersedes uuid;
BEGIN
    SELECT project_id,version,supersedes_id
    INTO calibration_project,calibration_version_number,calibration_supersedes
    FROM core.calibration_version
    WHERE id=NEW.calibration_id;
    IF NOT FOUND THEN
        RETURN NEW;
    END IF;
    IF calibration_project IS DISTINCT FROM NEW.id THEN
        RAISE EXCEPTION 'Calibration % belongs to Project %, not %',
            NEW.calibration_id,calibration_project,NEW.id;
    END IF;
    IF calibration_version_number<>1 OR calibration_supersedes IS NOT NULL THEN
        RAISE EXCEPTION 'Project Calibration must remain version 1 without supersession';
    END IF;
    RETURN NEW;
END;
$$;

DROP TRIGGER IF EXISTS project_calibration_link_ck ON core.project;
CREATE CONSTRAINT TRIGGER project_calibration_link_ck
AFTER INSERT OR UPDATE OF calibration_id
ON core.project
DEFERRABLE INITIALLY DEFERRED
FOR EACH ROW EXECUTE FUNCTION core.enforce_project_calibration_link();

CREATE OR REPLACE FUNCTION core.enforce_calibration_project_link()
RETURNS trigger
LANGUAGE plpgsql
AS $$
DECLARE
    project_site uuid;
    project_calibration uuid;
    camera_site uuid;
BEGIN
    IF NEW.project_id IS NULL THEN
        RETURN NEW;
    END IF;
    IF NEW.version<>1 OR NEW.supersedes_id IS NOT NULL THEN
        RAISE EXCEPTION 'Project Calibration must remain version 1 without supersession';
    END IF;
    SELECT site_id,calibration_id
    INTO project_site,project_calibration
    FROM core.project
    WHERE id=NEW.project_id;
    SELECT site_id INTO camera_site FROM core.camera WHERE id=NEW.camera_id;
    IF project_site IS DISTINCT FROM camera_site THEN
        RAISE EXCEPTION 'Project and Calibration camera must belong to the same Site';
    END IF;
    IF project_calibration IS DISTINCT FROM NEW.id THEN
        RAISE EXCEPTION 'Project % points to Calibration %, not %',
            NEW.project_id,project_calibration,NEW.id;
    END IF;
    RETURN NEW;
END;
$$;

DROP TRIGGER IF EXISTS calibration_project_link_ck ON core.calibration_version;
CREATE CONSTRAINT TRIGGER calibration_project_link_ck
AFTER INSERT OR UPDATE OF project_id,version,supersedes_id,camera_id
ON core.calibration_version
DEFERRABLE INITIALLY DEFERRED
FOR EACH ROW EXECUTE FUNCTION core.enforce_calibration_project_link();

CREATE OR REPLACE FUNCTION core.enforce_project_run_link()
RETURNS trigger
LANGUAGE plpgsql
AS $$
BEGIN
    IF NEW.current_run_id IS NOT NULL AND NOT EXISTS (
        SELECT 1 FROM core.processing_run
        WHERE id=NEW.current_run_id AND project_id=NEW.id
    ) THEN
        RAISE EXCEPTION 'current_run_id must belong to the same Project';
    END IF;
    IF NEW.pending_run_id IS NOT NULL AND NOT EXISTS (
        SELECT 1 FROM core.processing_run
        WHERE id=NEW.pending_run_id AND project_id=NEW.id
    ) THEN
        RAISE EXCEPTION 'pending_run_id must belong to the same Project';
    END IF;
    IF NEW.current_run_id IS NOT NULL AND NEW.current_run_id=NEW.pending_run_id THEN
        RAISE EXCEPTION 'current and pending Processing Runs must differ';
    END IF;
    RETURN NEW;
END;
$$;

DROP TRIGGER IF EXISTS project_run_link_ck ON core.project;
CREATE CONSTRAINT TRIGGER project_run_link_ck
AFTER INSERT OR UPDATE OF current_run_id,pending_run_id
ON core.project
DEFERRABLE INITIALLY DEFERRED
FOR EACH ROW EXECUTE FUNCTION core.enforce_project_run_link();

CREATE OR REPLACE FUNCTION core.bump_project_calibration_etag()
RETURNS trigger
LANGUAGE plpgsql
AS $$
BEGIN
    IF NEW.project_id IS NOT NULL AND NEW.etag=OLD.etag THEN
        NEW.etag=gen_random_uuid();
    END IF;
    NEW.updated_at=now();
    RETURN NEW;
END;
$$;

DROP TRIGGER IF EXISTS calibration_etag_trg ON core.calibration_version;
CREATE TRIGGER calibration_etag_trg
BEFORE UPDATE OF status,image_control_points,geographic_control_points,
    lt_image_x,lt_image_y,rt_image_x,rt_image_y,
    lb_image_x,lb_image_y,rb_image_x,rb_image_y,
    lte_latitude,lte_longitude,rte_latitude,rte_longitude,
    lbe_latitude,lbe_longitude,rbe_latitude,rbe_longitude,
    homography_matrix,aerial_grid_width,aerial_grid_height,grid_meters,warnings
ON core.calibration_version
FOR EACH ROW EXECUTE FUNCTION core.bump_project_calibration_etag();

GRANT SELECT,INSERT ON core.calibration_version TO ssas_api;
GRANT SELECT,INSERT,UPDATE ON core.road_geometry TO ssas_api;
GRANT UPDATE (
    relative_path,checksum_sha256,size_bytes,mime_type,available,metadata,updated_at
) ON storage.artifact TO ssas_api;
GRANT UPDATE (
    status,image_control_points,geographic_control_points,
    lt_image_x,lt_image_y,rt_image_x,rt_image_y,
    lb_image_x,lb_image_y,rb_image_x,rb_image_y,
    lte_latitude,lte_longitude,rte_latitude,rte_longitude,
    lbe_latitude,lbe_longitude,rbe_latitude,rbe_longitude,
    homography_matrix,aerial_grid_width,aerial_grid_height,grid_meters,
    warnings,validated_at,etag,updated_at
) ON core.calibration_version TO ssas_api;
GRANT UPDATE (
    calibration_id,current_run_id,pending_run_id,analysis_stale,status,updated_at
) ON core.project TO ssas_api;
GRANT SELECT,INSERT ON core.calibration_job TO ssas_api;
GRANT UPDATE (
    status,output_artifact_id,error_summary,analysis_job_id,run_id,
    attempt,worker_id,lease_expires_at,heartbeat_at,
    started_at,finished_at,updated_at
) ON core.calibration_job TO ssas_api;

COMMIT;
