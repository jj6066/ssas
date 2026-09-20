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

\if :{?samples_file}
\else
\echo 'samples_file psql variable is required'
\quit
\endif

\if :{?dry_run}
\else
\set dry_run 0
\endif

BEGIN;

CREATE TEMP TABLE _ppet_result_import (
    source_conflict_analysis_run_id uuid,
    source_conflict_version integer,
    source_conflict_signature text,
    source_pet_analysis_run_id uuid,
    source_pet_version integer,
    source_pet_signature text,
    ppet_source_signature text,
    prediction_window_seconds double precision,
    maximum_prediction_horizon_seconds double precision,
    minimum_speed_mps double precision,
    maximum_ppet_seconds double precision,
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
    participant_1_observed_arrival_time_seconds double precision,
    participant_2_observed_arrival_time_seconds double precision,
    prediction_sample_count integer,
    first_prediction_time_seconds double precision,
    last_prediction_time_seconds double precision,
    minimum_ppet_seconds double precision,
    minimum_ppet_time_seconds double precision,
    within_threshold boolean,
    overlap_at_minimum boolean,
    minimum_predicted_first_vehicle_id bigint,
    minimum_predicted_subsequent_vehicle_id bigint,
    minimum_first_remaining_distance_m double precision,
    minimum_subsequent_remaining_distance_m double precision,
    minimum_first_speed_mps double precision,
    minimum_subsequent_speed_mps double precision,
    minimum_first_predicted_arrival_time_seconds double precision,
    minimum_first_predicted_clearance_time_seconds double precision,
    minimum_subsequent_predicted_arrival_time_seconds double precision,
    applicability text,
    quality_flags jsonb
) ON COMMIT DROP;

CREATE TEMP TABLE _ppet_sample_import (
    ppet_source_signature text,
    source_event_id uuid,
    run_id uuid,
    frame_number bigint,
    time_seconds double precision,
    predicted_first_vehicle_id bigint,
    predicted_subsequent_vehicle_id bigint,
    first_remaining_distance_m double precision,
    subsequent_remaining_distance_m double precision,
    first_speed_mps double precision,
    subsequent_speed_mps double precision,
    first_predicted_arrival_time_seconds double precision,
    first_predicted_clearance_time_seconds double precision,
    subsequent_predicted_arrival_time_seconds double precision,
    predicted_reference_arrival_gap_seconds double precision,
    ppet_seconds double precision,
    within_threshold boolean,
    occupancy_overlap boolean,
    quality_flags jsonb
) ON COMMIT DROP;

COPY _ppet_result_import FROM :'results_file' WITH (FORMAT csv, HEADER true);
COPY _ppet_sample_import FROM :'samples_file' WITH (FORMAT csv, HEADER true);

CREATE TEMP TABLE _ppet_requested_run (
    run_id uuid PRIMARY KEY
) ON COMMIT DROP;
INSERT INTO _ppet_requested_run (run_id) VALUES (:'run_id'::uuid);

CREATE TEMP TABLE _ppet_sample_min ON COMMIT DROP AS
SELECT DISTINCT ON (source_event_id)
       source_event_id,ppet_seconds,time_seconds,
       predicted_first_vehicle_id,predicted_subsequent_vehicle_id,
       first_remaining_distance_m,subsequent_remaining_distance_m,
       first_speed_mps,subsequent_speed_mps,
       first_predicted_arrival_time_seconds,
       first_predicted_clearance_time_seconds,
       subsequent_predicted_arrival_time_seconds,
       within_threshold,occupancy_overlap
FROM _ppet_sample_import
ORDER BY source_event_id,ppet_seconds,time_seconds,frame_number;

DO $$
DECLARE
    source_conflict_id uuid;
    source_pet_id uuid;
    latest_conflict_id uuid;
    latest_pet_id uuid;
    expected_event_count integer;
    imported_event_count integer;
