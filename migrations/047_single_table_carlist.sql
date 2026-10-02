-- Single current-state per-frame vehicle observation store.
-- observation_id identifies a row for safe updates; it does not constrain the
-- number of vehicles in a frame.  All calculation-state fields are nullable
-- until their owning pipeline stage has completed.

BEGIN;

CREATE TABLE IF NOT EXISTS tracking.carlist (
    observation_id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    run_id uuid NOT NULL REFERENCES core.processing_run(id) ON DELETE CASCADE,

    frameid bigint NOT NULL,
    image_time_seconds double precision NOT NULL,
    physical_time_seconds double precision,

    classid integer,
    confidence double precision,
    bbox_left double precision,
    bbox_top double precision,
    bbox_width double precision,
    bbox_height double precision,
    bottom_center_x_px double precision NOT NULL,
    bottom_center_y_px double precision NOT NULL,
    bottom_center_x_m double precision,
    bottom_center_y_m double precision,
    latitude double precision,
    longitude double precision,

    raw_track_id bigint,
    flag bigint,
    direction integer,
    source_kind text,

    center_x_m double precision,
    center_y_m double precision,
    safety_heading_rad double precision,
    speed_mps double precision,
    acceleration_mps2 double precision,
    derivative_valid boolean
);

CREATE INDEX IF NOT EXISTS carlist_run_frame_idx
    ON tracking.carlist (run_id, frameid);

CREATE INDEX IF NOT EXISTS carlist_run_flag_frame_idx
    ON tracking.carlist (run_id, flag, frameid);

COMMENT ON TABLE tracking.carlist IS
    'The sole per-frame vehicle-observation table.  frameid is deliberately non-unique; observation_id is technical row identity only.';
COMMENT ON COLUMN tracking.carlist.bottom_center_x_px IS
    'Raw calibrated detection-box bottom-centre X anchor retained for lineage and QA.';
COMMENT ON COLUMN tracking.carlist.bottom_center_y_px IS
    'Raw calibrated detection-box bottom-centre Y anchor retained for lineage and QA.';
COMMENT ON COLUMN tracking.carlist.center_x_m IS
    'Canonical vehicle-centre X used by safety geometry, derived from the raw bottom-centre anchor.';
COMMENT ON COLUMN tracking.carlist.center_y_m IS
    'Canonical vehicle-centre Y used by safety geometry, derived from the raw bottom-centre anchor.';
COMMENT ON COLUMN tracking.carlist.flag IS
    'Verified OC-SORT vehicle ID; -1 denotes an invalid trajectory and NULL is not yet verified.';
COMMENT ON COLUMN tracking.carlist.source_kind IS
    'Observation origin: detected or interpolated.';

GRANT SELECT, INSERT, UPDATE, DELETE ON tracking.carlist TO ssas_api;
GRANT USAGE, SELECT ON SEQUENCE tracking.carlist_observation_id_seq TO ssas_api;

COMMIT;
