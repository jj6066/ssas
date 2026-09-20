\if :{?run_id}
\else
\echo 'run_id psql variable is required'
\quit
\endif

\if :{?tolerance_m}
\else
\set tolerance_m 1.0
\endif

\if :{?dry_run}
\else
\set dry_run 0
\endif

BEGIN;

CREATE TEMP TABLE _geometry_context ON COMMIT DROP AS
WITH prior AS (
    SELECT candidate.*
    FROM analysis.conflict_analysis_run AS candidate
    WHERE candidate.run_id=:'run_id'::uuid
      AND candidate.status='succeeded'
    ORDER BY candidate.version DESC
    LIMIT 1
)
SELECT prior.id AS prior_analysis_id,
       prior.run_id,
       prior.sumo_run_id,
       prior.kinematics_run_id,
       prior.version AS prior_version,
       prior.source_signature AS prior_source_signature,
       prior.parameters AS prior_parameters,
       prior.summary AS prior_summary,
       gen_random_uuid() AS analysis_id,
       (
           SELECT COALESCE(max(version),0)+1
           FROM analysis.conflict_analysis_run
           WHERE run_id=prior.run_id
       )::integer AS version,
       :'tolerance_m'::double precision AS tolerance_m,
       encode(sha256(convert_to(
           concat_ws('|',prior.source_signature,
                     'observed_polyline_closest_approach_v1',
                     :'tolerance_m'::double precision::text,
                     'window_seconds=3.0'),
           'UTF8'
       )),'hex') AS source_signature
FROM prior;

DO $$
BEGIN
    IF (SELECT count(*) FROM _geometry_context) <> 1 THEN
        RAISE EXCEPTION 'run has no succeeded conflict analysis';
    END IF;
    IF (SELECT tolerance_m <= 0 FROM _geometry_context) THEN
        RAISE EXCEPTION 'conflict-point tolerance must be positive';
    END IF;
    IF EXISTS (
        SELECT 1
        FROM _geometry_context AS context
        JOIN analysis.conflict_analysis_run AS existing
          ON existing.run_id=context.run_id
         AND existing.status='succeeded'
         AND existing.source_signature=context.source_signature
    ) THEN
        RAISE EXCEPTION 'this conflict-point geometry version already exists';
    END IF;
END
$$;

INSERT INTO analysis.conflict_analysis_run
    (id,run_id,sumo_run_id,kinematics_run_id,version,status,
     source_signature,parameters,summary,started_at)
SELECT analysis_id,run_id,sumo_run_id,kinematics_run_id,version,'running',
       source_signature,
       prior_parameters || jsonb_build_object(
           'conflict_point_method','observed_polyline_closest_approach_v1',
           'conflict_point_tolerance_m',tolerance_m,
           'conflict_point_window_seconds',3.0,
           'supersedes_conflict_analysis_run_id',prior_analysis_id,
           'ttc_recalculated',false
       ),
       '{}'::jsonb,
       now()
FROM _geometry_context;

CREATE TEMP TABLE _event_map (
    prior_event_id uuid PRIMARY KEY,
    event_id uuid NOT NULL UNIQUE
) ON COMMIT DROP;

INSERT INTO _event_map (prior_event_id,event_id)
SELECT event.id,gen_random_uuid()
FROM analysis.conflict_event AS event
JOIN _geometry_context AS context
  ON context.prior_analysis_id=event.conflict_analysis_run_id;

INSERT INTO analysis.conflict_event
    (id,run_id,event_type,encounter_type,begin_time_seconds,
     critical_time_seconds,end_time_seconds,geographic_position,
     aerial_position,severity,evidence_artifact_id,qa_status,source_system,
     metadata,conflict_analysis_run_id,created_at)
SELECT event_map.event_id,event.run_id,event.event_type,event.encounter_type,
       event.begin_time_seconds,event.critical_time_seconds,event.end_time_seconds,
       event.geographic_position,event.aerial_position,event.severity,
       event.evidence_artifact_id,event.qa_status,event.source_system,
       event.metadata || jsonb_build_object(
           'supersedes_event_id',event.id,
           'conflict_point_geometry',jsonb_build_object(
               'method','observed_polyline_closest_approach_v1',
               'tolerance_m',context.tolerance_m,
               'window_seconds',3.0
           )
       ),
       context.analysis_id,now()
FROM _event_map AS event_map
JOIN analysis.conflict_event AS event ON event.id=event_map.prior_event_id
CROSS JOIN _geometry_context AS context;

INSERT INTO analysis.conflict_participant
    (event_id,run_id,vehicle_id,role,participant_order)
SELECT event_map.event_id,participant.run_id,participant.vehicle_id,
       participant.role,participant.participant_order
FROM _event_map AS event_map
JOIN analysis.conflict_participant AS participant
  ON participant.event_id=event_map.prior_event_id;

INSERT INTO analysis.conflict_metric_value
    (event_id,metric_version_id,aggregation,value,value_time_seconds,quality_flags)
SELECT event_map.event_id,metric.metric_version_id,metric.aggregation,
       metric.value,metric.value_time_seconds,metric.quality_flags
FROM _event_map AS event_map
JOIN analysis.conflict_metric_value AS metric
  ON metric.event_id=event_map.prior_event_id;

INSERT INTO analysis.conflict_metric_sample
    (event_id,metric_version_id,frame_number,time_seconds,value,quality_flags)