BEGIN
    IF (SELECT count(*) FROM _ppet_result_import)=0 THEN
        RAISE EXCEPTION 'PPET result import is empty';
    END IF;
    IF (
        SELECT count(DISTINCT ROW(
            source_conflict_analysis_run_id,source_conflict_version,
            source_conflict_signature,source_pet_analysis_run_id,
            source_pet_version,source_pet_signature,ppet_source_signature,
            prediction_window_seconds,maximum_prediction_horizon_seconds,
            minimum_speed_mps,maximum_ppet_seconds,run_id
        ))
        FROM _ppet_result_import
    ) <> 1 THEN
        RAISE EXCEPTION 'PPET import contains multiple analysis contexts';
    END IF;
    IF EXISTS (
        SELECT 1
        FROM _ppet_result_import
        CROSS JOIN _ppet_requested_run AS requested
        WHERE _ppet_result_import.run_id<>requested.run_id
    ) THEN
        RAISE EXCEPTION 'PPET import run_id differs from requested run';
    END IF;
    IF EXISTS (
        SELECT source_event_id
        FROM _ppet_result_import
        GROUP BY source_event_id HAVING count(*)<>1
    ) THEN
        RAISE EXCEPTION 'PPET import has duplicate result events';
    END IF;
    IF EXISTS (
        SELECT source_event_id,frame_number
        FROM _ppet_sample_import
        GROUP BY source_event_id,frame_number HAVING count(*)<>1
    ) THEN
        RAISE EXCEPTION 'PPET import has duplicate event/frame samples';
    END IF;

    SELECT source_conflict_analysis_run_id,source_pet_analysis_run_id
    INTO source_conflict_id,source_pet_id
    FROM _ppet_result_import LIMIT 1;

    SELECT id INTO latest_conflict_id
    FROM analysis.conflict_analysis_run
    WHERE run_id=(SELECT run_id FROM _ppet_requested_run)
      AND status='succeeded'
    ORDER BY version DESC LIMIT 1;
    IF latest_conflict_id IS DISTINCT FROM source_conflict_id THEN
        RAISE EXCEPTION
            'latest conflict analysis changed after PPET export: expected %, actual %',
            source_conflict_id,latest_conflict_id;
    END IF;

    SELECT id INTO latest_pet_id
    FROM analysis.pet_analysis_run
    WHERE run_id=(SELECT run_id FROM _ppet_requested_run)
      AND source_conflict_analysis_run_id=latest_conflict_id
      AND status='succeeded'
    ORDER BY version DESC LIMIT 1;
    IF latest_pet_id IS DISTINCT FROM source_pet_id THEN
        RAISE EXCEPTION
            'latest PET analysis changed after PPET export: expected %, actual %',
            source_pet_id,latest_pet_id;
    END IF;

    IF EXISTS (
        SELECT 1
        FROM _ppet_result_import AS imported
        JOIN analysis.conflict_analysis_run AS source
          ON source.id=imported.source_conflict_analysis_run_id
        WHERE source.version<>imported.source_conflict_version
           OR source.source_signature<>imported.source_conflict_signature
           OR source.run_id<>imported.run_id
    ) THEN
        RAISE EXCEPTION 'source conflict version/signature changed';
    END IF;
    IF EXISTS (
        SELECT 1
        FROM _ppet_result_import AS imported
        JOIN analysis.pet_analysis_run AS source
          ON source.id=imported.source_pet_analysis_run_id
        WHERE source.version<>imported.source_pet_version
           OR source.source_signature<>imported.source_pet_signature
           OR source.run_id<>imported.run_id
           OR source.source_conflict_analysis_run_id
                <>imported.source_conflict_analysis_run_id
    ) THEN
        RAISE EXCEPTION 'source PET version/signature changed';
    END IF;
    IF EXISTS (
        SELECT 1
        FROM _ppet_result_import AS imported
        JOIN analysis.conflict_event AS event
          ON event.id=imported.source_event_id
        WHERE event.conflict_analysis_run_id
                <>imported.source_conflict_analysis_run_id
           OR event.run_id<>imported.run_id
           OR event.qa_status<>imported.qa_status_snapshot
    ) THEN
        RAISE EXCEPTION 'source event identity or QA status changed after export';
    END IF;
    SELECT count(*) INTO expected_event_count
    FROM analysis.conflict_event
    WHERE conflict_analysis_run_id=source_conflict_id;
    SELECT count(*) INTO imported_event_count FROM _ppet_result_import;
    IF imported_event_count<>expected_event_count THEN
        RAISE EXCEPTION
            'PPET event count % differs from source event count %',
            imported_event_count,expected_event_count;
    END IF;

    IF EXISTS (
        SELECT 1
        FROM _ppet_sample_import AS sample
        LEFT JOIN _ppet_result_import AS result
          ON result.source_event_id=sample.source_event_id
         AND result.run_id=sample.run_id
         AND result.ppet_source_signature=sample.ppet_source_signature
        WHERE result.source_event_id IS NULL OR NOT result.geometry_valid
    ) THEN
        RAISE EXCEPTION 'PPET sample does not match a geometry-valid result';
    END IF;
    IF EXISTS (
        SELECT 1
        FROM _ppet_result_import AS result
        LEFT JOIN (
            SELECT source_event_id,count(*)::integer AS total
            FROM _ppet_sample_import GROUP BY source_event_id
        ) AS sample ON sample.source_event_id=result.source_event_id
        WHERE result.prediction_sample_count<>COALESCE(sample.total,0)
    ) THEN
        RAISE EXCEPTION 'PPET result sample counts do not match sample import';
    END IF;
    IF EXISTS (
        SELECT 1
        FROM _ppet_sample_import
        WHERE abs(
            ppet_seconds-GREATEST(
                0::double precision,
                subsequent_predicted_arrival_time_seconds
                    - first_predicted_clearance_time_seconds
            )
        )>1e-8
           OR occupancy_overlap<>(
               subsequent_predicted_arrival_time_seconds
                   <=first_predicted_clearance_time_seconds+1e-12
           )
    ) THEN
        RAISE EXCEPTION 'PPET sample formula audit failed';
    END IF;
    IF EXISTS (
        SELECT 1
        FROM _ppet_result_import AS result
        JOIN _ppet_sample_min AS minimum
          ON minimum.source_event_id=result.source_event_id
        WHERE abs(result.minimum_ppet_seconds-minimum.ppet_seconds)>1e-8
           OR abs(result.minimum_ppet_time_seconds-minimum.time_seconds)>1e-8
           OR result.minimum_predicted_first_vehicle_id
                <>minimum.predicted_first_vehicle_id
           OR result.minimum_predicted_subsequent_vehicle_id
                <>minimum.predicted_subsequent_vehicle_id
           OR result.overlap_at_minimum<>minimum.occupancy_overlap
    ) THEN
        RAISE EXCEPTION 'PPET event minimum differs from imported samples';
    END IF;
    IF EXISTS (
        SELECT 1
        FROM analysis.ppet_analysis_run AS existing
        JOIN _ppet_result_import AS imported
          ON imported.run_id=existing.run_id
         AND imported.ppet_source_signature=existing.source_signature
    ) THEN
        RAISE EXCEPTION 'identical PPET analysis already exists';
    END IF;
