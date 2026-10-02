BEGIN;

-- `tracking.carlist` is the sole persisted observation stream.  These old
-- per-frame tables retain historical compatibility data only; their FK shape
-- requires a globally unique (run, vehicle, frame) parent in the retired
-- normalized_track_sample table.  That shape cannot model unverified carlist
-- detections (which deliberately share flag -1) and must not block publishing
-- current carlist-derived safety results.  Each child still has its Run-level
-- foreign key, which is the lifecycle/ownership boundary for derived results.
ALTER TABLE analysis.fhwa_ttc_sample
    DROP CONSTRAINT IF EXISTS fhwa_ttc_sample_run_id_vehicle_1_id_frame_number_fkey,
    DROP CONSTRAINT IF EXISTS fhwa_ttc_sample_run_id_vehicle_2_id_frame_number_fkey;

ALTER TABLE analysis.kinematics_sample
    DROP CONSTRAINT IF EXISTS kinematics_sample_run_id_vehicle_id_frame_number_fkey;

ALTER TABLE analysis.road_section_safety_sample
    DROP CONSTRAINT IF EXISTS road_section_safety_sample_run_id_vehicle_id_frame_number_fkey;

ALTER TABLE analysis.road_section_ttc_sample
    DROP CONSTRAINT IF EXISTS road_section_ttc_sample_run_id_vehicle_id_frame_number_fkey;

ALTER TABLE tracking.physical_track_sample
    DROP CONSTRAINT IF EXISTS physical_track_sample_run_id_vehicle_id_frame_number_fkey;

ALTER TABLE tracking.track_sample_source
    DROP CONSTRAINT IF EXISTS track_sample_source_run_id_vehicle_id_frame_number_fkey;

COMMIT;
