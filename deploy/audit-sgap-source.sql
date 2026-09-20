\set ON_ERROR_STOP on

\if :{?run_id}
\else
\echo 'run_id psql variable is required'
\quit
\endif

BEGIN;

CREATE TEMP TABLE _sgap_audit_context ON COMMIT DROP AS
WITH latest_conflict AS (
    SELECT conflict.*
    FROM analysis.conflict_analysis_run AS conflict
    WHERE conflict.run_id=:'run_id'::uuid
      AND conflict.status='succeeded'
    ORDER BY conflict.version DESC
    LIMIT 1
)
SELECT conflict.id AS conflict_analysis_run_id,
       conflict.version AS conflict_version,
       ttc.id AS ttc_analysis_run_id,
       ttc.version AS ttc_version
FROM latest_conflict AS conflict
JOIN analysis.ttc_analysis_run AS ttc
  ON ttc.id=(conflict.parameters->>'ttc_analysis_run_id')::uuid
 AND ttc.run_id=conflict.run_id
 AND ttc.status='succeeded';

CREATE TEMP TABLE _sgap_audit_samples ON COMMIT DROP AS
SELECT event.id AS event_id,
       ego.vehicle_id,
       leader.vehicle_id AS leader_vehicle_id,
       metric.frame_number,metric.time_seconds,
       source.ego_front_position_m,
       source.leader_front_position_m,
       source.leader_length_m,
       source.source_residual_gap_m,
       source.physical_gap_m,
       source.leader_front_position_m
           - source.leader_length_m
           - source.ego_front_position_m AS reconstructed_sgap_m
FROM _sgap_audit_context AS context
JOIN analysis.conflict_event AS event
  ON event.conflict_analysis_run_id=context.conflict_analysis_run_id
JOIN analysis.conflict_participant AS ego
  ON ego.event_id=event.id AND ego.role='ego'
JOIN analysis.conflict_participant AS leader
  ON leader.event_id=event.id AND leader.role='foe'
JOIN analysis.conflict_metric_sample AS metric ON metric.event_id=event.id
JOIN analysis.metric_version AS metric_version
  ON metric_version.id=metric.metric_version_id
JOIN analysis.metric_definition AS definition
  ON definition.id=metric_version.metric_definition_id
 AND definition.code='TTC'
LEFT JOIN analysis.road_section_ttc_sample AS source
  ON source.ttc_analysis_run_id=context.ttc_analysis_run_id
 AND source.vehicle_id=ego.vehicle_id
 AND source.leader_vehicle_id=leader.vehicle_id
 AND source.frame_number=metric.frame_number;

DO $$
DECLARE
    expected_events integer;
    expected_samples integer;
BEGIN
    IF (SELECT count(*) FROM _sgap_audit_context) <> 1 THEN
        RAISE EXCEPTION 'SGAP audit could not resolve one source context';
    END IF;

    SELECT count(*) INTO expected_events
    FROM analysis.conflict_event
    WHERE conflict_analysis_run_id=(
        SELECT conflict_analysis_run_id FROM _sgap_audit_context
    );
    IF expected_events <> (
        SELECT count(DISTINCT event_id) FROM _sgap_audit_samples
    ) THEN
        RAISE EXCEPTION 'not every source event maps to SGAP samples';
    END IF;

    SELECT count(*) INTO expected_samples
    FROM analysis.conflict_metric_sample AS sample
    JOIN analysis.conflict_event AS event ON event.id=sample.event_id
    JOIN analysis.metric_version AS version ON version.id=sample.metric_version_id
    JOIN analysis.metric_definition AS definition
      ON definition.id=version.metric_definition_id
    WHERE event.conflict_analysis_run_id=(
              SELECT conflict_analysis_run_id FROM _sgap_audit_context
          )
      AND definition.code='TTC';
    IF expected_samples <> (SELECT count(*) FROM _sgap_audit_samples) THEN
        RAISE EXCEPTION 'SGAP sample mapping changed the TTC event sample count';
    END IF;

    IF EXISTS (
        SELECT event_id,frame_number
        FROM _sgap_audit_samples
        GROUP BY event_id,frame_number
        HAVING count(*) <> 1
    ) THEN
        RAISE EXCEPTION 'duplicate SGAP event/frame source mapping';
    END IF;

    IF EXISTS (
        SELECT 1
        FROM _sgap_audit_samples
        WHERE ego_front_position_m IS NULL
           OR leader_front_position_m IS NULL
           OR leader_length_m IS NULL
           OR physical_gap_m IS NULL
    ) THEN
        RAISE EXCEPTION 'SGAP source contains missing formula input';
    END IF;

    IF EXISTS (
        SELECT 1
        FROM _sgap_audit_samples
        WHERE physical_gap_m <= 0 OR reconstructed_sgap_m <= 0
    ) THEN
        RAISE EXCEPTION 'SGAP candidate source contains nonpositive gap';
    END IF;

    IF EXISTS (
        SELECT 1
        FROM _sgap_audit_samples
        WHERE abs(physical_gap_m-reconstructed_sgap_m) > 1e-9
    ) THEN
        RAISE EXCEPTION 'SGAP reconstructed formula differs from TTC physical gap';
    END IF;

    IF EXISTS (
        SELECT 1
        FROM _sgap_audit_samples
        WHERE source_residual_gap_m IS NULL
           OR abs((physical_gap_m-source_residual_gap_m)-2.5) > 1e-9
    ) THEN
        RAISE EXCEPTION 'legacy residual-gap correction is not exactly 2.5 m';
    END IF;
END
$$;

SELECT context.conflict_analysis_run_id,
       context.conflict_version,
       context.ttc_analysis_run_id,
       context.ttc_version,
       count(DISTINCT sample.event_id)::integer AS event_total,
       count(*)::integer AS sample_total,
       count(*) FILTER (WHERE sample.reconstructed_sgap_m < 0.5)::integer
           AS samples_below_0_5_m,
       count(DISTINCT sample.event_id) FILTER (
           WHERE sample.reconstructed_sgap_m < 0.5
       )::integer AS events_below_0_5_m,
       max(abs(sample.physical_gap_m-sample.reconstructed_sgap_m))
           AS maximum_formula_error_m,
       min(sample.reconstructed_sgap_m) AS minimum_sample_sgap_m,
       percentile_cont(0.5) WITHIN GROUP (
           ORDER BY sample.reconstructed_sgap_m
       ) AS median_sample_sgap_m,
       max(sample.reconstructed_sgap_m) AS maximum_sample_sgap_m
FROM _sgap_audit_context AS context
JOIN _sgap_audit_samples AS sample ON true
GROUP BY context.conflict_analysis_run_id,context.conflict_version,
         context.ttc_analysis_run_id,context.ttc_version;

SELECT event_id,vehicle_id,leader_vehicle_id,frame_number,time_seconds,
       reconstructed_sgap_m
FROM _sgap_audit_samples
ORDER BY reconstructed_sgap_m,time_seconds,event_id
LIMIT 10;

ROLLBACK;