END
$$;

INSERT INTO analysis.metric_version
    (metric_definition_id,version,formula,threshold,parameters,
     sumo_version,effective_from)
SELECT definition.id,
       'validated-conflict-point-observed-path-cv-ppet-v1',
       'at prediction time t, arrival_i=t+remaining_observed_path_distance_i/current_speed_i; PPET=max(0, predicted subsequent front-reference arrival - (predicted first front-reference arrival + first vehicle length/current speed))',
       jsonb_build_object(
           'maximum_ppet_seconds',
               (SELECT maximum_ppet_seconds FROM _ppet_result_import LIMIT 1),
           'threshold_basis','same reporting ceiling as observed PET; not a validated risk grade'
       ),
       jsonb_build_object(
           'analysis_method','validated-conflict-point-observed-path-cv-ppet-v1',
           'prediction_model','constant-speed-along-realized-observed-path-v1',
           'prediction_window_seconds',
               (SELECT prediction_window_seconds FROM _ppet_result_import LIMIT 1),
           'maximum_prediction_horizon_seconds',
               (SELECT maximum_prediction_horizon_seconds FROM _ppet_result_import LIMIT 1),
           'minimum_speed_mps',
               (SELECT minimum_speed_mps FROM _ppet_result_import LIMIT 1),
           'vehicle_lengths_m_by_yolo_class',jsonb_build_object(
               '2',4.5,'3',2.1,'5',12.0,'7',8.0
           ),
           'vehicle_reference_assumption','front longitudinal reference',
           'path_model','remaining distance along realized observed smoothed path',
           'constant_speed_assumption',true,
           'retrospective_prediction',true,
           'zero_definition','predicted vehicle occupancy overlap at conflict point'
       ),
       (
           SELECT sumo.sumo_version
           FROM analysis.conflict_analysis_run AS conflict
           JOIN analysis.sumo_run AS sumo ON sumo.id=conflict.sumo_run_id
           WHERE conflict.id=(
               SELECT source_conflict_analysis_run_id
               FROM _ppet_result_import LIMIT 1
           )
       ),
       now()
