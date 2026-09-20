BEGIN;

ALTER TABLE core.site
    ADD COLUMN IF NOT EXISTS road_type text,
    ADD COLUMN IF NOT EXISTS data_purpose text;

ALTER TABLE core.camera
    ADD COLUMN IF NOT EXISTS lens text,
    ADD COLUMN IF NOT EXISTS mount_notes text;

COMMENT ON COLUMN core.site.road_type IS 'Road context such as intersection, road_segment, interchange, or other.';
COMMENT ON COLUMN core.site.data_purpose IS 'Authorized survey and analysis purpose for this site.';
COMMENT ON COLUMN core.camera.lens IS 'Camera lens or focal-length description.';
COMMENT ON COLUMN core.camera.mount_notes IS 'Mounting height, direction, occlusion, and installation notes.';

GRANT USAGE ON SCHEMA core, tracking, audit TO ssas_api;
GRANT SELECT, INSERT, UPDATE ON core.site, core.camera TO ssas_api;
GRANT SELECT ON core.calibration_version, core.project, core.video_asset, core.processing_run TO ssas_api;
GRANT SELECT ON tracking.normalized_track TO ssas_api;
GRANT INSERT ON audit.audit_event TO ssas_api;
GRANT USAGE, SELECT ON SEQUENCE audit.audit_event_id_seq TO ssas_api;

COMMIT;
