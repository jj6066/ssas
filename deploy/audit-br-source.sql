\set ON_ERROR_STOP on

\if :{?run_id}
\else
\echo 'run_id psql variable is required'
\quit
\endif

BEGIN;

CREATE TEMP TABLE _br_audit_context ON COMMIT DROP AS
WITH latest_conflict AS (
    SELECT conflict.*
    FROM analysis.conflict_analysis_run AS conflict
    WHERE conflict.run_id=:'run_id'::uuid
      AND conflict.status='succeeded'
    ORDER BY conflict.version DESC LIMIT 1
)
SELECT conflict.id AS conflict_analysis_run_id,
       conflict.version AS conflict_version,
       COALESCE(
           conflict.parameters->'unreliable_vehicle_ids','[]'::jsonb
       ) AS unreliable_vehicle_ids,
       ttc.id AS ttc_analysis_run_id,
       ttc.version AS ttc_version,
       ttc.kinematics_run_id,
       ttc.sumo_run_id
FROM latest_conflict AS conflict
JOIN analysis.ttc_analysis_run AS ttc
  ON ttc.id=(conflict.parameters->>'ttc_analysis_run_id')::uuid
 AND ttc.status='succeeded';

CREATE TEMP TABLE _br_audit_raw ON COMMIT DROP AS
SELECT event.id AS event_id,
       ego.vehicle_id,
       leader.vehicle_id AS leader_vehicle_id,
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
               context.unreliable_vehicle_ids
           ) AS unreliable(value)
           WHERE unreliable.value::bigint=ego.vehicle_id
       ) AS ego_identity_unreliable,
       COALESCE(event.metadata->'quality_flags','[]'::jsonb)
           ? 'known_identity_fragmentation'
           AS event_identity_fragmentation
FROM _br_audit_context AS context
JOIN analysis.conflict_event AS event
  ON event.conflict_analysis_run_id=context.conflict_analysis_run_id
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
  ON current.kinematics_run_id=context.kinematics_run_id
 AND current.vehicle_id=ego.vehicle_id
 AND current.frame_number=scope.frame_number
LEFT JOIN analysis.kinematics_sample AS previous
  ON previous.kinematics_run_id=context.kinematics_run_id
 AND previous.vehicle_id=ego.vehicle_id
 AND previous.frame_number=scope.frame_number-1
LEFT JOIN analysis.kinematics_sample AS following
  ON following.kinematics_run_id=context.kinematics_run_id
 AND following.vehicle_id=ego.vehicle_id
 AND following.frame_number=scope.frame_number+1
LEFT JOIN analysis.road_section_safety_sample AS previous_lane
  ON previous_lane.sumo_run_id=context.sumo_run_id
 AND previous_lane.vehicle_id=ego.vehicle_id
 AND previous_lane.frame_number=scope.frame_number-1
LEFT JOIN analysis.road_section_safety_sample AS current_lane
  ON current_lane.sumo_run_id=context.sumo_run_id
 AND current_lane.vehicle_id=ego.vehicle_id
 AND current_lane.frame_number=scope.frame_number
LEFT JOIN analysis.road_section_safety_sample AS following_lane
  ON following_lane.sumo_run_id=context.sumo_run_id
 AND following_lane.vehicle_id=ego.vehicle_id
 AND following_lane.frame_number=scope.frame_number+1
LEFT JOIN analysis.road_section_ttc_sample AS ttc_source
  ON ttc_source.ttc_analysis_run_id=context.ttc_analysis_run_id
 AND ttc_source.vehicle_id=ego.vehicle_id
 AND ttc_source.leader_vehicle_id=leader.vehicle_id
 AND ttc_source.frame_number=scope.frame_number;