FROM analysis.metric_definition AS definition
WHERE definition.code='PPET'
ON CONFLICT (metric_definition_id,version) DO NOTHING;

CREATE TEMP TABLE _ppet_context ON COMMIT DROP AS
SELECT imported.run_id,
       imported.source_conflict_analysis_run_id,
       imported.source_pet_analysis_run_id,
       pet.kinematics_run_id,
       metric_version.id AS metric_version_id,
       gen_random_uuid() AS ppet_analysis_run_id,
       (
           SELECT COALESCE(max(version),0)+1
           FROM analysis.ppet_analysis_run
           WHERE run_id=imported.run_id
       )::integer AS version,
       (
           SELECT COALESCE(max(attempt),0)+1
           FROM core.run_stage
           WHERE run_id=imported.run_id AND name='ppet'
       )::integer AS attempt,
       imported.ppet_source_signature,
       imported.prediction_window_seconds,
       imported.maximum_prediction_horizon_seconds,
       imported.minimum_speed_mps,
       imported.maximum_ppet_seconds
FROM (
    SELECT DISTINCT run_id,source_conflict_analysis_run_id,
           source_pet_analysis_run_id,ppet_source_signature,
           prediction_window_seconds,maximum_prediction_horizon_seconds,
           minimum_speed_mps,maximum_ppet_seconds
    FROM _ppet_result_import
) AS imported
JOIN analysis.pet_analysis_run AS pet
  ON pet.id=imported.source_pet_analysis_run_id
JOIN analysis.metric_definition AS definition ON definition.code='PPET'
JOIN analysis.metric_version AS metric_version
  ON metric_version.metric_definition_id=definition.id
 AND metric_version.version='validated-conflict-point-observed-path-cv-ppet-v1';

DO $$
BEGIN
    IF (SELECT count(*) FROM _ppet_context)<>1 THEN
        RAISE EXCEPTION 'could not create one PPET analysis context';
    END IF;
END
$$;

INSERT INTO core.run_stage
    (run_id,name,sequence,attempt,status,started_at)
SELECT run_id,'ppet',8,attempt,'running',now()
FROM _ppet_context;

