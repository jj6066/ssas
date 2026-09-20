\set ON_ERROR_STOP on

\if :{?run_id}
\else
\echo 'run_id psql variable is required'
\quit
\endif

BEGIN;

CREATE TEMP TABLE _drac_result_context ON COMMIT DROP AS
SELECT analysis.id AS drac_analysis_run_id,
       analysis.run_id,
       analysis.source_conflict_analysis_run_id,
       analysis.source_sgap_analysis_run_id,
       analysis.source_ttc_analysis_run_id,
       analysis.metric_version_id,
       analysis.version,
       analysis.source_signature,
       analysis.summary,
       sgap.metric_version_id AS sgap_metric_version_id
FROM analysis.drac_analysis_run AS analysis
JOIN analysis.sgap_analysis_run AS sgap
  ON sgap.id=analysis.source_sgap_analysis_run_id
WHERE analysis.run_id=:'run_id'::uuid
  AND analysis.status='succeeded'
ORDER BY analysis.version DESC LIMIT 1;

CREATE TEMP TABLE _drac_result_samples ON COMMIT DROP AS
SELECT drac.event_id,drac.frame_number,drac.time_seconds,
       drac.value,drac.quality_flags,
       sgap.value AS source_sgap_m,
       source.closing_speed_mps
FROM _drac_result_context AS context
JOIN analysis.conflict_event AS event
  ON event.conflict_analysis_run_id=context.source_conflict_analysis_run_id
JOIN analysis.conflict_participant AS ego
  ON ego.event_id=event.id AND ego.role='ego'
JOIN analysis.conflict_participant AS leader
  ON leader.event_id=event.id AND leader.role='foe'
JOIN analysis.conflict_metric_sample AS drac
  ON drac.event_id=event.id
 AND drac.metric_version_id=context.metric_version_id
JOIN analysis.conflict_metric_sample AS sgap
  ON sgap.event_id=event.id
 AND sgap.metric_version_id=context.sgap_metric_version_id
 AND sgap.frame_number=drac.frame_number
LEFT JOIN analysis.road_section_ttc_sample AS source
  ON source.ttc_analysis_run_id=context.source_ttc_analysis_run_id
 AND source.vehicle_id=ego.vehicle_id
 AND source.leader_vehicle_id=leader.vehicle_id
 AND source.frame_number=drac.frame_number;

CREATE TEMP TABLE _drac_result_values ON COMMIT DROP AS
SELECT value.event_id,value.value,value.value_time_seconds,value.quality_flags
FROM _drac_result_context AS context
JOIN analysis.conflict_event AS event
  ON event.conflict_analysis_run_id=context.source_conflict_analysis_run_id
JOIN analysis.conflict_metric_value AS value
  ON value.event_id=event.id
 AND value.metric_version_id=context.metric_version_id
 AND value.aggregation='max';

