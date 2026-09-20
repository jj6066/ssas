\set ON_ERROR_STOP on

\if :{?run_id}
\else
\echo 'run_id psql variable is required'
\quit
\endif

BEGIN;

CREATE TEMP TABLE _br_result_context ON COMMIT DROP AS
SELECT analysis.id AS br_analysis_run_id,analysis.run_id,
       analysis.source_conflict_analysis_run_id,
       analysis.source_ttc_analysis_run_id,
       analysis.source_kinematics_run_id,
       analysis.source_sumo_run_id,
       analysis.metric_version_id,analysis.version,
       analysis.source_signature,analysis.parameters,analysis.summary
FROM analysis.br_analysis_run AS analysis
WHERE analysis.run_id=:'run_id'::uuid AND analysis.status='succeeded'
ORDER BY analysis.version DESC LIMIT 1;

CREATE TEMP TABLE _br_result_source ON COMMIT DROP AS
SELECT event.id AS event_id,ego.vehicle_id,
       scope.frame_number,scope.time_seconds,
       previous.frame_number AS previous_frame_number,
       previous.time_seconds AS previous_time_seconds,
       previous.speed_mps AS previous_speed_mps,
       previous.speed_valid AS previous_speed_valid,
       previous.source_kind AS previous_source_kind,
       previous_lane.lane_id AS previous_lane_id,
       current.time_seconds AS current_time_seconds,
       current.speed_mps AS current_speed_mps,
       current.speed_valid AS current_speed_valid,
       current.source_kind AS current_source_kind,
       current_lane.lane_id AS current_lane_id,
       current_lane.brake_rate_mps2 AS legacy_br_mps2,
       ttc_source.ego_speed_mps AS ttc_ego_speed_mps,
       following.frame_number AS following_frame_number,
       following.time_seconds AS following_time_seconds,
       following.speed_mps AS following_speed_mps,
       following.speed_valid AS following_speed_valid,
       following.source_kind AS following_source_kind,
       following_lane.lane_id AS following_lane_id,
       EXISTS (
           SELECT 1
           FROM jsonb_array_elements_text(
               context.parameters->'unreliable_vehicle_ids'
           ) AS unreliable(value)
           WHERE unreliable.value::bigint=ego.vehicle_id
       ) AS ego_identity_unreliable
FROM _br_result_context AS context
JOIN analysis.conflict_event AS event
  ON event.conflict_analysis_run_id=context.source_conflict_analysis_run_id
JOIN analysis.conflict_participant AS ego
  ON ego.event_id=event.id AND ego.role='ego'
JOIN analysis.conflict_participant AS leader
  ON leader.event_id=event.id AND leader.role='foe'
JOIN analysis.conflict_metric_sample AS scope ON scope.event_id=event.id
JOIN analysis.metric_version AS scope_version
  ON scope_version.id=scope.metric_version_id
JOIN analysis.metric_definition AS scope_definition
  ON scope_definition.id=scope_version.metric_definition_id
 AND scope_definition.code='TTC'
LEFT JOIN analysis.kinematics_sample AS current
  ON current.kinematics_run_id=context.source_kinematics_run_id
 AND current.vehicle_id=ego.vehicle_id
 AND current.frame_number=scope.frame_number
LEFT JOIN analysis.kinematics_sample AS previous
  ON previous.kinematics_run_id=context.source_kinematics_run_id
 AND previous.vehicle_id=ego.vehicle_id
 AND previous.frame_number=scope.frame_number-1
LEFT JOIN analysis.kinematics_sample AS following
  ON following.kinematics_run_id=context.source_kinematics_run_id
 AND following.vehicle_id=ego.vehicle_id
 AND following.frame_number=scope.frame_number+1
LEFT JOIN analysis.road_section_safety_sample AS previous_lane
  ON previous_lane.sumo_run_id=context.source_sumo_run_id
 AND previous_lane.vehicle_id=ego.vehicle_id
 AND previous_lane.frame_number=scope.frame_number-1
LEFT JOIN analysis.road_section_safety_sample AS current_lane
  ON current_lane.sumo_run_id=context.source_sumo_run_id
 AND current_lane.vehicle_id=ego.vehicle_id
 AND current_lane.frame_number=scope.frame_number
LEFT JOIN analysis.road_section_safety_sample AS following_lane
  ON following_lane.sumo_run_id=context.source_sumo_run_id
 AND following_lane.vehicle_id=ego.vehicle_id
 AND following_lane.frame_number=scope.frame_number+1
LEFT JOIN analysis.road_section_ttc_sample AS ttc_source
  ON ttc_source.ttc_analysis_run_id=context.source_ttc_analysis_run_id
 AND ttc_source.vehicle_id=ego.vehicle_id
 AND ttc_source.leader_vehicle_id=leader.vehicle_id
 AND ttc_source.frame_number=scope.frame_number;