INSERT INTO analysis.ppet_analysis_run (
    id,run_id,source_conflict_analysis_run_id,source_pet_analysis_run_id,
    kinematics_run_id,metric_version_id,version,status,method,formula,
    prediction_model,source_signature,parameters
)
SELECT ppet_analysis_run_id,run_id,source_conflict_analysis_run_id,
       source_pet_analysis_run_id,kinematics_run_id,metric_version_id,
       version,'running','validated-conflict-point-observed-path-cv-ppet-v1',
       'at prediction time t, arrival_i=t+remaining_observed_path_distance_i/current_speed_i; PPET=max(0, predicted subsequent front-reference arrival - (predicted first front-reference arrival + first vehicle length/current speed))',
       'constant-speed-along-realized-observed-path-v1',
       ppet_source_signature,
       jsonb_build_object(
           'source_conflict_analysis_run_id',source_conflict_analysis_run_id,
           'source_pet_analysis_run_id',source_pet_analysis_run_id,
           'prediction_window_seconds',prediction_window_seconds,
           'maximum_prediction_horizon_seconds',
               maximum_prediction_horizon_seconds,
           'minimum_speed_mps',minimum_speed_mps,
           'maximum_ppet_seconds',maximum_ppet_seconds,
           'vehicle_lengths_m_by_yolo_class',jsonb_build_object(
               '2',4.5,'3',2.1,'5',12.0,'7',8.0
           ),
           'vehicle_reference_assumption','front longitudinal reference',
           'path_model','remaining distance along realized observed smoothed path',
           'constant_speed_assumption',true,
           'retrospective_prediction',true,
           'rejected_results_effective',false
       )
FROM _ppet_context;

INSERT INTO analysis.conflict_ppet_result (
    ppet_analysis_run_id,source_conflict_analysis_run_id,
    source_pet_analysis_run_id,source_event_id,run_id,encounter_type,
    qa_status_snapshot,participant_1_vehicle_id,participant_2_vehicle_id,
    geometry_valid,effective_conflict,conflict_x_m,conflict_y_m,
    path_separation_m,participant_1_observed_arrival_time_seconds,
    participant_2_observed_arrival_time_seconds,prediction_sample_count,
    first_prediction_time_seconds,last_prediction_time_seconds,
    minimum_ppet_seconds,minimum_ppet_time_seconds,within_threshold,
    overlap_at_minimum,minimum_predicted_first_vehicle_id,
    minimum_predicted_subsequent_vehicle_id,
    minimum_first_remaining_distance_m,minimum_subsequent_remaining_distance_m,
    minimum_first_speed_mps,minimum_subsequent_speed_mps,
    minimum_first_predicted_arrival_time_seconds,
    minimum_first_predicted_clearance_time_seconds,
    minimum_subsequent_predicted_arrival_time_seconds,applicability,
    quality_flags
)
SELECT context.ppet_analysis_run_id,imported.source_conflict_analysis_run_id,
       imported.source_pet_analysis_run_id,imported.source_event_id,
       imported.run_id,imported.encounter_type,imported.qa_status_snapshot,
       imported.participant_1_vehicle_id,imported.participant_2_vehicle_id,
       imported.geometry_valid,imported.effective_conflict,
       imported.conflict_x_m,imported.conflict_y_m,imported.path_separation_m,
       imported.participant_1_observed_arrival_time_seconds,
       imported.participant_2_observed_arrival_time_seconds,
       imported.prediction_sample_count,imported.first_prediction_time_seconds,
       imported.last_prediction_time_seconds,imported.minimum_ppet_seconds,
       imported.minimum_ppet_time_seconds,imported.within_threshold,
       imported.overlap_at_minimum,
       imported.minimum_predicted_first_vehicle_id,
       imported.minimum_predicted_subsequent_vehicle_id,
       imported.minimum_first_remaining_distance_m,
       imported.minimum_subsequent_remaining_distance_m,
       imported.minimum_first_speed_mps,imported.minimum_subsequent_speed_mps,
       imported.minimum_first_predicted_arrival_time_seconds,
       imported.minimum_first_predicted_clearance_time_seconds,
       imported.minimum_subsequent_predicted_arrival_time_seconds,
       imported.applicability,COALESCE(imported.quality_flags,'[]'::jsonb)
