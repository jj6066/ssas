\set ON_ERROR_STOP on

\if :{?run_id}
\else
\echo 'run_id psql variable is required'
\quit
\endif

BEGIN;

CREATE TEMP TABLE _mdrac_result_context ON COMMIT DROP AS
SELECT analysis.id AS mdrac_analysis_run_id,
       analysis.run_id,
       analysis.source_conflict_analysis_run_id,
       analysis.source_sgap_analysis_run_id,
       analysis.source_ttc_analysis_run_id,
       analysis.source_drac_analysis_run_id,
       analysis.metric_version_id,
       analysis.version,
       analysis.source_signature,
       analysis.parameters,
       analysis.summary,
       sgap.metric_version_id AS sgap_metric_version_id,
       drac.metric_version_id AS drac_metric_version_id
FROM analysis.mdrac_analysis_run AS analysis
JOIN analysis.sgap_analysis_run AS sgap
  ON sgap.id=analysis.source_sgap_analysis_run_id
JOIN analysis.drac_analysis_run AS drac
  ON drac.id=analysis.source_drac_analysis_run_id
WHERE analysis.run_id=:'run_id'::uuid
  AND analysis.status='succeeded'
ORDER BY analysis.version DESC LIMIT 1;

CREATE TEMP TABLE _mdrac_result_samples ON COMMIT DROP AS
SELECT mdrac.event_id,mdrac.frame_number,mdrac.time_seconds,
       mdrac.value,mdrac.quality_flags,
       sgap.value AS source_sgap_m,
       source.physical_gap_m,source.closing_speed_mps,source.ttc_seconds,
       drac.value AS source_drac_mps2
FROM _mdrac_result_context AS context
JOIN analysis.conflict_event AS event
  ON event.conflict_analysis_run_id=context.source_conflict_analysis_run_id
JOIN analysis.conflict_participant AS ego
  ON ego.event_id=event.id AND ego.role='ego'
JOIN analysis.conflict_participant AS leader
  ON leader.event_id=event.id AND leader.role='foe'
JOIN analysis.conflict_metric_sample AS mdrac
  ON mdrac.event_id=event.id
 AND mdrac.metric_version_id=context.metric_version_id
JOIN analysis.conflict_metric_sample AS sgap
  ON sgap.event_id=event.id
 AND sgap.metric_version_id=context.sgap_metric_version_id
 AND sgap.frame_number=mdrac.frame_number
LEFT JOIN analysis.road_section_ttc_sample AS source
  ON source.ttc_analysis_run_id=context.source_ttc_analysis_run_id
 AND source.vehicle_id=ego.vehicle_id
 AND source.leader_vehicle_id=leader.vehicle_id
 AND source.frame_number=mdrac.frame_number
LEFT JOIN analysis.conflict_metric_sample AS drac
  ON drac.event_id=event.id
 AND drac.metric_version_id=context.drac_metric_version_id
 AND drac.frame_number=mdrac.frame_number;

CREATE TEMP TABLE _mdrac_result_values ON COMMIT DROP AS
SELECT value.event_id,value.value,value.value_time_seconds,value.quality_flags
FROM _mdrac_result_context AS context
JOIN analysis.conflict_event AS event
  ON event.conflict_analysis_run_id=context.source_conflict_analysis_run_id
JOIN analysis.conflict_metric_value AS value
  ON value.event_id=event.id
 AND value.metric_version_id=context.metric_version_id
 AND value.aggregation='max';

CREATE TEMP TABLE _mdrac_expected_values ON COMMIT DROP AS
SELECT event.id AS event_id,
       maximum.value,maximum.time_seconds,
       EXISTS (
           SELECT 1 FROM _mdrac_result_samples AS sample
           WHERE sample.event_id=event.id AND sample.ttc_seconds <= 1.0
       ) AS contains_ttc_at_or_below_prt
FROM _mdrac_result_context AS context
JOIN analysis.conflict_event AS event
  ON event.conflict_analysis_run_id=context.source_conflict_analysis_run_id
LEFT JOIN LATERAL (
    SELECT sample.value,sample.time_seconds
    FROM _mdrac_result_samples AS sample
    WHERE sample.event_id=event.id AND sample.value IS NOT NULL
    ORDER BY sample.value DESC,sample.time_seconds,sample.frame_number
    LIMIT 1
) AS maximum ON true;

