\set ON_ERROR_STOP on

\if :{?run_id}
\else
\echo 'run_id psql variable is required'
\quit
\endif

\if :{?results_file}
\else
\echo 'results_file psql variable is required'
\quit
\endif

\if :{?dry_run}
\else
\set dry_run 0
\endif

BEGIN;

CREATE TEMP TABLE _pet_import (
    source_conflict_analysis_run_id uuid,
    source_conflict_version integer,
    source_conflict_signature text,
    pet_source_signature text,
    geometry_tolerance_m double precision,
    trajectory_window_seconds double precision,
    maximum_pet_seconds double precision,
    source_event_id uuid,
    run_id uuid,
    encounter_type text,
    qa_status_snapshot text,
    participant_1_vehicle_id bigint,
    participant_2_vehicle_id bigint,
    geometry_valid boolean,
    effective_conflict boolean,
    conflict_x_m double precision,
    conflict_y_m double precision,
    path_separation_m double precision,
    encroaching_vehicle_id bigint,
    subsequent_vehicle_id bigint,
    encroaching_vehicle_length_m double precision,
    encroaching_arrival_time_seconds double precision,
    subsequent_arrival_time_seconds double precision,
    encroaching_departure_time_seconds double precision,
    reference_arrival_gap_seconds double precision,
    pet_seconds double precision,
    within_threshold boolean,
    applicability text,
    quality_flags jsonb
) ON COMMIT DROP;

COPY _pet_import FROM :'results_file' WITH (FORMAT csv, HEADER true);

CREATE TEMP TABLE _pet_requested_run (
    run_id uuid PRIMARY KEY
) ON COMMIT DROP;

INSERT INTO _pet_requested_run (run_id) VALUES (:'run_id'::uuid);

DO $$
DECLARE
    source_analysis_id uuid;
    latest_analysis_id uuid;
    expected_event_count integer;
    imported_event_count integer;
BEGIN
    IF (SELECT count(*) FROM _pet_import) = 0 THEN
        RAISE EXCEPTION 'PET import is empty';
    END IF;
    IF (
        SELECT count(DISTINCT ROW(
            source_conflict_analysis_run_id,
            source_conflict_version,
            source_conflict_signature,
            pet_source_signature,
            geometry_tolerance_m,
            trajectory_window_seconds,
            maximum_pet_seconds,
            run_id
        ))
        FROM _pet_import
    ) <> 1 THEN
        RAISE EXCEPTION 'PET import contains multiple analysis contexts';
    END IF;
    IF EXISTS (
        SELECT 1
        FROM _pet_import
        CROSS JOIN _pet_requested_run AS requested
        WHERE _pet_import.run_id <> requested.run_id
    ) THEN
        RAISE EXCEPTION 'PET import run_id differs from requested run';
    END IF;
    IF EXISTS (
        SELECT source_event_id
        FROM _pet_import
        GROUP BY source_event_id
        HAVING count(*) <> 1
    ) THEN
        RAISE EXCEPTION 'PET import has duplicate source events';
    END IF;

    SELECT source_conflict_analysis_run_id
    INTO source_analysis_id
    FROM _pet_import
    LIMIT 1;
    SELECT id
    INTO latest_analysis_id
    FROM analysis.conflict_analysis_run
    WHERE run_id=(SELECT run_id FROM _pet_requested_run)
      AND status='succeeded'
    ORDER BY version DESC
    LIMIT 1;
    IF latest_analysis_id IS DISTINCT FROM source_analysis_id THEN
        RAISE EXCEPTION
            'latest conflict analysis changed after PET export: expected %, actual %',
            source_analysis_id,latest_analysis_id;
    END IF;
    IF EXISTS (
        SELECT 1
        FROM _pet_import AS imported
        JOIN analysis.conflict_analysis_run AS source
          ON source.id=imported.source_conflict_analysis_run_id
        WHERE source.version <> imported.source_conflict_version
           OR source.source_signature <> imported.source_conflict_signature
           OR source.run_id <> imported.run_id
    ) THEN
        RAISE EXCEPTION 'source conflict version/signature changed';
    END IF;
    IF EXISTS (
        SELECT 1
        FROM _pet_import AS imported
        JOIN analysis.conflict_event AS event
          ON event.id=imported.source_event_id
        WHERE event.conflict_analysis_run_id
                  <> imported.source_conflict_analysis_run_id
           OR event.run_id <> imported.run_id
           OR event.qa_status <> imported.qa_status_snapshot
    ) THEN
        RAISE EXCEPTION 'source event identity or QA status changed after export';
    END IF;
    SELECT count(*) INTO expected_event_count
    FROM analysis.conflict_event
    WHERE conflict_analysis_run_id=source_analysis_id;
    SELECT count(*) INTO imported_event_count FROM _pet_import;
    IF imported_event_count <> expected_event_count THEN
        RAISE EXCEPTION
            'PET import event count % differs from source event count %',
            imported_event_count,expected_event_count;
    END IF;
    IF EXISTS (
        SELECT 1
        FROM analysis.pet_analysis_run AS existing
        JOIN _pet_import AS imported
          ON imported.run_id=existing.run_id
         AND imported.pet_source_signature=existing.source_signature
    ) THEN
        RAISE EXCEPTION 'identical PET analysis already exists';
    END IF;