FROM _ppet_result_import AS imported
CROSS JOIN _ppet_context AS context;

INSERT INTO analysis.conflict_ppet_sample (
    ppet_analysis_run_id,source_event_id,run_id,frame_number,time_seconds,
    predicted_first_vehicle_id,predicted_subsequent_vehicle_id,
    first_remaining_distance_m,subsequent_remaining_distance_m,
    first_speed_mps,subsequent_speed_mps,
    first_predicted_arrival_time_seconds,
    first_predicted_clearance_time_seconds,
    subsequent_predicted_arrival_time_seconds,
    predicted_reference_arrival_gap_seconds,ppet_seconds,within_threshold,
    occupancy_overlap,quality_flags
)
SELECT context.ppet_analysis_run_id,sample.source_event_id,sample.run_id,
       sample.frame_number,sample.time_seconds,
       sample.predicted_first_vehicle_id,
       sample.predicted_subsequent_vehicle_id,
       sample.first_remaining_distance_m,
       sample.subsequent_remaining_distance_m,sample.first_speed_mps,
       sample.subsequent_speed_mps,
       sample.first_predicted_arrival_time_seconds,
       sample.first_predicted_clearance_time_seconds,
       sample.subsequent_predicted_arrival_time_seconds,
       sample.predicted_reference_arrival_gap_seconds,sample.ppet_seconds,
       sample.within_threshold,sample.occupancy_overlap,
       COALESCE(sample.quality_flags,'[]'::jsonb)
FROM _ppet_sample_import AS sample
CROSS JOIN _ppet_context AS context;

WITH aggregate AS (
    SELECT jsonb_build_object(
        'ppet_analysis_run_id',context.ppet_analysis_run_id,
        'version',context.version,
        'source_signature',context.ppet_source_signature,
        'source_conflict_analysis_run_id',
            context.source_conflict_analysis_run_id,
        'source_pet_analysis_run_id',context.source_pet_analysis_run_id,
        'analysis_method','validated-conflict-point-observed-path-cv-ppet-v1',
        'prediction_model','constant-speed-along-realized-observed-path-v1',
        'metric_version_ids',jsonb_build_object('PPET',context.metric_version_id),
        'candidate_total',count(*),
        'geometry_valid_total',count(*) FILTER (WHERE result.geometry_valid),
        'rejected_valid_total',count(*) FILTER (
            WHERE result.geometry_valid AND result.qa_status_snapshot='rejected'
        ),
        'effective_conflict_total',count(*) FILTER (
            WHERE result.effective_conflict
        ),
        'calculated_ppet_total',count(result.minimum_ppet_seconds),
        'effective_ppet_total',count(result.minimum_ppet_seconds) FILTER (
            WHERE result.effective_conflict
        ),
        'effective_within_threshold_total',count(*) FILTER (
            WHERE result.effective_conflict AND result.within_threshold
        ),
        'overlap_event_total',count(*) FILTER (
            WHERE result.minimum_ppet_seconds=0
        ),
        'prediction_sample_total',sum(result.prediction_sample_count),
        'overlap_sample_total',(
            SELECT count(*)
            FROM analysis.conflict_ppet_sample AS sample
            WHERE sample.ppet_analysis_run_id=context.ppet_analysis_run_id
              AND sample.occupancy_overlap
        ),
        'applicability_counts',(
            SELECT jsonb_object_agg(applicability,total ORDER BY applicability)
            FROM (
                SELECT applicability,count(*) AS total
                FROM analysis.conflict_ppet_result
                WHERE ppet_analysis_run_id=context.ppet_analysis_run_id
                GROUP BY applicability
            ) AS counts
        ),
        'effective_minimum_ppet_seconds',jsonb_build_object(
            'count',count(result.minimum_ppet_seconds) FILTER (
                WHERE result.effective_conflict
            ),
            'min',min(result.minimum_ppet_seconds) FILTER (
                WHERE result.effective_conflict
            ),
            'median',percentile_cont(0.5) WITHIN GROUP
                (ORDER BY result.minimum_ppet_seconds) FILTER (
                    WHERE result.effective_conflict
                ),
            'mean',avg(result.minimum_ppet_seconds) FILTER (
                WHERE result.effective_conflict
            ),
            'p85',percentile_cont(0.85) WITHIN GROUP
                (ORDER BY result.minimum_ppet_seconds) FILTER (
                    WHERE result.effective_conflict
                ),
            'max',max(result.minimum_ppet_seconds) FILTER (
                WHERE result.effective_conflict
            )
        ),
        'parameters',jsonb_build_object(
            'prediction_window_seconds',context.prediction_window_seconds,
            'maximum_prediction_horizon_seconds',
                context.maximum_prediction_horizon_seconds,
            'minimum_speed_mps',context.minimum_speed_mps,
            'maximum_ppet_seconds',context.maximum_ppet_seconds
        )
    ) AS value
    FROM _ppet_context AS context
    JOIN analysis.conflict_ppet_result AS result
      ON result.ppet_analysis_run_id=context.ppet_analysis_run_id
    GROUP BY context.ppet_analysis_run_id,context.version,
             context.ppet_source_signature,
             context.source_conflict_analysis_run_id,
             context.source_pet_analysis_run_id,context.metric_version_id,
             context.prediction_window_seconds,
             context.maximum_prediction_horizon_seconds,
             context.minimum_speed_mps,context.maximum_ppet_seconds
)
UPDATE analysis.ppet_analysis_run AS analysis
SET status='succeeded',summary=aggregate.value,finished_at=now()
FROM _ppet_context AS context CROSS JOIN aggregate
WHERE analysis.id=context.ppet_analysis_run_id AND analysis.status='running';

