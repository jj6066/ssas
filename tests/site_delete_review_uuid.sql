-- Manual PostgreSQL regression; supply an existing workspace_id with psql -v.
-- Fixtures are committed before deletion. Failure leaves evidence, not a test
-- rollback or automatic retry. No existing Site is selected for deletion.
\set ON_ERROR_STOP on

CREATE TEMP TABLE site_delete_uuid_baseline AS
SELECT id,to_jsonb(site) AS original FROM core.site AS site;

CREATE TEMP TABLE site_delete_uuid_fixture (
    kind text PRIMARY KEY,
    site_id uuid NOT NULL DEFAULT gen_random_uuid(),
    camera_id uuid NOT NULL DEFAULT gen_random_uuid(),
    calibration_id uuid NOT NULL DEFAULT gen_random_uuid(),
    project_id uuid NOT NULL DEFAULT gen_random_uuid(),
    run_id uuid NOT NULL DEFAULT gen_random_uuid(),
    event_id uuid NOT NULL DEFAULT gen_random_uuid(),
    source_artifact_id uuid NOT NULL DEFAULT gen_random_uuid(),
    dataset_id uuid NOT NULL DEFAULT gen_random_uuid(),
    run_review_id uuid NOT NULL DEFAULT gen_random_uuid(),
    event_review_id uuid NOT NULL DEFAULT gen_random_uuid()
);
INSERT INTO site_delete_uuid_fixture(kind) VALUES ('target'),('other');

BEGIN;
INSERT INTO core.site(id,workspace_id,casename,name)
SELECT site_id,:'workspace_id'::uuid,
       'delete-uuid-'||site_id::text,'delete-uuid-'||site_id::text
FROM site_delete_uuid_fixture;
INSERT INTO core.camera(id,site_id,name)
SELECT camera_id,site_id,'UUID regression camera' FROM site_delete_uuid_fixture;
INSERT INTO core.calibration_version(id,camera_id,version)
SELECT calibration_id,camera_id,1 FROM site_delete_uuid_fixture;
INSERT INTO core.project(id,site_id,calibration_id,name)
SELECT project_id,site_id,calibration_id,'UUID regression project'
FROM site_delete_uuid_fixture;
INSERT INTO core.processing_run(id,project_id,calibration_id,status)
SELECT run_id,project_id,calibration_id,'qa_required' FROM site_delete_uuid_fixture;
-- Exercise both a Run-owned source Artifact and a Project-only source
-- Artifact, matching the observed project-cascade FK failure.
INSERT INTO storage.artifact
    (id,site_id,project_id,run_id,calibration_id,artifact_type,relative_path,available)
SELECT source_artifact_id,site_id,project_id,
       CASE WHEN kind='target' THEN run_id ELSE NULL END,
       calibration_id,'calibration_aerialmap',
       'delete-uuid-'||site_id::text||'/'||source_artifact_id::text||'.npz',false
FROM site_delete_uuid_fixture;
INSERT INTO core.aerialdata_dataset(id,calibration_id,source_artifact_id,row_count)
SELECT dataset_id,calibration_id,source_artifact_id,1 FROM site_delete_uuid_fixture;
INSERT INTO core.aerialdata(dataset_id,x,y,latitude,longitude,image_x,image_y)
SELECT dataset_id,0,0,0,0,0,0 FROM site_delete_uuid_fixture;
INSERT INTO tracking.carlist
    (run_id,frameid,image_time_seconds,bottom_center_x_px,bottom_center_y_px,flag)
SELECT run_id,0,0,100,100,1 FROM site_delete_uuid_fixture;
INSERT INTO analysis.conflict_event
    (id,run_id,event_type,begin_time_seconds,end_time_seconds,source_system)
SELECT event_id,run_id,'UUID regression',0,1,'custom'
FROM site_delete_uuid_fixture;
INSERT INTO review.review_task(id,workspace_id,object_type,object_id)
SELECT run_review_id,:'workspace_id'::uuid,'run',run_id
FROM site_delete_uuid_fixture
UNION ALL
SELECT event_review_id,:'workspace_id'::uuid,'conflict',event_id
FROM site_delete_uuid_fixture;
COMMIT;

SELECT site_id AS target_site_id FROM site_delete_uuid_fixture WHERE kind='target'
\gset
SELECT site_id AS other_site_id FROM site_delete_uuid_fixture WHERE kind='other'
\gset
\echo Committed disposable target Site :target_site_id and isolation Site :other_site_id

SET ROLE ssas_api;
SELECT core.delete_site_owned_data(:'target_site_id'::uuid) AS target_deletion;
RESET ROLE;