END
$$;

INSERT INTO analysis.metric_version
    (metric_definition_id,version,formula,threshold,parameters,
     sumo_version,effective_from)
SELECT definition.id,
       'observed-conflict-point-vehicle-clearance-pet-v1',
       'max(0, subsequent vehicle front-reference arrival time at the validated conflict point - first vehicle rear-clearance time); rear-clearance is the observed time when the first vehicle front-reference has travelled one class-based vehicle length beyond that point',
       jsonb_build_object(
           'maximum_pet_seconds',(SELECT maximum_pet_seconds FROM _pet_import LIMIT 1),
           'threshold_basis','FHWA SSAM default maximum PET'
       ),
       jsonb_build_object(
           'analysis_method','observed-conflict-point-vehicle-clearance-pet-v1',
           'conflict_point_method','observed_polyline_closest_approach_v1',
           'geometry_tolerance_m',(SELECT geometry_tolerance_m FROM _pet_import LIMIT 1),
           'trajectory_window_seconds',(SELECT trajectory_window_seconds FROM _pet_import LIMIT 1),
           'vehicle_lengths_m_by_yolo_class',jsonb_build_object(
               '2',4.5,'3',2.1,'5',12.0,'7',8.0
           ),
           'vehicle_reference_assumption','front longitudinal reference',
           'uses_observed_path_distance',true,
           'constant_speed_assumption',false,
           'zero_definition','vehicle occupancy overlap at conflict point'
       ),
       (
           SELECT sumo.sumo_version
           FROM analysis.conflict_analysis_run AS conflict
           JOIN analysis.sumo_run AS sumo ON sumo.id=conflict.sumo_run_id
           WHERE conflict.id=(
               SELECT source_conflict_analysis_run_id FROM _pet_import LIMIT 1
           )
       ),
       now()
FROM analysis.metric_definition AS definition
WHERE definition.code='PET'
ON CONFLICT (metric_definition_id,version) DO NOTHING;

CREATE TEMP TABLE _pet_context ON COMMIT DROP AS
SELECT imported.run_id,
       imported.source_conflict_analysis_run_id,
       conflict.kinematics_run_id,
       metric_version.id AS metric_version_id,
       gen_random_uuid() AS pet_analysis_run_id,
       (
           SELECT COALESCE(max(version),0)+1
           FROM analysis.pet_analysis_run
           WHERE run_id=imported.run_id
       )::integer AS version,
       (
           SELECT COALESCE(max(attempt),0)+1
           FROM core.run_stage
           WHERE run_id=imported.run_id AND name='pet'
       )::integer AS attempt,
       imported.pet_source_signature,
       imported.geometry_tolerance_m,
       imported.trajectory_window_seconds,
       imported.maximum_pet_seconds
FROM (SELECT DISTINCT
          run_id,source_conflict_analysis_run_id,pet_source_signature,
          geometry_tolerance_m,trajectory_window_seconds,maximum_pet_seconds
      FROM _pet_import) AS imported
JOIN analysis.conflict_analysis_run AS conflict
  ON conflict.id=imported.source_conflict_analysis_run_id
JOIN analysis.metric_definition AS definition ON definition.code='PET'
JOIN analysis.metric_version AS metric_version
  ON metric_version.metric_definition_id=definition.id
 AND metric_version.version='observed-conflict-point-vehicle-clearance-pet-v1';

