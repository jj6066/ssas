\set ON_ERROR_STOP on

\if :{?run_id}
\else
\echo 'run_id psql variable is required'
\quit
\endif

BEGIN;

CREATE TEMP TABLE _mdrac_audit_context ON COMMIT DROP AS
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
), latest_drac AS (
    SELECT drac.*
    FROM analysis.drac_analysis_run AS drac
    JOIN latest_sgap AS sgap
      ON sgap.source_conflict_analysis_run_id
         =drac.source_conflict_analysis_run_id
     AND sgap.id=drac.source_sgap_analysis_run_id
     AND sgap.source_ttc_analysis_run_id=drac.source_ttc_analysis_run_id
    WHERE drac.status='succeeded'
    ORDER BY drac.version DESC LIMIT 1
)
SELECT conflict.id AS conflict_analysis_run_id,
       conflict.version AS conflict_version,
       sgap.id AS sgap_analysis_run_id,
       sgap.version AS sgap_version,
       sgap.metric_version_id AS sgap_metric_version_id,
       sgap.source_ttc_analysis_run_id AS ttc_analysis_run_id,
       drac.id AS drac_analysis_run_id,
       drac.version AS drac_version,
       drac.metric_version_id AS drac_metric_version_id
FROM latest_conflict AS conflict
JOIN latest_sgap AS sgap ON true
JOIN latest_drac AS drac ON true;

CREATE TEMP TABLE _mdrac_audit_samples ON COMMIT DROP AS
SELECT event.id AS event_id,
       ego.vehicle_id,
       leader.vehicle_id AS leader_vehicle_id,
       sgap.frame_number,sgap.time_seconds,
       sgap.value AS sgap_m,
       source.physical_gap_m,
       source.closing_speed_mps,
       source.ttc_seconds,
       drac.value AS drac_mps2,
       CASE
           WHEN source.ttc_seconds > 1.0
                AND source.closing_speed_mps > 1e-6
           THEN source.closing_speed_mps
                / (2 * (source.ttc_seconds - 1.0))
           ELSE NULL
       END AS mdrac_mps2
FROM _mdrac_audit_context AS context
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
 AND source.frame_number=sgap.frame_number
LEFT JOIN analysis.conflict_metric_sample AS drac
  ON drac.event_id=event.id
 AND drac.metric_version_id=context.drac_metric_version_id
 AND drac.frame_number=sgap.frame_number;

DO $$
DECLARE
    expected_events integer;
    expected_samples integer;
BEGIN
    IF (SELECT count(*) FROM _mdrac_audit_context) <> 1 THEN
        RAISE EXCEPTION 'MDRAC audit could not resolve one source context';
    END IF;

    SELECT count(*) INTO expected_events
    FROM analysis.conflict_event
    WHERE conflict_analysis_run_id=(
        SELECT conflict_analysis_run_id FROM _mdrac_audit_context
    );
    IF expected_events <> (
        SELECT count(DISTINCT event_id) FROM _mdrac_audit_samples
    ) THEN
        RAISE EXCEPTION 'not every source event maps to MDRAC samples';
    END IF;

    SELECT count(*) INTO expected_samples
    FROM _mdrac_audit_context AS context
    JOIN analysis.conflict_event AS event
      ON event.conflict_analysis_run_id=context.conflict_analysis_run_id
    JOIN analysis.conflict_metric_sample AS sample
      ON sample.event_id=event.id
     AND sample.metric_version_id=context.sgap_metric_version_id;
    IF expected_samples <> (SELECT count(*) FROM _mdrac_audit_samples) THEN
        RAISE EXCEPTION 'MDRAC mapping changed the source SGAP sample count';
    END IF;

    IF EXISTS (
        SELECT event_id,frame_number
        FROM _mdrac_audit_samples
        GROUP BY event_id,frame_number
        HAVING count(*) <> 1
    ) THEN
        RAISE EXCEPTION 'duplicate MDRAC event/frame source mapping';
    END IF;

    IF EXISTS (
        SELECT 1 FROM _mdrac_audit_samples
        WHERE sgap_m IS NULL OR physical_gap_m IS NULL
           OR closing_speed_mps IS NULL OR ttc_seconds IS NULL
           OR drac_mps2 IS NULL
    ) THEN
        RAISE EXCEPTION 'MDRAC source has a missing SGAP/TTC/DRAC input';
    END IF;

    IF EXISTS (
        SELECT 1 FROM _mdrac_audit_samples
        WHERE abs(sgap_m-physical_gap_m) > 1e-9
           OR abs(ttc_seconds-sgap_m/closing_speed_mps) > 1e-9
           OR abs(
               drac_mps2-closing_speed_mps*closing_speed_mps/(2*sgap_m)
           ) > 1e-9
    ) THEN
        RAISE EXCEPTION 'MDRAC SGAP/TTC/DRAC sources are inconsistent';
    END IF;
END
$$;

SELECT context.conflict_analysis_run_id,context.conflict_version,
       context.sgap_analysis_run_id,context.sgap_version,
       context.drac_analysis_run_id,context.drac_version,
       count(DISTINCT sample.event_id)::integer AS event_total,
       count(*)::integer AS sample_total,
       count(*) FILTER (WHERE sample.mdrac_mps2 IS NOT NULL)::integer
           AS finite_sample_total,
       count(*) FILTER (WHERE sample.ttc_seconds <= 1.0)::integer
           AS ttc_at_or_below_prt_sample_total,
       count(*) FILTER (
           WHERE sample.ttc_seconds > 1.0
             AND sample.ttc_seconds-1.0 <= 0.1
       )::integer AS near_prt_boundary_sample_total,
       count(DISTINCT sample.event_id) FILTER (
           WHERE sample.mdrac_mps2 IS NOT NULL
       )::integer AS event_with_finite_mdrac_total,
       count(DISTINCT sample.event_id) FILTER (
           WHERE sample.ttc_seconds <= 1.0
       )::integer AS event_with_ttc_at_or_below_prt_total,
       max(abs(sample.sgap_m-sample.physical_gap_m))
           AS maximum_source_sgap_error_m,
       max(abs(sample.ttc_seconds-sample.sgap_m/sample.closing_speed_mps))
           AS maximum_source_ttc_error_seconds,
       max(abs(
           sample.drac_mps2
           -sample.closing_speed_mps*sample.closing_speed_mps/(2*sample.sgap_m)
       )) AS maximum_source_drac_error_mps2,
       min(sample.ttc_seconds-1.0) FILTER (
           WHERE sample.ttc_seconds > 1.0
       ) AS minimum_finite_ttc_minus_prt_seconds,
       min(sample.mdrac_mps2) AS minimum_sample_mdrac_mps2,
       percentile_cont(0.5) WITHIN GROUP (ORDER BY sample.mdrac_mps2)
           AS median_sample_mdrac_mps2,
       avg(sample.mdrac_mps2) AS mean_sample_mdrac_mps2,
       percentile_cont(0.85) WITHIN GROUP (ORDER BY sample.mdrac_mps2)
           AS p85_sample_mdrac_mps2,
       max(sample.mdrac_mps2) AS maximum_sample_mdrac_mps2
FROM _mdrac_audit_context AS context
JOIN _mdrac_audit_samples AS sample ON true
GROUP BY context.conflict_analysis_run_id,context.conflict_version,
         context.sgap_analysis_run_id,context.sgap_version,
         context.drac_analysis_run_id,context.drac_version;

ROLLBACK;
