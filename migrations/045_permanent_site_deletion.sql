-- Permanently remove one Site's owned data in child-to-parent order.
-- Files are intentionally handled by the API after it has locked the Site;
-- PostgreSQL cannot transactionally own filesystem paths.
BEGIN;

CREATE INDEX IF NOT EXISTS physical_track_sample_run_id_delete_idx
    ON tracking.physical_track_sample (run_id);
CREATE INDEX IF NOT EXISTS safety_track_qualification_run_id_delete_idx
    ON tracking.safety_track_qualification (run_id);
CREATE INDEX IF NOT EXISTS physical_kinematics_run_physical_track_run_id_delete_idx
    ON tracking.physical_kinematics_run (physical_track_run_id);

CREATE OR REPLACE FUNCTION core.delete_site_owned_data(p_site_id uuid)
RETURNS jsonb
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = pg_catalog, core, tracking, analysis, storage, reporting, review
AS $$
DECLARE
    run_ids uuid[];
    project_ids uuid[];
    event_ids uuid[];
    artifact_ids uuid[];
    camera_ids uuid[];
    deleted_runs integer := 0;
    deleted_projects integer := 0;
    deleted_artifacts integer := 0;
BEGIN
    SELECT coalesce(array_agg(run.id), '{}'::uuid[]),
           coalesce(array_agg(DISTINCT project.id), '{}'::uuid[])
    INTO run_ids, project_ids
    FROM core.processing_run AS run
    JOIN core.project AS project ON project.id=run.project_id
    WHERE project.site_id=p_site_id;

    SELECT coalesce(array_agg(id), '{}'::uuid[])
    INTO camera_ids
    FROM core.camera WHERE site_id=p_site_id;

    SELECT coalesce(array_agg(id), '{}'::uuid[])
    INTO event_ids
    FROM analysis.conflict_event
    WHERE run_id=ANY(run_ids);

    SELECT coalesce(array_agg(artifact.id), '{}'::uuid[])
    INTO artifact_ids
    FROM storage.artifact AS artifact
    LEFT JOIN core.project AS project ON project.id=artifact.project_id
    LEFT JOIN core.processing_run AS run ON run.id=artifact.run_id
    LEFT JOIN core.calibration_version AS calibration ON calibration.id=artifact.calibration_id
    LEFT JOIN core.camera AS camera ON camera.id=calibration.camera_id
    WHERE artifact.site_id=p_site_id OR project.site_id=p_site_id
       OR run.id=ANY(run_ids) OR camera.site_id=p_site_id;

    -- Review tasks are polymorphic, so remove only Site-owned object IDs.
    DELETE FROM review.review_task
    WHERE object_id=p_site_id
       OR object_id=ANY(ARRAY(SELECT id FROM core.project WHERE site_id=p_site_id))
       OR object_id=ANY(ARRAY(SELECT id FROM core.processing_run WHERE project_id=ANY(project_ids)))
       OR object_id=ANY(ARRAY(SELECT id FROM analysis.conflict_event WHERE run_id=ANY(run_ids)));

    -- First stop all queue records. A caller has already locked the Site.
    DELETE FROM core.calibration_job WHERE site_id=p_site_id;

    -- Period-to-run links use a restrictive Run foreign key, and reports may
    -- directly reference Site Artifacts, so remove these before Runs/Artifacts.
    DELETE FROM reporting.long_term_report WHERE site_id=p_site_id;
    DELETE FROM reporting.site_analysis_period WHERE site_id=p_site_id;

    -- A calibration dataset can reference a Project/Run Artifact. Remove the
    -- dataset (and its grid cells) before any parent deletion cascades to that
    -- Artifact, including deletion of a Run or Project.
    DELETE FROM core.aerialdata_dataset
    WHERE calibration_id IN (
        SELECT calibration.id FROM core.calibration_version AS calibration
        JOIN core.camera AS camera ON camera.id=calibration.camera_id
        WHERE camera.site_id=p_site_id
    );

    -- Explicitly remove the restrictive physical-trajectory dependency chain.
    DELETE FROM analysis.conflict_zone_observation WHERE run_id=ANY(run_ids);
    DELETE FROM analysis.conflict_zone_run WHERE run_id=ANY(run_ids);
    DELETE FROM analysis.traffic_analysis_run WHERE run_id=ANY(run_ids);
    DELETE FROM analysis.br_analysis_run WHERE run_id=ANY(run_ids);
    DELETE FROM analysis.mdrac_analysis_run WHERE run_id=ANY(run_ids);
    DELETE FROM analysis.drac_analysis_run WHERE run_id=ANY(run_ids);
    DELETE FROM analysis.tgap_analysis_run WHERE run_id=ANY(run_ids);
    DELETE FROM analysis.sgap_analysis_run WHERE run_id=ANY(run_ids);
    DELETE FROM analysis.ppet_analysis_run WHERE run_id=ANY(run_ids);
    DELETE FROM analysis.pet_analysis_run WHERE run_id=ANY(run_ids);
    DELETE FROM analysis.ttc_analysis_run WHERE run_id=ANY(run_ids);
    DELETE FROM analysis.conflict_analysis_run WHERE run_id=ANY(run_ids);
    DELETE FROM analysis.sumo_run WHERE run_id=ANY(run_ids);
    DELETE FROM tracking.safety_track_qualification WHERE run_id=ANY(run_ids);
    DELETE FROM tracking.physical_kinematics_sample
    WHERE physical_track_run_id IN (
        SELECT id FROM tracking.physical_track_run WHERE run_id=ANY(run_ids)
    );
    DELETE FROM tracking.physical_kinematics_run
    WHERE physical_track_run_id IN (
        SELECT id FROM tracking.physical_track_run WHERE run_id=ANY(run_ids)
    );
    DELETE FROM tracking.physical_track_sample WHERE run_id=ANY(run_ids);
    DELETE FROM tracking.physical_track_run WHERE run_id=ANY(run_ids);

    -- Manifests and Project pointers are non-cascading back-references.
    UPDATE core.processing_run SET manifest_id=NULL WHERE id=ANY(run_ids);
    DELETE FROM storage.run_manifest WHERE run_id=ANY(run_ids);
    UPDATE core.project SET current_run_id=NULL,pending_run_id=NULL
    WHERE id=ANY(project_ids);
    DELETE FROM core.processing_run WHERE id=ANY(run_ids);
    GET DIAGNOSTICS deleted_runs = ROW_COUNT;

    DELETE FROM core.video_time_anchor
    WHERE time_basis_id IN (
        SELECT basis.id FROM core.video_time_basis AS basis
        JOIN core.video_asset AS asset ON asset.id=basis.video_asset_id
        JOIN core.project AS project ON project.id=asset.project_id
        WHERE project.site_id=p_site_id
    );
    DELETE FROM core.video_time_basis
    WHERE video_asset_id IN (
        SELECT asset.id FROM core.video_asset AS asset
        JOIN core.project AS project ON project.id=asset.project_id
        WHERE project.site_id=p_site_id
    );
    DELETE FROM core.project WHERE site_id=p_site_id;
    GET DIAGNOSTICS deleted_projects = ROW_COUNT;

    DELETE FROM storage.artifact WHERE id=ANY(artifact_ids);
    GET DIAGNOSTICS deleted_artifacts = ROW_COUNT;
    DELETE FROM core.camera WHERE site_id=p_site_id;
    DELETE FROM core.site WHERE id=p_site_id;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'Site % disappeared during deletion', p_site_id;
    END IF;
    IF EXISTS (SELECT 1 FROM core.site WHERE id=p_site_id)
       OR EXISTS (SELECT 1 FROM core.camera WHERE id=ANY(camera_ids))
       OR EXISTS (SELECT 1 FROM core.project WHERE id=ANY(project_ids))
       OR EXISTS (SELECT 1 FROM core.processing_run WHERE id=ANY(run_ids))
       OR EXISTS (SELECT 1 FROM storage.artifact WHERE id=ANY(artifact_ids)) THEN
        RAISE EXCEPTION 'Site % deletion verification found dependent rows', p_site_id;
    END IF;

    RETURN jsonb_build_object(
        'runs',deleted_runs,'projects',deleted_projects,'artifacts',deleted_artifacts,
        'conflict_events',coalesce(array_length(event_ids,1),0)
    );
END;
$$;

REVOKE ALL ON FUNCTION core.delete_site_owned_data(uuid) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION core.delete_site_owned_data(uuid) TO ssas_api;

COMMIT;