DO $$
BEGIN
    IF (SELECT count(*) FROM _pet_context) <> 1 THEN
        RAISE EXCEPTION 'could not create one PET analysis context';
    END IF;
END
$$;

INSERT INTO core.run_stage
    (run_id,name,sequence,attempt,status,started_at)
SELECT run_id,'pet',7,attempt,'running',now()
FROM _pet_context;

INSERT INTO analysis.pet_analysis_run
    (id,run_id,source_conflict_analysis_run_id,kinematics_run_id,
     metric_version_id,version,status,method,formula,source_signature,parameters)
SELECT pet_analysis_run_id,run_id,source_conflict_analysis_run_id,
       kinematics_run_id,metric_version_id,version,'running',
       'observed-conflict-point-vehicle-clearance-pet-v1',
       'max(0, subsequent vehicle front-reference arrival time at the validated conflict point - first vehicle rear-clearance time); rear-clearance is the observed time when the first vehicle front-reference has travelled one class-based vehicle length beyond that point',
       pet_source_signature,
       jsonb_build_object(
           'source_conflict_analysis_run_id',source_conflict_analysis_run_id,
           'conflict_point_method','observed_polyline_closest_approach_v1',
           'geometry_tolerance_m',geometry_tolerance_m,
           'trajectory_window_seconds',trajectory_window_seconds,
           'maximum_pet_seconds',maximum_pet_seconds,
           'vehicle_lengths_m_by_yolo_class',jsonb_build_object(
               '2',4.5,'3',2.1,'5',12.0,'7',8.0
           ),
           'vehicle_reference_assumption','front longitudinal reference',
           'uses_observed_path_distance',true,
           'constant_speed_assumption',false,
           'rejected_results_effective',false
       )
FROM _pet_context;

INSERT INTO analysis.conflict_pet_result (
    pet_analysis_run_id,source_conflict_analysis_run_id,source_event_id,
    run_id,encounter_type,qa_status_snapshot,participant_1_vehicle_id,
    participant_2_vehicle_id,geometry_valid,effective_conflict,
    conflict_x_m,conflict_y_m,path_separation_m,encroaching_vehicle_id,
    subsequent_vehicle_id,encroaching_vehicle_length_m,
    encroaching_arrival_time_seconds,subsequent_arrival_time_seconds,
    encroaching_departure_time_seconds,reference_arrival_gap_seconds,
    pet_seconds,within_threshold,applicability,quality_flags
)
SELECT context.pet_analysis_run_id,imported.source_conflict_analysis_run_id,
       imported.source_event_id,imported.run_id,imported.encounter_type,
       imported.qa_status_snapshot,imported.participant_1_vehicle_id,
       imported.participant_2_vehicle_id,imported.geometry_valid,
       imported.effective_conflict,imported.conflict_x_m,imported.conflict_y_m,
       imported.path_separation_m,imported.encroaching_vehicle_id,
       imported.subsequent_vehicle_id,imported.encroaching_vehicle_length_m,
       imported.encroaching_arrival_time_seconds,
       imported.subsequent_arrival_time_seconds,
       imported.encroaching_departure_time_seconds,
       imported.reference_arrival_gap_seconds,imported.pet_seconds,
       imported.within_threshold,imported.applicability,
       COALESCE(imported.quality_flags,'[]'::jsonb)
FROM _pet_import AS imported
CROSS JOIN _pet_context AS context;