DO $$
BEGIN
    IF (SELECT count(*) FROM _drac_result_context) <> 1 THEN
        RAISE EXCEPTION 'DRAC result audit could not resolve one analysis';
    END IF;
    IF (SELECT count(*) FROM _drac_result_values) <> 124 THEN
        RAISE EXCEPTION 'DRAC result does not contain 124 event values';
    END IF;
    IF (SELECT count(*) FROM _drac_result_samples) <> 499 THEN
        RAISE EXCEPTION 'DRAC result does not contain 499 samples';
    END IF;
    IF EXISTS (
        SELECT event_id,frame_number
        FROM _drac_result_samples
        GROUP BY event_id,frame_number
        HAVING count(*) <> 1
    ) THEN
        RAISE EXCEPTION 'DRAC result contains duplicate event/frame samples';
    END IF;
    IF EXISTS (
        SELECT 1 FROM _drac_result_samples
        WHERE source_sgap_m IS NULL OR closing_speed_mps IS NULL
           OR source_sgap_m <= 0 OR closing_speed_mps <= 1e-6
           OR value IS NULL
           OR abs(
               value-closing_speed_mps*closing_speed_mps/(2*source_sgap_m)
           ) > 1e-9
    ) THEN
        RAISE EXCEPTION 'stored DRAC differs from closing speed squared over twice SGAP';
    END IF;
    IF EXISTS (
        SELECT 1 FROM _drac_result_samples
        WHERE value >= 15
          AND NOT quality_flags @> '["extreme_drac"]'::jsonb
    ) THEN
        RAISE EXCEPTION 'extreme DRAC sample is missing its QA flag';
    END IF;
    IF EXISTS (
        WITH maximum AS (
            SELECT DISTINCT ON (event_id)
                   event_id,value,time_seconds
            FROM _drac_result_samples
            ORDER BY event_id,value DESC,time_seconds,frame_number
        )
        SELECT 1
        FROM _drac_result_values AS result
        JOIN maximum ON maximum.event_id=result.event_id
        WHERE abs(result.value-maximum.value) > 1e-9
           OR abs(result.value_time_seconds-maximum.time_seconds) > 1e-9
    ) THEN
        RAISE EXCEPTION 'event DRAC maximum does not match its sample series';
    END IF;
    IF (SELECT (summary->>'candidate_event_total')::integer
        FROM _drac_result_context) <> 124
       OR (SELECT (summary->>'sample_total')::integer
           FROM _drac_result_context) <> 499 THEN
        RAISE EXCEPTION 'DRAC immutable summary count mismatch';
    END IF;
END
$$;

SELECT context.drac_analysis_run_id,context.version,
       context.metric_version_id,context.source_signature,
       (SELECT count(*)::integer FROM _drac_result_values)
           AS event_value_total,
       (SELECT count(*)::integer FROM _drac_result_samples)
           AS sample_total,
       (SELECT max(abs(
           sample.value-sample.closing_speed_mps*sample.closing_speed_mps
                        /(2*sample.source_sgap_m)
        )) FROM _drac_result_samples AS sample)
           AS maximum_formula_error_mps2,
       (SELECT min(value) FROM _drac_result_values)
           AS minimum_event_maximum_drac_mps2,
       (SELECT percentile_cont(0.5) WITHIN GROUP (ORDER BY value)
        FROM _drac_result_values)
           AS median_event_maximum_drac_mps2,
       (SELECT avg(value) FROM _drac_result_values)
           AS mean_event_maximum_drac_mps2,
       (SELECT percentile_cont(0.85) WITHIN GROUP (ORDER BY value)
        FROM _drac_result_values)
           AS p85_event_maximum_drac_mps2,
       (SELECT max(value) FROM _drac_result_values)
           AS maximum_event_maximum_drac_mps2
FROM _drac_result_context AS context;

SELECT event_id,frame_number,time_seconds,source_sgap_m,
       closing_speed_mps,value AS drac_mps2,quality_flags
FROM _drac_result_samples
ORDER BY value DESC,time_seconds,frame_number
LIMIT 5;

WITH context AS (
    SELECT * FROM _drac_result_context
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
    FROM _drac_result_values AS value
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
       min(value) FILTER (WHERE effective) AS effective_minimum_mps2,
       percentile_cont(0.5) WITHIN GROUP (ORDER BY value)
           FILTER (WHERE effective) AS effective_median_mps2,
       avg(value) FILTER (WHERE effective) AS effective_mean_mps2,
       percentile_cont(0.85) WITHIN GROUP (ORDER BY value)
           FILTER (WHERE effective) AS effective_p85_mps2,
       max(value) FILTER (WHERE effective) AS effective_maximum_mps2
FROM classified;

SELECT definition.code,count(*)::integer AS event_value_total
FROM _drac_result_context AS context
JOIN analysis.conflict_event AS event
  ON event.conflict_analysis_run_id=context.source_conflict_analysis_run_id
JOIN analysis.conflict_metric_value AS value ON value.event_id=event.id
JOIN analysis.metric_version AS version ON version.id=value.metric_version_id
JOIN analysis.metric_definition AS definition
  ON definition.id=version.metric_definition_id
GROUP BY definition.code
ORDER BY definition.code;

ROLLBACK;