CREATE TEMP TABLE _br_audit_samples ON COMMIT DROP AS
SELECT raw.*,
       CASE
           WHEN ego_identity_unreliable THEN 'unreliable_ego_identity'
           WHEN previous_frame_number IS NULL
             OR current_time_seconds IS NULL
             OR following_frame_number IS NULL
             OR previous_speed_mps IS NULL
             OR current_speed_mps IS NULL
             OR following_speed_mps IS NULL THEN 'missing_triplet'
           WHEN previous_frame_number<>frame_number-1
             OR following_frame_number<>frame_number+1
                THEN 'nonconsecutive_triplet'
           WHEN NOT COALESCE(previous_speed_valid,false)
             OR NOT COALESCE(current_speed_valid,false)
             OR NOT COALESCE(following_speed_valid,false)
                THEN 'invalid_speed'
           WHEN COALESCE(previous_lane_id,'')=''
             OR COALESCE(current_lane_id,'')=''
             OR COALESCE(following_lane_id,'')=''
                THEN 'off_network_triplet'
           WHEN following_time_seconds<=previous_time_seconds
                THEN 'nonpositive_time'
           WHEN (
               following_speed_mps-previous_speed_mps
           )/(following_time_seconds-previous_time_seconds) < 0
                THEN 'computed_braking'
           ELSE 'computed_not_braking'
       END AS applicability,
       CASE
           WHEN NOT ego_identity_unreliable
            AND previous_frame_number=frame_number-1
            AND following_frame_number=frame_number+1
            AND previous_speed_mps IS NOT NULL
            AND current_speed_mps IS NOT NULL
            AND following_speed_mps IS NOT NULL
            AND COALESCE(previous_speed_valid,false)
            AND COALESCE(current_speed_valid,false)
            AND COALESCE(following_speed_valid,false)
            AND COALESCE(previous_lane_id,'')<>''
            AND COALESCE(current_lane_id,'')<>''
            AND COALESCE(following_lane_id,'')<>''
            AND following_time_seconds>previous_time_seconds
           THEN (following_speed_mps-previous_speed_mps)
                /(following_time_seconds-previous_time_seconds)
           ELSE NULL
       END AS central_acceleration_mps2,
       CASE
           WHEN NOT ego_identity_unreliable
            AND previous_frame_number=frame_number-1
            AND following_frame_number=frame_number+1
            AND previous_speed_mps IS NOT NULL
            AND current_speed_mps IS NOT NULL
            AND following_speed_mps IS NOT NULL
            AND COALESCE(previous_speed_valid,false)
            AND COALESCE(current_speed_valid,false)
            AND COALESCE(following_speed_valid,false)
            AND COALESCE(previous_lane_id,'')<>''
            AND COALESCE(current_lane_id,'')<>''
            AND COALESCE(following_lane_id,'')<>''
            AND following_time_seconds>previous_time_seconds
           THEN greatest(
               0.0,
               -(following_speed_mps-previous_speed_mps)
                /(following_time_seconds-previous_time_seconds)
           )
           ELSE NULL
       END AS br_mps2
FROM _br_audit_raw AS raw;

DO $$
DECLARE
    expected_events integer;
    expected_samples integer;
BEGIN
    IF (SELECT count(*) FROM _br_audit_context) <> 1 THEN
        RAISE EXCEPTION 'BR audit could not resolve one source context';
    END IF;
    SELECT count(*) INTO expected_events
    FROM analysis.conflict_event
    WHERE conflict_analysis_run_id=(
        SELECT conflict_analysis_run_id FROM _br_audit_context
    );
    IF expected_events <> (
        SELECT count(DISTINCT event_id) FROM _br_audit_samples
    ) THEN
        RAISE EXCEPTION 'not every source event maps to BR samples';
    END IF;
    SELECT count(*) INTO expected_samples
    FROM _br_audit_context AS context
    JOIN analysis.conflict_event AS event
      ON event.conflict_analysis_run_id=context.conflict_analysis_run_id
    JOIN analysis.conflict_metric_sample AS sample ON sample.event_id=event.id
    JOIN analysis.metric_version AS version ON version.id=sample.metric_version_id
    JOIN analysis.metric_definition AS definition
      ON definition.id=version.metric_definition_id AND definition.code='TTC';
    IF expected_samples <> (SELECT count(*) FROM _br_audit_samples) THEN
        RAISE EXCEPTION 'BR mapping changed the TTC event sample count';
    END IF;
    IF EXISTS (
        SELECT event_id,frame_number FROM _br_audit_samples
        GROUP BY event_id,frame_number HAVING count(*)<>1
    ) THEN
        RAISE EXCEPTION 'duplicate BR event/frame source mapping';
    END IF;
    IF EXISTS (
        SELECT 1 FROM _br_audit_samples
        WHERE current_speed_mps IS NOT NULL AND ttc_ego_speed_mps IS NOT NULL
          AND abs(current_speed_mps-ttc_ego_speed_mps)>1e-9
    ) THEN
        RAISE EXCEPTION 'BR kinematics speed does not match TTC ego speed';
    END IF;
    IF EXISTS (
        SELECT 1 FROM _br_audit_samples
        WHERE current_time_seconds IS NOT NULL
          AND abs(current_time_seconds-time_seconds)>1e-9
    ) THEN
        RAISE EXCEPTION 'BR event scope time does not match kinematics time';
    END IF;
