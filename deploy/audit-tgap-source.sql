\set ON_ERROR_STOP on

\if :{?run_id}
\else
\echo 'run_id psql variable is required'
\quit
\endif

BEGIN;

CREATE TEMP TABLE _tgap_audit_context ON COMMIT DROP AS
WITH latest_conflict AS (
    SELECT conflict.*
    FROM analysis.conflict_analysis_run AS conflict
    WHERE conflict.run_id=:'run_id'::uuid
      AND conflict.status='succeeded'
    ORDER BY conflict.version DESC LIMIT 1
), latest_sgap AS (
    SELECT sgap.*
    FROM analysis.sgap_analysis_run AS sgap
    JOIN latest_conflict AS conflict
      ON conflict.id=sgap.source_conflict_analysis_run_id
    WHERE sgap.status='succeeded'
    ORDER BY sgap.version DESC LIMIT 1
)
SELECT conflict.id AS conflict_analysis_run_id,
       conflict.version AS conflict_version,
       sgap.id AS sgap_analysis_run_id,
       sgap.version AS sgap_version,
       sgap.metric_version_id AS sgap_metric_version_id,
       sgap.source_ttc_analysis_run_id AS ttc_analysis_run_id
FROM latest_conflict AS conflict
JOIN latest_sgap AS sgap ON true;

CREATE TEMP TABLE _tgap_audit_samples ON COMMIT DROP AS
SELECT event.id AS event_id,
       ego.vehicle_id,
       leader.vehicle_id AS leader_vehicle_id,
       sgap.frame_number,sgap.time_seconds,
       sgap.value AS sgap_m,
       source.physical_gap_m,
       source.ego_speed_mps,
       CASE
           WHEN source.ego_speed_mps > 1e-6
           THEN sgap.value/source.ego_speed_mps
           ELSE NULL
       END AS tgap_seconds
FROM _tgap_audit_context AS context
JOIN analysis.conflict_event AS event
  ON event.conflict_analysis_run_id=context.conflict_analysis_run_id
JOIN analysis.conflict_participant AS ego
  ON ego.event_id=event.id AND ego.role='ego'
JOIN analysis.conflict_participant AS leader
  ON leader.event_id=event.id AND leader.role='foe'
JOIN analysis.conflict_metric_sample AS sgap
  ON sgap.event_id=event.id
 AND sgap.metric_version_id=context.sgap_metric_version_id
LEFT JOIN analysis.road_section_ttc_sample AS source
  ON source.ttc_analysis_run_id=context.ttc_analysis_run_id
 AND source.vehicle_id=ego.vehicle_id
 AND source.leader_vehicle_id=leader.vehicle_id
 AND source.frame_number=sgap.frame_number;

DO $$
DECLARE
    expected_events integer;
    expected_samples integer;
BEGIN
    IF (SELECT count(*) FROM _tgap_audit_context) <> 1 THEN
        RAISE EXCEPTION 'TGAP audit could not resolve one source context';
    END IF;

    SELECT count(*) INTO expected_events
    FROM analysis.conflict_event
    WHERE conflict_analysis_run_id=(
        SELECT conflict_analysis_run_id FROM _tgap_audit_context
    );
    IF expected_events <> (
        SELECT count(DISTINCT event_id) FROM _tgap_audit_samples
    ) THEN
        RAISE EXCEPTION 'not every source event maps to TGAP samples';
    END IF;

    SELECT count(*) INTO expected_samples
    FROM analysis.conflict_metric_sample AS sample
    CROSS JOIN _tgap_audit_context AS context
    WHERE sample.metric_version_id=context.sgap_metric_version_id;
    IF expected_samples <> (SELECT count(*) FROM _tgap_audit_samples) THEN
        RAISE EXCEPTION 'TGAP mapping changed the source SGAP sample count';
    END IF;

    IF EXISTS (
        SELECT event_id,frame_number
        FROM _tgap_audit_samples
        GROUP BY event_id,frame_number
        HAVING count(*) <> 1
    ) THEN
        RAISE EXCEPTION 'duplicate TGAP event/frame source mapping';
    END IF;

    IF EXISTS (
        SELECT 1 FROM _tgap_audit_samples
        WHERE sgap_m IS NULL OR physical_gap_m IS NULL
           OR abs(sgap_m-physical_gap_m) > 1e-9
    ) THEN
        RAISE EXCEPTION 'source SGAP does not match TTC physical gap';
    END IF;

    IF EXISTS (
        SELECT 1 FROM _tgap_audit_samples
        WHERE ego_speed_mps IS NULL
    ) THEN
        RAISE EXCEPTION 'TGAP source is missing ego speed';
    END IF;
END
$$;

SELECT context.conflict_analysis_run_id,context.conflict_version,
       context.sgap_analysis_run_id,context.sgap_version,
       count(DISTINCT sample.event_id)::integer AS event_total,
       count(*)::integer AS sample_total,
       count(*) FILTER (WHERE sample.ego_speed_mps <= 1e-6)::integer
           AS low_speed_sample_total,
       max(abs(sample.sgap_m-sample.physical_gap_m))
           AS maximum_source_sgap_error_m,
       min(sample.ego_speed_mps) AS minimum_ego_speed_mps,
       min(sample.tgap_seconds) AS minimum_sample_tgap_seconds,
       percentile_cont(0.5) WITHIN GROUP (ORDER BY sample.tgap_seconds)
           AS median_sample_tgap_seconds,
       avg(sample.tgap_seconds) AS mean_sample_tgap_seconds,
       percentile_cont(0.85) WITHIN GROUP (ORDER BY sample.tgap_seconds)
           AS p85_sample_tgap_seconds,
       max(sample.tgap_seconds) AS maximum_sample_tgap_seconds
FROM _tgap_audit_context AS context
JOIN _tgap_audit_samples AS sample ON true
GROUP BY context.conflict_analysis_run_id,context.conflict_version,
         context.sgap_analysis_run_id,context.sgap_version;

ROLLBACK;