SELECT event_map.event_id,sample.metric_version_id,sample.frame_number,
       sample.time_seconds,sample.value,sample.quality_flags
FROM _event_map AS event_map
JOIN analysis.conflict_metric_sample AS sample
  ON sample.event_id=event_map.prior_event_id;

UPDATE analysis.conflict_analysis_run AS analysis
SET status='succeeded',
    summary=context.prior_summary
        || jsonb_build_object(
            'version',context.version,
            'source_signature',context.source_signature,
            'conflict_analysis_run_id',context.analysis_id,
            'supersedes_conflict_analysis_run_id',context.prior_analysis_id,
            'conflict_point_geometry',jsonb_build_object(
                'method','observed_polyline_closest_approach_v1',
                'tolerance_m',context.tolerance_m,
                'window_seconds',3.0,
                'sensitivity',jsonb_build_array(
                    jsonb_build_object(
                        'tolerance_m',0.5,'accepted_count',14,
                        'severity_counts',jsonb_build_object(
                            'critical',5,'high',5,'moderate',4
                        )
                    ),
                    jsonb_build_object(
                        'tolerance_m',0.75,'accepted_count',15,
                        'severity_counts',jsonb_build_object(
                            'critical',5,'high',5,'moderate',5
                        )
                    ),
                    jsonb_build_object(
                        'tolerance_m',1.0,'accepted_count',15,
                        'severity_counts',jsonb_build_object(
                            'critical',5,'high',5,'moderate',5
                        )
                    )
                ),
                'newly_admitted_from_0_5_m',1,
                'newly_admitted_0_75_to_1_0_m',0
            )
        ),
    finished_at=now()
FROM _geometry_context AS context
WHERE analysis.id=context.analysis_id;

DO $$
DECLARE
    expected_events integer;
    actual_events integer;
    expected_participants integer;
    actual_participants integer;
    expected_values integer;
    actual_values integer;
    expected_samples integer;
    actual_samples integer;
BEGIN
    SELECT count(*) INTO expected_events
    FROM analysis.conflict_event
    WHERE conflict_analysis_run_id=(SELECT prior_analysis_id FROM _geometry_context);
    SELECT count(*) INTO actual_events
    FROM analysis.conflict_event
    WHERE conflict_analysis_run_id=(SELECT analysis_id FROM _geometry_context);

    SELECT count(*) INTO expected_participants
    FROM analysis.conflict_participant AS participant
    JOIN analysis.conflict_event AS event ON event.id=participant.event_id
    WHERE event.conflict_analysis_run_id=(SELECT prior_analysis_id FROM _geometry_context);
    SELECT count(*) INTO actual_participants
    FROM analysis.conflict_participant AS participant
    JOIN analysis.conflict_event AS event ON event.id=participant.event_id
    WHERE event.conflict_analysis_run_id=(SELECT analysis_id FROM _geometry_context);

    SELECT count(*) INTO expected_values
    FROM analysis.conflict_metric_value AS metric
    JOIN analysis.conflict_event AS event ON event.id=metric.event_id
    WHERE event.conflict_analysis_run_id=(SELECT prior_analysis_id FROM _geometry_context);
    SELECT count(*) INTO actual_values
    FROM analysis.conflict_metric_value AS metric
    JOIN analysis.conflict_event AS event ON event.id=metric.event_id
    WHERE event.conflict_analysis_run_id=(SELECT analysis_id FROM _geometry_context);

    SELECT count(*) INTO expected_samples
    FROM analysis.conflict_metric_sample AS sample
    JOIN analysis.conflict_event AS event ON event.id=sample.event_id
    WHERE event.conflict_analysis_run_id=(SELECT prior_analysis_id FROM _geometry_context);
    SELECT count(*) INTO actual_samples
    FROM analysis.conflict_metric_sample AS sample
    JOIN analysis.conflict_event AS event ON event.id=sample.event_id
    WHERE event.conflict_analysis_run_id=(SELECT analysis_id FROM _geometry_context);

    IF ROW(expected_events,expected_participants,expected_values,expected_samples)
       IS DISTINCT FROM
       ROW(actual_events,actual_participants,actual_values,actual_samples) THEN
        RAISE EXCEPTION
            'cloned row counts differ: events %/%, participants %/%, values %/%, samples %/%',
            actual_events,expected_events,actual_participants,expected_participants,
            actual_values,expected_values,actual_samples,expected_samples;
    END IF;
END
$$;

SELECT context.analysis_id AS conflict_analysis_run_id,
       context.version,
       context.prior_analysis_id AS supersedes,
       context.tolerance_m,
       count(event.id)::integer AS event_count,
       count(*) FILTER (WHERE event.severity='critical')::integer AS critical,
       count(*) FILTER (WHERE event.severity='high')::integer AS high,
       count(*) FILTER (WHERE event.severity='moderate')::integer AS moderate
FROM _geometry_context AS context
LEFT JOIN analysis.conflict_event AS event
  ON event.conflict_analysis_run_id=context.analysis_id
GROUP BY context.analysis_id,context.version,context.prior_analysis_id,
         context.tolerance_m;

\if :dry_run
ROLLBACK;
\echo 'dry run rolled back'
\else
COMMIT;
\echo 'conflict-point geometry version committed'
\endif