CREATE TEMP TABLE _br_result_samples ON COMMIT DROP AS
SELECT stored.event_id,stored.frame_number,stored.time_seconds,
       stored.value,stored.quality_flags,
       source.vehicle_id,
       source.previous_frame_number,source.previous_time_seconds,
       source.previous_speed_mps,source.previous_speed_valid,
       source.previous_source_kind,source.previous_lane_id,
       source.current_time_seconds,source.current_speed_mps,
       source.current_speed_valid,source.current_source_kind,
       source.current_lane_id,source.legacy_br_mps2,
       source.ttc_ego_speed_mps,
       source.following_frame_number,source.following_time_seconds,
       source.following_speed_mps,source.following_speed_valid,
       source.following_source_kind,source.following_lane_id,
       source.ego_identity_unreliable,
       CASE
           WHEN NOT source.ego_identity_unreliable
            AND source.previous_frame_number=source.frame_number-1
            AND source.following_frame_number=source.frame_number+1
            AND source.previous_speed_mps IS NOT NULL
            AND source.current_speed_mps IS NOT NULL
            AND source.following_speed_mps IS NOT NULL
            AND COALESCE(source.previous_speed_valid,false)
            AND COALESCE(source.current_speed_valid,false)
            AND COALESCE(source.following_speed_valid,false)
            AND COALESCE(source.previous_lane_id,'')<>''
            AND COALESCE(source.current_lane_id,'')<>''
            AND COALESCE(source.following_lane_id,'')<>''
            AND source.following_time_seconds>source.previous_time_seconds
           THEN greatest(
               0.0,
               -(source.following_speed_mps-source.previous_speed_mps)
                /(source.following_time_seconds-source.previous_time_seconds)
           )
           ELSE NULL
       END AS expected_br_mps2
FROM _br_result_context AS context
JOIN analysis.conflict_metric_sample AS stored
  ON stored.metric_version_id=context.metric_version_id
JOIN _br_result_source AS source
  ON source.event_id=stored.event_id
 AND source.frame_number=stored.frame_number;

CREATE TEMP TABLE _br_result_values ON COMMIT DROP AS
SELECT value.event_id,value.value,value.value_time_seconds,value.quality_flags
FROM _br_result_context AS context
JOIN analysis.conflict_event AS event
  ON event.conflict_analysis_run_id=context.source_conflict_analysis_run_id
JOIN analysis.conflict_metric_value AS value
  ON value.event_id=event.id
 AND value.metric_version_id=context.metric_version_id
 AND value.aggregation='max';

CREATE TEMP TABLE _br_expected_values ON COMMIT DROP AS
SELECT event.id AS event_id,maximum.value,maximum.time_seconds
FROM _br_result_context AS context
JOIN analysis.conflict_event AS event
  ON event.conflict_analysis_run_id=context.source_conflict_analysis_run_id
LEFT JOIN LATERAL (
    SELECT sample.value,sample.time_seconds
    FROM _br_result_samples AS sample
    WHERE sample.event_id=event.id AND sample.value IS NOT NULL
    ORDER BY sample.value DESC,sample.time_seconds,sample.frame_number
    LIMIT 1
) AS maximum ON true;

DO $$
BEGIN
    IF (SELECT count(*) FROM _br_result_context)<>1 THEN
        RAISE EXCEPTION 'BR result audit could not resolve one analysis';
    END IF;
    IF (SELECT count(*) FROM _br_result_values)<>124 THEN
        RAISE EXCEPTION 'BR result does not contain 124 event values';
    END IF;
    IF (SELECT count(*) FROM _br_result_samples)<>499 THEN
        RAISE EXCEPTION 'BR result does not contain 499 samples';
    END IF;
    IF EXISTS (
        SELECT event_id,frame_number FROM _br_result_samples
        GROUP BY event_id,frame_number HAVING count(*)<>1
    ) THEN
        RAISE EXCEPTION 'BR result contains duplicate event/frame samples';
    END IF;
    IF EXISTS (
        SELECT 1 FROM _br_result_samples
        WHERE current_speed_mps IS NOT NULL AND ttc_ego_speed_mps IS NOT NULL
          AND abs(current_speed_mps-ttc_ego_speed_mps)>1e-9
    ) THEN
        RAISE EXCEPTION 'stored BR source speed differs from TTC ego speed';
    END IF;
    IF EXISTS (
        SELECT 1 FROM _br_result_samples
        WHERE (expected_br_mps2 IS NULL AND value IS NOT NULL)
           OR (expected_br_mps2 IS NOT NULL AND (
                  value IS NULL OR abs(value-expected_br_mps2)>1e-9
              ))
    ) THEN
        RAISE EXCEPTION 'stored BR differs from clean central speed formula';
    END IF;
    IF EXISTS (
        SELECT 1 FROM _br_result_samples
        WHERE value>=3.0
          AND NOT quality_flags @> '["br_at_or_above_3_mps2"]'::jsonb
    ) THEN
        RAISE EXCEPTION 'BR sample at/above QA threshold is missing its flag';
    END IF;
    IF EXISTS (
        SELECT 1 FROM _br_result_samples
        WHERE ego_identity_unreliable AND (
            value IS NOT NULL
            OR NOT quality_flags @> '["known_ego_identity_fragmentation"]'::jsonb
        )
    ) THEN
        RAISE EXCEPTION 'unreliable ego identity policy was not preserved';
    END IF;
    IF EXISTS (
        SELECT 1
        FROM _br_result_values AS result
        JOIN _br_expected_values AS expected USING (event_id)
        WHERE (expected.value IS NULL AND (
                  result.value IS NOT NULL OR result.value_time_seconds IS NOT NULL
              ))
           OR (expected.value IS NOT NULL AND (
                  result.value IS NULL
                  OR abs(result.value-expected.value)>1e-9
                  OR abs(result.value_time_seconds-expected.time_seconds)>1e-9
              ))
    ) THEN
        RAISE EXCEPTION 'event BR maximum does not match its sample series';
    END IF;
    IF (SELECT (summary->>'candidate_event_total')::integer
        FROM _br_result_context)<>124
       OR (SELECT (summary->>'sample_total')::integer
           FROM _br_result_context)<>499 THEN
        RAISE EXCEPTION 'BR immutable summary count mismatch';
    END IF;
