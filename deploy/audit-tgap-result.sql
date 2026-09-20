\set ON_ERROR_STOP on

\if :{?run_id}
\else
\echo 'run_id psql variable is required'
\quit
\endif

BEGIN;

CREATE TEMP TABLE _tgap_result_context ON COMMIT DROP AS
SELECT analysis.id AS tgap_analysis_run_id,
       analysis.run_id,
       analysis.source_conflict_analysis_run_id,
       analysis.source_sgap_analysis_run_id,
       analysis.source_ttc_analysis_run_id,
       analysis.metric_version_id,
       analysis.version,
       analysis.source_signature,
       analysis.summary,
       sgap.metric_version_id AS sgap_metric_version_id
FROM analysis.tgap_analysis_run AS analysis
JOIN analysis.sgap_analysis_run AS sgap
  ON sgap.id=analysis.source_sgap_analysis_run_id
WHERE analysis.run_id=:'run_id'::uuid
  AND analysis.status='succeeded'
ORDER BY analysis.version DESC LIMIT 1;

CREATE TEMP TABLE _tgap_result_samples ON COMMIT DROP AS
SELECT tgap.event_id,tgap.frame_number,tgap.time_seconds,
       tgap.value,tgap.quality_flags,
       sgap.value AS source_sgap_m,
       source.ego_speed_mps
FROM _tgap_result_context AS context
JOIN analysis.conflict_event AS event
  ON event.conflict_analysis_run_id=context.source_conflict_analysis_run_id
JOIN analysis.conflict_participant AS ego
  ON ego.event_id=event.id AND ego.role='ego'
JOIN analysis.conflict_participant AS leader
  ON leader.event_id=event.id AND leader.role='foe'
JOIN analysis.conflict_metric_sample AS tgap
  ON tgap.event_id=event.id
 AND tgap.metric_version_id=context.metric_version_id
JOIN analysis.conflict_metric_sample AS sgap
  ON sgap.event_id=event.id
 AND sgap.metric_version_id=context.sgap_metric_version_id
 AND sgap.frame_number=tgap.frame_number
LEFT JOIN analysis.road_section_ttc_sample AS source
  ON source.ttc_analysis_run_id=context.source_ttc_analysis_run_id
 AND source.vehicle_id=ego.vehicle_id
 AND source.leader_vehicle_id=leader.vehicle_id
 AND source.frame_number=tgap.frame_number;

CREATE TEMP TABLE _tgap_result_values ON COMMIT DROP AS
SELECT value.event_id,value.value,value.value_time_seconds,value.quality_flags
FROM _tgap_result_context AS context
JOIN analysis.conflict_event AS event
  ON event.conflict_analysis_run_id=context.source_conflict_analysis_run_id
JOIN analysis.conflict_metric_value AS value
  ON value.event_id=event.id
 AND value.metric_version_id=context.metric_version_id
 AND value.aggregation='min';

DO $$
BEGIN
    IF (SELECT count(*) FROM _tgap_result_context) <> 1 THEN
        RAISE EXCEPTION 'TGAP result audit could not resolve one analysis';
    END IF;
    IF (SELECT count(*) FROM _tgap_result_values) <> 124 THEN
        RAISE EXCEPTION 'TGAP result does not contain 124 event values';
    END IF;
    IF (SELECT count(*) FROM _tgap_result_samples) <> 499 THEN
        RAISE EXCEPTION 'TGAP result does not contain 499 samples';
    END IF;
    IF EXISTS (
        SELECT event_id,frame_number
        FROM _tgap_result_samples
        GROUP BY event_id,frame_number
        HAVING count(*) <> 1
    ) THEN
        RAISE EXCEPTION 'TGAP result contains duplicate event/frame samples';
    END IF;
    IF EXISTS (
        SELECT 1 FROM _tgap_result_samples
        WHERE source_sgap_m IS NULL OR ego_speed_mps IS NULL
           OR ego_speed_mps <= 1e-6 OR value IS NULL
           OR abs(value-source_sgap_m/ego_speed_mps) > 1e-9
    ) THEN
        RAISE EXCEPTION 'stored TGAP differs from SGAP divided by ego speed';
    END IF;
    IF EXISTS (
        WITH minimum AS (
            SELECT DISTINCT ON (event_id)
                   event_id,value,time_seconds
            FROM _tgap_result_samples
            ORDER BY event_id,value,time_seconds,frame_number
        )
        SELECT 1
        FROM _tgap_result_values AS result
        JOIN minimum ON minimum.event_id=result.event_id
        WHERE abs(result.value-minimum.value) > 1e-9
           OR abs(result.value_time_seconds-minimum.time_seconds) > 1e-9
    ) THEN
        RAISE EXCEPTION 'event TGAP minimum does not match its sample series';
    END IF;
    IF (SELECT (summary->>'candidate_event_total')::integer
        FROM _tgap_result_context) <> 124
       OR (SELECT (summary->>'sample_total')::integer
           FROM _tgap_result_context) <> 499 THEN
        RAISE EXCEPTION 'TGAP immutable summary count mismatch';
    END IF;