DO $$
BEGIN
    IF (SELECT count(*) FROM _mdrac_result_context) <> 1 THEN
        RAISE EXCEPTION 'MDRAC result audit could not resolve one analysis';
    END IF;
    IF (SELECT count(*) FROM _mdrac_result_values) <> 124 THEN
        RAISE EXCEPTION 'MDRAC result does not contain 124 event values';
    END IF;
    IF (SELECT count(*) FROM _mdrac_result_samples) <> 499 THEN
        RAISE EXCEPTION 'MDRAC result does not contain 499 samples';
    END IF;
    IF EXISTS (
        SELECT event_id,frame_number
        FROM _mdrac_result_samples
        GROUP BY event_id,frame_number
        HAVING count(*) <> 1
    ) THEN
        RAISE EXCEPTION 'MDRAC result contains duplicate event/frame samples';
    END IF;
    IF EXISTS (
        SELECT 1 FROM _mdrac_result_samples
        WHERE source_sgap_m IS NULL OR physical_gap_m IS NULL
           OR closing_speed_mps IS NULL OR ttc_seconds IS NULL
           OR source_drac_mps2 IS NULL
           OR abs(source_sgap_m-physical_gap_m) > 1e-9
           OR abs(ttc_seconds-source_sgap_m/closing_speed_mps) > 1e-9
           OR abs(
               source_drac_mps2
               -closing_speed_mps*closing_speed_mps/(2*source_sgap_m)
           ) > 1e-9
    ) THEN
        RAISE EXCEPTION 'stored MDRAC has inconsistent source metrics';
    END IF;
    IF EXISTS (
        SELECT 1 FROM _mdrac_result_samples
        WHERE (
                ttc_seconds > 1.0
                AND (
                    value IS NULL
                    OR abs(
                        value-closing_speed_mps/(2*(ttc_seconds-1.0))
                    ) > 1e-9
                )
              )
           OR (ttc_seconds <= 1.0 AND value IS NOT NULL)
    ) THEN
        RAISE EXCEPTION 'stored MDRAC differs from the versioned PRT formula';
    END IF;
    IF EXISTS (
        SELECT 1 FROM _mdrac_result_samples
        WHERE ttc_seconds <= 1.0
          AND NOT quality_flags @> '["mdrac_undefined_at_or_below_prt"]'::jsonb
    ) THEN
        RAISE EXCEPTION 'non-finite MDRAC sample is missing its QA flag';
    END IF;
    IF EXISTS (
        SELECT 1 FROM _mdrac_result_samples
        WHERE ttc_seconds > 1.0 AND ttc_seconds-1.0 <= 0.1
          AND NOT quality_flags @> '["mdrac_near_prt_boundary"]'::jsonb
    ) THEN
        RAISE EXCEPTION 'PRT-boundary-sensitive MDRAC sample is missing its QA flag';
    END IF;
    IF EXISTS (
        SELECT 1
        FROM _mdrac_result_values AS result
        JOIN _mdrac_expected_values AS expected USING (event_id)
        WHERE (expected.value IS NULL AND (
                   result.value IS NOT NULL
                   OR result.value_time_seconds IS NOT NULL
              ))
           OR (expected.value IS NOT NULL AND (
                   result.value IS NULL
                   OR abs(result.value-expected.value) > 1e-9
                   OR abs(result.value_time_seconds-expected.time_seconds) > 1e-9
              ))
    ) THEN
        RAISE EXCEPTION 'event MDRAC maximum does not match its sample series';
    END IF;
    IF EXISTS (
        SELECT 1
        FROM _mdrac_result_values AS result
        JOIN _mdrac_expected_values AS expected USING (event_id)
        WHERE expected.contains_ttc_at_or_below_prt
          AND expected.value IS NOT NULL
          AND NOT result.quality_flags
              @> '["contains_mdrac_undefined_at_or_below_prt"]'::jsonb
    ) THEN
        RAISE EXCEPTION 'mixed finite/non-finite MDRAC event is missing its QA flag';
    END IF;
    IF (SELECT (summary->>'candidate_event_total')::integer
        FROM _mdrac_result_context) <> 124
       OR (SELECT (summary->>'sample_total')::integer
           FROM _mdrac_result_context) <> 499 THEN
        RAISE EXCEPTION 'MDRAC immutable summary count mismatch';
    END IF;
END
$$;

