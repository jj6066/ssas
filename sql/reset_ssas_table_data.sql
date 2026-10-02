-- Development-data reset only. All SSAS application rows in iam, core,
-- tracking, analysis, storage, reporting, review, and audit are
-- removed. Schemas, functions, indexes, and PostGIS spatial_ref_sys are kept.
-- Statements are ordered from foreign-key children to parents and autocommit.

DELETE FROM audit.audit_event;

-- This is the only non-cascading reference from durable calibration metadata
-- to an Artifact.  Clear it before any reset deletion can reach artifacts.
UPDATE core.aerialdata_dataset SET source_artifact_id=NULL;

DELETE FROM review.review_decision;
DELETE FROM review.review_task;

DELETE FROM reporting.recommendation;
DELETE FROM reporting.long_term_report;
DELETE FROM reporting.site_metric_summary;
DELETE FROM reporting.site_analysis_period_run;
DELETE FROM reporting.site_analysis_period;

DELETE FROM analysis.conflict_ppet_sample;
DELETE FROM analysis.conflict_ppet_result;
DELETE FROM analysis.conflict_pet_result;
DELETE FROM analysis.fhwa_ttc_sample;
DELETE FROM analysis.road_section_ttc_sample;
DELETE FROM analysis.road_section_safety_sample;
DELETE FROM analysis.conflict_metric_sample;
DELETE FROM analysis.conflict_metric_value;
DELETE FROM analysis.conflict_participant;
DELETE FROM analysis.conflict_zone_observation;
DELETE FROM analysis.conflict_zone;
DELETE FROM analysis.conflict_zone_run;
DELETE FROM analysis.hard_braking_event;
DELETE FROM analysis.hard_acceleration_event;
DELETE FROM analysis.vehicle_operation_summary;
DELETE FROM analysis.vehicle_stop_episode;
DELETE FROM analysis.queue_episode;
DELETE FROM analysis.traffic_spatial_cell;
DELETE FROM analysis.traffic_interval_summary;
DELETE FROM analysis.traffic_line_crossing;
DELETE FROM analysis.traffic_analysis_area;
DELETE FROM analysis.traffic_detection_line;
DELETE FROM analysis.traffic_lane_geometry;
DELETE FROM analysis.traffic_analysis_run;
DELETE FROM analysis.traffic_geometry_version;
DELETE FROM analysis.br_analysis_run;
DELETE FROM analysis.mdrac_analysis_run;
DELETE FROM analysis.drac_analysis_run;
DELETE FROM analysis.tgap_analysis_run;
DELETE FROM analysis.sgap_analysis_run;
DELETE FROM analysis.ppet_analysis_run;
DELETE FROM analysis.pet_analysis_run;
UPDATE analysis.ttc_analysis_run SET supersedes_id=NULL;
DELETE FROM analysis.ttc_analysis_run;
UPDATE analysis.conflict_analysis_run SET supersedes_id=NULL;
DELETE FROM analysis.conflict_analysis_run;
DELETE FROM analysis.conflict_event;
DELETE FROM analysis.video_traffic_summary;
DELETE FROM analysis.vehicle_kinematics_summary;
DELETE FROM analysis.kinematics_sample;
DELETE FROM analysis.sumo_run;
DELETE FROM analysis.kinematics_run;
-- analysis.metric_definition and analysis.metric_version are immutable metric
-- registry data.  They are initialized by migrations and deliberately survive
-- a development-data reset.

DELETE FROM tracking.safety_track_qualification;
DELETE FROM tracking.physical_kinematics_sample;
DELETE FROM tracking.physical_kinematics_run;
DELETE FROM tracking.physical_track_sample;
DELETE FROM tracking.physical_track_run;
DELETE FROM tracking.track_sample_source;
DELETE FROM tracking.normalized_track_sample;
DELETE FROM tracking.track_identity_map;
DELETE FROM tracking.normalized_track;
DELETE FROM tracking.raw_track_sample;

UPDATE core.processing_run SET manifest_id=NULL;
DELETE FROM storage.run_manifest;
UPDATE core.project SET current_run_id=NULL,pending_run_id=NULL;
DELETE FROM core.analysis_job;
DELETE FROM core.run_stage;
DELETE FROM core.processing_run;
DELETE FROM core.video_time_anchor;
UPDATE core.video_time_basis SET supersedes_id=NULL;
DELETE FROM core.video_time_basis;
DELETE FROM core.calibration_job;
DELETE FROM core.video_asset;
DELETE FROM core.project;
DELETE FROM core.aerialdata;
DELETE FROM core.aerialdata_dataset;
DELETE FROM core.road_lane_geometry;
DELETE FROM core.road_geometry;
DELETE FROM storage.artifact;
UPDATE core.camera SET active_calibration_id=NULL;
UPDATE core.calibration_version SET supersedes_id=NULL;
DELETE FROM core.calibration_version;
DELETE FROM core.camera;
DELETE FROM core.site;

DELETE FROM iam.auth_session;
DELETE FROM iam.email_verification_code;
DELETE FROM iam.external_identity;
DELETE FROM iam.oauth_state;
DELETE FROM iam.login_attempt;
DELETE FROM iam.user_profile;
DELETE FROM iam.workspace_member;
DELETE FROM iam.workspace;
DELETE FROM iam.app_user;
