BEGIN;

GRANT USAGE ON SCHEMA analysis, tracking TO ssas_api;
GRANT SELECT ON core.run_stage TO ssas_api;
GRANT SELECT ON tracking.normalized_track, tracking.normalized_track_sample,
    tracking.track_sample_source, tracking.track_identity_map TO ssas_api;
GRANT SELECT ON analysis.kinematics_run, analysis.vehicle_kinematics_summary,
    analysis.kinematics_sample TO ssas_api;

COMMIT;