UPDATE core.run_stage AS stage
SET status='succeeded',finished_at=now(),quality_summary=analysis.summary
FROM _ppet_context AS context
JOIN analysis.ppet_analysis_run AS analysis
  ON analysis.id=context.ppet_analysis_run_id
WHERE stage.run_id=context.run_id
  AND stage.name='ppet'
  AND stage.attempt=context.attempt
  AND stage.status='running';

SELECT context.ppet_analysis_run_id,context.version,
       context.source_conflict_analysis_run_id,
       context.source_pet_analysis_run_id,
       count(result.*)::integer AS candidate_total,
       count(*) FILTER (WHERE result.geometry_valid)::integer
           AS geometry_valid_total,
       count(*) FILTER (
           WHERE result.geometry_valid AND result.qa_status_snapshot='rejected'
       )::integer AS rejected_valid_total,
       count(*) FILTER (WHERE result.effective_conflict)::integer
           AS effective_conflict_total,
       count(result.minimum_ppet_seconds) FILTER (
           WHERE result.effective_conflict
       )::integer AS effective_ppet_total,
       sum(result.prediction_sample_count)::integer AS prediction_sample_total,
       min(result.minimum_ppet_seconds) FILTER (
           WHERE result.effective_conflict
       ) AS minimum_effective_ppet_seconds,
       max(result.minimum_ppet_seconds) FILTER (
           WHERE result.effective_conflict
       ) AS maximum_effective_ppet_seconds
FROM _ppet_context AS context
JOIN analysis.conflict_ppet_result AS result
  ON result.ppet_analysis_run_id=context.ppet_analysis_run_id
GROUP BY context.ppet_analysis_run_id,context.version,
         context.source_conflict_analysis_run_id,
         context.source_pet_analysis_run_id;

\if :dry_run
ROLLBACK;
\echo 'PPET dry run rolled back'
\else
COMMIT;
\echo 'PPET analysis committed'
\endif