END
$$;

SELECT context.tgap_analysis_run_id,context.version,
       context.metric_version_id,context.source_signature,
       count(DISTINCT value.event_id)::integer AS event_value_total,
       count(DISTINCT (sample.event_id,sample.frame_number))::integer
           AS sample_total,
       max(abs(sample.value-sample.source_sgap_m/sample.ego_speed_mps))
           AS maximum_formula_error_seconds
FROM _tgap_result_context AS context
JOIN _tgap_result_values AS value ON true
JOIN _tgap_result_samples AS sample ON sample.event_id=value.event_id
GROUP BY context.tgap_analysis_run_id,context.version,
         context.metric_version_id,context.source_signature;

WITH context AS (
    SELECT * FROM _tgap_result_context
), latest_pet AS (
    SELECT pet.id
    FROM analysis.pet_analysis_run AS pet
    JOIN context
      ON context.source_conflict_analysis_run_id
         =pet.source_conflict_analysis_run_id
    WHERE pet.status='succeeded'
    ORDER BY pet.version DESC LIMIT 1
), classified AS (
    SELECT value.event_id,value.value,event.qa_status,
           COALESCE(pet.geometry_valid,false) AS geometry_valid,
           COALESCE(pet.geometry_valid,false)
               AND event.qa_status<>'rejected' AS effective
    FROM _tgap_result_values AS value
    JOIN analysis.conflict_event AS event ON event.id=value.event_id
    LEFT JOIN latest_pet ON true
    LEFT JOIN analysis.conflict_pet_result AS pet
      ON pet.pet_analysis_run_id=latest_pet.id
     AND pet.source_event_id=value.event_id
)
SELECT count(*)::integer AS candidate_total,
       count(*) FILTER (WHERE geometry_valid)::integer AS geometry_valid_total,
       count(*) FILTER (
           WHERE geometry_valid AND qa_status='rejected'
       )::integer AS rejected_valid_total,
       count(*) FILTER (WHERE effective)::integer AS effective_total,
       min(value) FILTER (WHERE effective) AS effective_minimum_seconds,
       percentile_cont(0.5) WITHIN GROUP (ORDER BY value)
           FILTER (WHERE effective) AS effective_median_seconds,
       avg(value) FILTER (WHERE effective) AS effective_mean_seconds,
       percentile_cont(0.85) WITHIN GROUP (ORDER BY value)
           FILTER (WHERE effective) AS effective_p85_seconds,
       max(value) FILTER (WHERE effective) AS effective_maximum_seconds
FROM classified;

SELECT definition.code,count(*)::integer AS event_value_total
FROM _tgap_result_context AS context
JOIN analysis.conflict_event AS event
  ON event.conflict_analysis_run_id=context.source_conflict_analysis_run_id
JOIN analysis.conflict_metric_value AS value ON value.event_id=event.id
JOIN analysis.metric_version AS version ON version.id=value.metric_version_id
JOIN analysis.metric_definition AS definition
  ON definition.id=version.metric_definition_id
GROUP BY definition.code
ORDER BY definition.code;

ROLLBACK;