END
$$;

SELECT context.conflict_analysis_run_id,context.conflict_version,
       context.ttc_analysis_run_id,context.ttc_version,
       context.kinematics_run_id,context.sumo_run_id,
       count(DISTINCT sample.event_id)::integer AS event_total,
       count(*)::integer AS sample_total,
       count(sample.br_mps2)::integer AS calculated_sample_total,
       count(*) FILTER (WHERE sample.br_mps2 IS NULL)::integer
           AS unavailable_sample_total,
       count(DISTINCT sample.event_id) FILTER (
           WHERE sample.br_mps2 IS NOT NULL
       )::integer AS calculated_event_total,
       count(*) FILTER (WHERE sample.ego_identity_unreliable)::integer
           AS unreliable_ego_sample_total,
       count(DISTINCT sample.event_id) FILTER (
           WHERE sample.ego_identity_unreliable
       )::integer AS unreliable_ego_event_total,
       count(DISTINCT sample.event_id) FILTER (
           WHERE sample.event_identity_fragmentation
       )::integer AS identity_fragmentation_event_total,
       count(*) FILTER (WHERE sample.applicability='missing_triplet')::integer
           AS missing_triplet_total,
       count(*) FILTER (WHERE sample.applicability='invalid_speed')::integer
           AS invalid_speed_total,
       count(*) FILTER (
           WHERE sample.applicability='off_network_triplet'
       )::integer AS off_network_triplet_total,
       count(*) FILTER (
           WHERE sample.previous_source_kind='interpolated'
              OR sample.current_source_kind='interpolated'
              OR sample.following_source_kind='interpolated'
       )::integer AS interpolated_triplet_total,
       count(*) FILTER (WHERE sample.br_mps2>0)::integer AS braking_sample_total,
       count(*) FILTER (WHERE sample.br_mps2>=3.0)::integer
           AS hard_braking_qa_sample_total,
       count(DISTINCT sample.event_id) FILTER (
           WHERE sample.br_mps2>=3.0
       )::integer AS hard_braking_qa_event_total,
       max(abs(sample.current_speed_mps-sample.ttc_ego_speed_mps))
           AS maximum_source_speed_error_mps,
       min(sample.br_mps2) AS minimum_sample_br_mps2,
       percentile_cont(0.5) WITHIN GROUP (ORDER BY sample.br_mps2)
           AS median_sample_br_mps2,
       avg(sample.br_mps2) AS mean_sample_br_mps2,
       percentile_cont(0.85) WITHIN GROUP (ORDER BY sample.br_mps2)
           AS p85_sample_br_mps2,
       max(sample.br_mps2) AS maximum_sample_br_mps2,
       avg(abs(sample.br_mps2-sample.legacy_br_mps2)) FILTER (
           WHERE sample.br_mps2 IS NOT NULL AND sample.legacy_br_mps2 IS NOT NULL
       ) AS mean_absolute_legacy_difference_mps2,
       max(abs(sample.br_mps2-sample.legacy_br_mps2)) FILTER (
           WHERE sample.br_mps2 IS NOT NULL AND sample.legacy_br_mps2 IS NOT NULL
       ) AS maximum_absolute_legacy_difference_mps2
FROM _br_audit_context AS context
JOIN _br_audit_samples AS sample ON true
GROUP BY context.conflict_analysis_run_id,context.conflict_version,
         context.ttc_analysis_run_id,context.ttc_version,
         context.kinematics_run_id,context.sumo_run_id;

SELECT applicability,count(*)::integer AS sample_total
FROM _br_audit_samples
GROUP BY applicability
ORDER BY applicability;

ROLLBACK;