SELECT context.mdrac_analysis_run_id,context.version,
       context.metric_version_id,context.source_signature,
       (context.parameters->>'perception_reaction_time_seconds')::double precision
           AS perception_reaction_time_seconds,
       (SELECT count(*)::integer FROM _mdrac_result_values)
           AS event_value_total,
       (SELECT count(value)::integer FROM _mdrac_result_values)
           AS finite_event_value_total,
       (SELECT count(*)::integer FROM _mdrac_result_samples)
           AS sample_total,
       (SELECT count(value)::integer FROM _mdrac_result_samples)
           AS finite_sample_total,
       (SELECT max(abs(
           sample.value
           -sample.closing_speed_mps/(2*(sample.ttc_seconds-1.0))
        )) FROM _mdrac_result_samples AS sample
        WHERE sample.value IS NOT NULL)
           AS maximum_formula_error_mps2,
       (SELECT min(value) FROM _mdrac_result_values)
           AS minimum_event_maximum_finite_mdrac_mps2,
       (SELECT percentile_cont(0.5) WITHIN GROUP (ORDER BY value)
        FROM _mdrac_result_values)
           AS median_event_maximum_finite_mdrac_mps2,
       (SELECT avg(value) FROM _mdrac_result_values)
           AS mean_event_maximum_finite_mdrac_mps2,
       (SELECT percentile_cont(0.85) WITHIN GROUP (ORDER BY value)
        FROM _mdrac_result_values)
           AS p85_event_maximum_finite_mdrac_mps2,
       (SELECT max(value) FROM _mdrac_result_values)
           AS maximum_event_maximum_finite_mdrac_mps2
FROM _mdrac_result_context AS context;

SELECT event_id,frame_number,time_seconds,source_sgap_m,ttc_seconds,
       ttc_seconds-1.0 AS ttc_minus_prt_seconds,
       closing_speed_mps,value AS mdrac_mps2,quality_flags
FROM _mdrac_result_samples
WHERE value IS NOT NULL
ORDER BY value DESC,time_seconds,frame_number
LIMIT 5;

WITH context AS (
    SELECT * FROM _mdrac_result_context
), latest_pet AS (
    SELECT pet.id
    FROM analysis.pet_analysis_run AS pet
    JOIN context
      ON context.source_conflict_analysis_run_id
         =pet.source_conflict_analysis_run_id
    WHERE pet.status='succeeded'
    ORDER BY pet.version DESC LIMIT 1
), classified AS (
    SELECT value.event_id,value.value,value.quality_flags,event.qa_status,
           COALESCE(pet.geometry_valid,false) AS geometry_valid,
           COALESCE(pet.geometry_valid,false)
               AND event.qa_status<>'rejected' AS effective
    FROM _mdrac_result_values AS value
    JOIN analysis.conflict_event AS event ON event.id=value.event_id
    LEFT JOIN latest_pet ON true
    LEFT JOIN analysis.conflict_pet_result AS pet
      ON pet.pet_analysis_run_id=latest_pet.id
     AND pet.source_event_id=value.event_id
)
SELECT count(*)::integer AS candidate_total,
       count(value)::integer AS finite_mdrac_total,
       count(*) FILTER (WHERE geometry_valid)::integer AS geometry_valid_total,
       count(*) FILTER (
           WHERE geometry_valid AND qa_status='rejected'
       )::integer AS rejected_valid_total,
       count(*) FILTER (WHERE effective)::integer AS effective_total,
       count(value) FILTER (WHERE effective)::integer
           AS effective_finite_mdrac_total,
       count(*) FILTER (WHERE effective AND value IS NULL)::integer
           AS effective_unavailable_mdrac_total,
       count(*) FILTER (
           WHERE effective
             AND (
                 quality_flags ? 'contains_mdrac_undefined_at_or_below_prt'
                 OR quality_flags ? 'mdrac_undefined_at_or_below_prt'
             )
       )::integer AS effective_event_with_ttc_at_or_below_prt_total,
       min(value) FILTER (WHERE effective) AS effective_minimum_mps2,
       percentile_cont(0.5) WITHIN GROUP (ORDER BY value)
           FILTER (WHERE effective) AS effective_median_mps2,
       avg(value) FILTER (WHERE effective) AS effective_mean_mps2,
       percentile_cont(0.85) WITHIN GROUP (ORDER BY value)
           FILTER (WHERE effective) AS effective_p85_mps2,
       max(value) FILTER (WHERE effective) AS effective_maximum_mps2
FROM classified;

SELECT definition.code,count(*)::integer AS event_value_total
FROM _mdrac_result_context AS context
JOIN analysis.conflict_event AS event
  ON event.conflict_analysis_run_id=context.source_conflict_analysis_run_id
JOIN analysis.conflict_metric_value AS value ON value.event_id=event.id
JOIN analysis.metric_version AS version ON version.id=value.metric_version_id
JOIN analysis.metric_definition AS definition
  ON definition.id=version.metric_definition_id
GROUP BY definition.code
ORDER BY definition.code;

ROLLBACK;