END
$$;

SELECT context.br_analysis_run_id,context.version,
       context.metric_version_id,context.source_signature,
       (SELECT count(*)::integer FROM _br_result_values) AS event_value_total,
       (SELECT count(value)::integer FROM _br_result_values)
           AS calculated_event_total,
       (SELECT count(*)::integer FROM _br_result_samples) AS sample_total,
       (SELECT count(value)::integer FROM _br_result_samples)
           AS calculated_sample_total,
       (SELECT max(abs(value-expected_br_mps2))
        FROM _br_result_samples WHERE value IS NOT NULL)
           AS maximum_formula_error_mps2,
       (SELECT min(value) FROM _br_result_values) AS minimum_event_maximum_br_mps2,
       (SELECT percentile_cont(0.5) WITHIN GROUP (ORDER BY value)
        FROM _br_result_values) AS median_event_maximum_br_mps2,
       (SELECT avg(value) FROM _br_result_values) AS mean_event_maximum_br_mps2,
       (SELECT percentile_cont(0.85) WITHIN GROUP (ORDER BY value)
        FROM _br_result_values) AS p85_event_maximum_br_mps2,
       (SELECT max(value) FROM _br_result_values) AS maximum_event_maximum_br_mps2
FROM _br_result_context AS context;

SELECT event_id,frame_number,time_seconds,previous_speed_mps,current_speed_mps,
       following_speed_mps,value AS br_mps2,legacy_br_mps2,quality_flags
FROM _br_result_samples
WHERE value IS NOT NULL
ORDER BY value DESC,time_seconds,frame_number
LIMIT 5;

WITH context AS (
    SELECT * FROM _br_result_context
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
    FROM _br_result_values AS value
    JOIN analysis.conflict_event AS event ON event.id=value.event_id
    LEFT JOIN latest_pet ON true
    LEFT JOIN analysis.conflict_pet_result AS pet
      ON pet.pet_analysis_run_id=latest_pet.id
     AND pet.source_event_id=value.event_id
)
SELECT count(*)::integer AS candidate_total,
       count(value)::integer AS calculated_br_total,
       count(*) FILTER (WHERE geometry_valid)::integer AS geometry_valid_total,
       count(*) FILTER (
           WHERE geometry_valid AND qa_status='rejected'
       )::integer AS rejected_valid_total,
       count(*) FILTER (WHERE effective)::integer AS effective_total,
       count(value) FILTER (WHERE effective)::integer
           AS effective_calculated_br_total,
       count(*) FILTER (WHERE effective AND value IS NULL)::integer
           AS effective_unavailable_br_total,
       count(*) FILTER (WHERE effective AND value>=3.0)::integer
           AS effective_hard_braking_qa_total,
       min(value) FILTER (WHERE effective) AS effective_minimum_mps2,
       percentile_cont(0.5) WITHIN GROUP (ORDER BY value)
           FILTER (WHERE effective) AS effective_median_mps2,
       avg(value) FILTER (WHERE effective) AS effective_mean_mps2,
       percentile_cont(0.85) WITHIN GROUP (ORDER BY value)
           FILTER (WHERE effective) AS effective_p85_mps2,
       max(value) FILTER (WHERE effective) AS effective_maximum_mps2
FROM classified;

SELECT definition.code,count(*)::integer AS event_value_total
FROM _br_result_context AS context
JOIN analysis.conflict_event AS event
  ON event.conflict_analysis_run_id=context.source_conflict_analysis_run_id
JOIN analysis.conflict_metric_value AS value ON value.event_id=event.id
JOIN analysis.metric_version AS version ON version.id=value.metric_version_id
JOIN analysis.metric_definition AS definition
  ON definition.id=version.metric_definition_id
GROUP BY definition.code
ORDER BY definition.code;

ROLLBACK;