DO $$
DECLARE
    target site_delete_uuid_fixture%ROWTYPE;
    other site_delete_uuid_fixture%ROWTYPE;
BEGIN
    SELECT * INTO STRICT target FROM site_delete_uuid_fixture WHERE kind='target';
    SELECT * INTO STRICT other FROM site_delete_uuid_fixture WHERE kind='other';
    IF EXISTS (SELECT 1 FROM core.site WHERE id=target.site_id)
       OR EXISTS (SELECT 1 FROM core.camera WHERE id=target.camera_id)
       OR EXISTS (SELECT 1 FROM core.calibration_version WHERE id=target.calibration_id)
       OR EXISTS (SELECT 1 FROM core.project WHERE id=target.project_id)
       OR EXISTS (SELECT 1 FROM core.processing_run WHERE id=target.run_id)
       OR EXISTS (SELECT 1 FROM tracking.carlist WHERE run_id=target.run_id)
       OR EXISTS (SELECT 1 FROM analysis.conflict_event WHERE id=target.event_id)
       OR EXISTS (SELECT 1 FROM storage.artifact WHERE id=target.source_artifact_id)
       OR EXISTS (SELECT 1 FROM core.aerialdata_dataset WHERE id=target.dataset_id)
       OR EXISTS (SELECT 1 FROM core.aerialdata WHERE dataset_id=target.dataset_id)
       OR EXISTS (SELECT 1 FROM review.review_task WHERE id IN (target.run_review_id,target.event_review_id)) THEN
        RAISE EXCEPTION 'Target Site or its owned rows remain after deletion';
    END IF;
    IF NOT EXISTS (SELECT 1 FROM core.site WHERE id=other.site_id)
       OR NOT EXISTS (SELECT 1 FROM core.camera WHERE id=other.camera_id)
       OR NOT EXISTS (SELECT 1 FROM core.calibration_version WHERE id=other.calibration_id)
       OR NOT EXISTS (SELECT 1 FROM core.project WHERE id=other.project_id)
       OR NOT EXISTS (SELECT 1 FROM core.processing_run WHERE id=other.run_id)
       OR NOT EXISTS (SELECT 1 FROM tracking.carlist WHERE run_id=other.run_id)
       OR NOT EXISTS (SELECT 1 FROM analysis.conflict_event WHERE id=other.event_id)
       OR NOT EXISTS (SELECT 1 FROM storage.artifact WHERE id=other.source_artifact_id)
       OR NOT EXISTS (SELECT 1 FROM core.aerialdata_dataset WHERE id=other.dataset_id AND source_artifact_id=other.source_artifact_id)
       OR NOT EXISTS (SELECT 1 FROM core.aerialdata WHERE dataset_id=other.dataset_id)
       OR (SELECT count(*) FROM review.review_task WHERE id IN (other.run_review_id,other.event_review_id))<>2 THEN
        RAISE EXCEPTION 'Deleting the target Site changed another Site''s owned rows';
    END IF;
    IF EXISTS (
        SELECT 1 FROM site_delete_uuid_baseline baseline
        LEFT JOIN core.site site ON site.id=baseline.id
        WHERE site.id IS NULL OR to_jsonb(site) IS DISTINCT FROM baseline.original
    ) THEN
        RAISE EXCEPTION 'An existing Site changed during the regression';
    END IF;
END;
$$;

-- Delete the separate isolation fixture once; never retry the target deletion.
SET ROLE ssas_api;
SELECT core.delete_site_owned_data(:'other_site_id'::uuid) AS isolation_fixture_deletion;
RESET ROLE;

DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM core.site WHERE id IN (SELECT site_id FROM site_delete_uuid_fixture))
       OR EXISTS (SELECT 1 FROM core.aerialdata_dataset WHERE id IN (SELECT dataset_id FROM site_delete_uuid_fixture))
       OR EXISTS (SELECT 1 FROM core.aerialdata WHERE dataset_id IN (SELECT dataset_id FROM site_delete_uuid_fixture))
       OR EXISTS (SELECT 1 FROM storage.artifact WHERE id IN (SELECT source_artifact_id FROM site_delete_uuid_fixture))
       OR EXISTS (SELECT 1 FROM review.review_task WHERE id IN (
           SELECT run_review_id FROM site_delete_uuid_fixture
           UNION ALL SELECT event_review_id FROM site_delete_uuid_fixture
       )) THEN
        RAISE EXCEPTION 'Regression fixtures were not fully deleted';
    END IF;
END;
$$;
\echo PASS: UUID review cleanup, calibration/source Artifact cleanup, carlist cascade, other-Site isolation, fixture cleanup