WITH aggregate AS (
    SELECT jsonb_build_object(
        'pet_analysis_run_id',context.pet_analysis_run_id,
        'version',context.version,
        'source_signature',context.pet_source_signature,
        'source_conflict_analysis_run_id',context.source_conflict_analysis_run_id,
        'analysis_method','observed-conflict-point-vehicle-clearance-pet-v1',
        'metric_version_ids',jsonb_build_object('PET',context.metric_version_id),
        'candidate_total',count(*),
        'geometry_valid_total',count(*) FILTER (WHERE result.geometry_valid),
        'rejected_valid_total',count(*) FILTER (
            WHERE result.geometry_valid AND result.qa_status_snapshot='rejected'
        ),
        'effective_conflict_total',count(*) FILTER (WHERE result.effective_conflict),
        'calculated_pet_total',count(result.pet_seconds),
        'effective_pet_total',count(result.pet_seconds) FILTER (
            WHERE result.effective_conflict
        ),
        'effective_within_threshold_total',count(*) FILTER (
            WHERE result.effective_conflict AND result.within_threshold
        ),
        'zero_pet_total',count(*) FILTER (WHERE result.pet_seconds=0),
        'applicability_counts',(
            SELECT jsonb_object_agg(applicability,total ORDER BY applicability)
            FROM (
                SELECT applicability,count(*) AS total
                FROM analysis.conflict_pet_result
                WHERE pet_analysis_run_id=context.pet_analysis_run_id
                GROUP BY applicability
            ) AS counts
        ),
        'effective_pet_seconds',jsonb_build_object(
            'count',count(result.pet_seconds) FILTER (WHERE result.effective_conflict),
            'min',min(result.pet_seconds) FILTER (WHERE result.effective_conflict),
            'median',percentile_cont(0.5) WITHIN GROUP
                (ORDER BY result.pet_seconds) FILTER (WHERE result.effective_conflict),
            'mean',avg(result.pet_seconds) FILTER (WHERE result.effective_conflict),
            'p85',percentile_cont(0.85) WITHIN GROUP
                (ORDER BY result.pet_seconds) FILTER (WHERE result.effective_conflict),
            'max',max(result.pet_seconds) FILTER (WHERE result.effective_conflict)
        ),
        'parameters',jsonb_build_object(
            'geometry_tolerance_m',context.geometry_tolerance_m,
            'trajectory_window_seconds',context.trajectory_window_seconds,
            'maximum_pet_seconds',context.maximum_pet_seconds
        )
    ) AS value
    FROM _pet_context AS context
    JOIN analysis.conflict_pet_result AS result
      ON result.pet_analysis_run_id=context.pet_analysis_run_id
    GROUP BY context.pet_analysis_run_id,context.version,
             context.pet_source_signature,context.source_conflict_analysis_run_id,
             context.metric_version_id,context.geometry_tolerance_m,
             context.trajectory_window_seconds,context.maximum_pet_seconds
)
UPDATE analysis.pet_analysis_run AS analysis
SET status='succeeded',summary=aggregate.value,finished_at=now()
FROM _pet_context AS context CROSS JOIN aggregate
WHERE analysis.id=context.pet_analysis_run_id AND analysis.status='running';

UPDATE core.run_stage AS stage
SET status='succeeded',finished_at=now(),quality_summary=analysis.summary
FROM _pet_context AS context
JOIN analysis.pet_analysis_run AS analysis
  ON analysis.id=context.pet_analysis_run_id
WHERE stage.run_id=context.run_id
  AND stage.name='pet'
  AND stage.attempt=context.attempt
  AND stage.status='running';

SELECT context.pet_analysis_run_id,
       context.version,
       context.source_conflict_analysis_run_id,
       count(result.*)::integer AS candidate_total,
       count(*) FILTER (WHERE result.geometry_valid)::integer
           AS geometry_valid_total,
       count(*) FILTER (
           WHERE result.geometry_valid AND result.qa_status_snapshot='rejected'
       )::integer AS rejected_valid_total,
       count(*) FILTER (WHERE result.effective_conflict)::integer
           AS effective_conflict_total,
       count(result.pet_seconds) FILTER (
           WHERE result.effective_conflict
       )::integer AS effective_pet_total,
       count(*) FILTER (
           WHERE result.effective_conflict AND result.within_threshold
       )::integer AS effective_within_threshold_total,
       min(result.pet_seconds) FILTER (WHERE result.effective_conflict)
           AS minimum_effective_pet_seconds,
       max(result.pet_seconds) FILTER (WHERE result.effective_conflict)
           AS maximum_effective_pet_seconds
FROM _pet_context AS context
JOIN analysis.conflict_pet_result AS result
  ON result.pet_analysis_run_id=context.pet_analysis_run_id
GROUP BY context.pet_analysis_run_id,context.version,
         context.source_conflict_analysis_run_id;

\if :dry_run
ROLLBACK;
\echo 'PET dry run rolled back'
\else
COMMIT;
\echo 'PET analysis committed'
\endif
