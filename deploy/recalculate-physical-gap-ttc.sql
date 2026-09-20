\if :{?run_id}
\else
\echo 'run_id psql variable is required'
\quit
\endif

BEGIN;

CREATE TEMP TABLE _ttc_context ON COMMIT DROP AS
SELECT processing.id AS run_id,
       processing.project_id,
       project.site_id,
       processing.calibration_id,
       sumo.id AS sumo_run_id,
       sumo.kinematics_run_id,
       sumo.sumo_version,
       sumo.source_signature AS sumo_source_signature,
       gen_random_uuid() AS ttc_run_id,
       (
           SELECT COALESCE(max(version),0)+1
           FROM analysis.ttc_analysis_run
           WHERE run_id=processing.id
       )::integer AS ttc_version,
       gen_random_uuid() AS conflict_run_id,
       (
           SELECT COALESCE(max(version),0)+1
           FROM analysis.conflict_analysis_run
           WHERE run_id=processing.id
       )::integer AS conflict_version,
       (
           SELECT COALESCE(max(attempt),0)+1
           FROM core.run_stage
           WHERE run_id=processing.id AND name='ttc'
       )::integer AS ttc_attempt,
       (
           SELECT COALESCE(max(attempt),0)+1
           FROM core.run_stage
           WHERE run_id=processing.id AND name='conflicts'
       )::integer AS conflict_attempt,
       COALESCE((
           SELECT prior.parameters->'unreliable_vehicle_ids'
           FROM analysis.conflict_analysis_run AS prior
           WHERE prior.run_id=processing.id AND prior.status='succeeded'
           ORDER BY prior.version DESC
           LIMIT 1
       ),'[]'::jsonb) AS unreliable_vehicle_ids
FROM core.processing_run AS processing
JOIN core.project AS project ON project.id=processing.project_id
JOIN LATERAL (
    SELECT candidate.*
    FROM analysis.sumo_run AS candidate
    WHERE candidate.run_id=processing.id AND candidate.status='succeeded'
    ORDER BY candidate.version DESC
    LIMIT 1
) AS sumo ON true
WHERE processing.id=:'run_id'::uuid
  AND processing.status IN ('qa_required','approved');

DO $$
BEGIN
    IF (SELECT count(*) FROM _ttc_context) <> 1 THEN
        RAISE EXCEPTION 'run is missing, unsupported, or has no succeeded SUMO analysis';
    END IF;
END
$$;

CREATE TEMP TABLE _ttc_samples ON COMMIT DROP AS
WITH inputs AS (
    SELECT safety.vehicle_id,
           safety.leader_vehicle_id,
           safety.frame_number,
           safety.time_seconds,
           safety.lane_id,
           safety.lane_position_m AS ego_front_position_m,
           leader_safety.lane_position_m AS leader_front_position_m,
           leader_safety.lane_id AS leader_lane_id,
           CASE leader_track.class_id
               WHEN 2 THEN 4.5
               WHEN 3 THEN 2.1
               WHEN 5 THEN 12.0
               WHEN 7 THEN 8.0
           END::double precision AS leader_length_m,
           safety.space_gap_m AS source_residual_gap_m,
           ego_kinematics.x_smooth_m AS x_m,
           ego_kinematics.y_smooth_m AS y_m,
           ego_kinematics.speed_mps AS ego_speed_mps,
           leader_kinematics.speed_mps AS leader_speed_mps,
           ego_kinematics.source_kind,
           ego_kinematics.quality_flags AS ego_quality_flags,
           leader_kinematics.quality_flags AS leader_quality_flags,
           leader_track.class_id AS leader_class_id
    FROM _ttc_context AS context
    JOIN analysis.road_section_safety_sample AS safety
      ON safety.sumo_run_id=context.sumo_run_id
    LEFT JOIN analysis.road_section_safety_sample AS leader_safety
      ON leader_safety.sumo_run_id=safety.sumo_run_id
     AND leader_safety.vehicle_id=safety.leader_vehicle_id
     AND leader_safety.frame_number=safety.frame_number
    LEFT JOIN tracking.normalized_track AS leader_track
      ON leader_track.run_id=safety.run_id
     AND leader_track.vehicle_id=safety.leader_vehicle_id
    LEFT JOIN analysis.kinematics_sample AS ego_kinematics
      ON ego_kinematics.kinematics_run_id=context.kinematics_run_id
     AND ego_kinematics.vehicle_id=safety.vehicle_id
     AND ego_kinematics.frame_number=safety.frame_number
    LEFT JOIN analysis.kinematics_sample AS leader_kinematics
      ON leader_kinematics.kinematics_run_id=context.kinematics_run_id
     AND leader_kinematics.vehicle_id=safety.leader_vehicle_id
     AND leader_kinematics.frame_number=safety.frame_number
    WHERE safety.leader_vehicle_id IS NOT NULL
), calculated AS (
    SELECT inputs.*,
           leader_front_position_m-leader_length_m-ego_front_position_m
               AS physical_gap_m,
           ego_speed_mps-leader_speed_mps AS closing_speed_mps,
           ego_front_position_m IS NULL
               OR leader_front_position_m IS NULL
               OR leader_length_m IS NULL
               OR ego_speed_mps IS NULL
               OR leader_speed_mps IS NULL
               OR leader_lane_id IS DISTINCT FROM lane_id AS missing_input
    FROM inputs
)
SELECT vehicle_id,
       leader_vehicle_id,
       frame_number,
       time_seconds,
       lane_id,
       ego_front_position_m,
       leader_front_position_m,
       leader_length_m,
       source_residual_gap_m,
       physical_gap_m,
       ego_speed_mps,
       leader_speed_mps,
       closing_speed_mps,
       CASE
           WHEN missing_input OR physical_gap_m <= 0 OR closing_speed_mps <= 1e-6
               THEN NULL
           ELSE physical_gap_m/closing_speed_mps
       END::double precision AS ttc_seconds,
       CASE
           WHEN missing_input THEN 'missing_input'
           WHEN physical_gap_m <= 0 THEN 'nonpositive_gap'
           WHEN closing_speed_mps <= 1e-6 THEN 'not_closing'
           ELSE 'computed'
       END::text AS applicability,
       x_m,
       y_m,
       source_kind,
       to_jsonb(array_remove(ARRAY[
           CASE WHEN missing_input THEN 'missing_ttc_input' END,
           CASE WHEN leader_lane_id IS DISTINCT FROM lane_id
               THEN 'different_lane_snapshot' END,
           CASE WHEN leader_class_id IS NULL OR leader_length_m IS NULL
               THEN 'unknown_leader_vehicle_class' END,
           CASE WHEN physical_gap_m <= 0 THEN 'nonpositive_physical_gap' END,
           CASE WHEN physical_gap_m IS NOT NULL
                     AND source_residual_gap_m IS NOT NULL
                     AND abs((physical_gap_m-source_residual_gap_m)-2.5) > 1e-9
               THEN 'unexpected_legacy_gap_offset' END
       ],NULL)) AS quality_flags
FROM calculated;

ALTER TABLE _ttc_context ADD COLUMN ttc_source_signature text;
UPDATE _ttc_context
SET ttc_source_signature=(
    SELECT encode(sha256(convert_to(string_agg(
        concat_ws(E'\t',vehicle_id,leader_vehicle_id,frame_number,time_seconds,
                  lane_id,ego_front_position_m,leader_front_position_m,
                  leader_length_m,ego_speed_mps,leader_speed_mps,ttc_seconds),
        E'\n' ORDER BY frame_number,vehicle_id,leader_vehicle_id
    ),'UTF8')),'hex')
    FROM _ttc_samples
);

INSERT INTO core.run_stage
    (run_id,name,sequence,attempt,status,started_at)
SELECT run_id,'ttc',4,ttc_attempt,'running',now()
FROM _ttc_context;

INSERT INTO analysis.ttc_analysis_run
    (id,run_id,sumo_run_id,kinematics_run_id,version,status,method,formula,
     source_signature,parameters)
SELECT ttc_run_id,run_id,sumo_run_id,kinematics_run_id,ttc_version,'running',
       'road-section-physical-bumper-gap-constant-velocity-v2',
       '(leader_front_position_m - leader_length_m - ego_front_position_m) / (ego_speed_mps - leader_speed_mps), when physical_gap_m > 0 and closing_speed_mps > 1e-6; SUMO minGap is not subtracted',
       ttc_source_signature,
       jsonb_build_object(
           'maximum_ttc_seconds',1.5,
           'closing_speed_epsilon_mps',1e-6,
           'vehicle_lengths_m_by_yolo_class',
               jsonb_build_object('2',4.5,'3',2.1,'5',12.0,'7',8.0),
           'subtract_sumo_min_gap',false,
           'constant_velocity_assumption',true
       )
FROM _ttc_context;

INSERT INTO analysis.road_section_ttc_sample (
    ttc_analysis_run_id,run_id,vehicle_id,leader_vehicle_id,frame_number,
    time_seconds,lane_id,ego_front_position_m,leader_front_position_m,
    leader_length_m,source_residual_gap_m,physical_gap_m,ego_speed_mps,
    leader_speed_mps,closing_speed_mps,ttc_seconds,applicability,quality_flags
)
SELECT context.ttc_run_id,context.run_id,sample.vehicle_id,
       sample.leader_vehicle_id,sample.frame_number,sample.time_seconds,
       sample.lane_id,sample.ego_front_position_m,sample.leader_front_position_m,
       sample.leader_length_m,sample.source_residual_gap_m,sample.physical_gap_m,
       sample.ego_speed_mps,sample.leader_speed_mps,sample.closing_speed_mps,
       sample.ttc_seconds,sample.applicability,sample.quality_flags
FROM _ttc_context AS context
CROSS JOIN _ttc_samples AS sample;

CREATE TEMP TABLE _grouped_candidates ON COMMIT DROP AS
WITH below_threshold AS (
    SELECT sample.*,
           least(vehicle_id,leader_vehicle_id) AS pair_a,
           greatest(vehicle_id,leader_vehicle_id) AS pair_b
    FROM _ttc_samples AS sample
    WHERE ttc_seconds BETWEEN 0 AND 1.5
), lagged AS (
    SELECT below_threshold.*,
           lag(frame_number) OVER (
               PARTITION BY pair_a,pair_b ORDER BY frame_number,time_seconds
           ) AS prior_frame,
           lag(time_seconds) OVER (
               PARTITION BY pair_a,pair_b ORDER BY frame_number,time_seconds
           ) AS prior_time
    FROM below_threshold
), marked AS (
    SELECT lagged.*,
           CASE
               WHEN prior_frame IS NULL
                 OR frame_number-prior_frame < 1
                 OR frame_number-prior_frame > 1
                 OR time_seconds-prior_time <= 0
                 OR time_seconds-prior_time > 0.5
               THEN 1 ELSE 0
           END AS new_event
    FROM lagged
)
SELECT marked.*,
       sum(new_event) OVER (
           PARTITION BY pair_a,pair_b
           ORDER BY frame_number,time_seconds ROWS UNBOUNDED PRECEDING
       )::integer AS event_number
FROM marked;

CREATE TEMP TABLE _new_events ON COMMIT DROP AS
WITH aggregate AS (
    SELECT pair_a,pair_b,event_number,
           min(frame_number) AS begin_frame,
           max(frame_number) AS end_frame,
           min(time_seconds) AS begin_time_seconds,
           max(time_seconds) AS end_time_seconds,
           min(ttc_seconds) AS min_ttc_seconds,
           min(physical_gap_m) AS min_physical_gap_m,
           count(*)::integer AS sample_count,
           count(DISTINCT lane_id)::integer AS lane_count,
           count(DISTINCT (vehicle_id,leader_vehicle_id))::integer AS role_count,
           array_agg(DISTINCT lane_id ORDER BY lane_id) AS lane_ids
    FROM _grouped_candidates
    GROUP BY pair_a,pair_b,event_number
), ranked AS (
    SELECT candidate.*,
           row_number() OVER (
               PARTITION BY pair_a,pair_b,event_number
               ORDER BY ttc_seconds,time_seconds,frame_number
           ) AS critical_rank
    FROM _grouped_candidates AS candidate
), combined AS (
    SELECT gen_random_uuid() AS event_id,
           aggregate.*,
           critical.vehicle_id AS ego_vehicle_id,
           critical.leader_vehicle_id AS foe_vehicle_id,
           critical.frame_number AS critical_frame,
           critical.time_seconds AS critical_time_seconds,
           critical.x_m,
           critical.y_m,
           critical.source_kind,
           array_remove(ARRAY[
               CASE WHEN aggregate.sample_count=1 THEN 'single_sample_event' END,
               CASE WHEN aggregate.end_time_seconds-aggregate.begin_time_seconds < 0.5
                   THEN 'short_duration' END,
               CASE WHEN aggregate.min_physical_gap_m <= 0.5
                   THEN 'near_zero_physical_gap' END,
               CASE WHEN aggregate.min_ttc_seconds < 0.1
                   THEN 'ttc_below_method_resolution' END,
               CASE WHEN aggregate.role_count > 1 THEN 'role_reversal' END,
               CASE WHEN critical.source_kind='interpolated'
                   THEN 'interpolated_critical_sample' END,
               CASE WHEN critical.x_m IS NULL OR critical.y_m IS NULL
                   THEN 'missing_critical_position' END,
               CASE WHEN EXISTS (
                   SELECT 1
                   FROM _ttc_context AS context,
                        jsonb_array_elements_text(context.unreliable_vehicle_ids) AS value
                   WHERE value::bigint IN (aggregate.pair_a,aggregate.pair_b)
               ) THEN 'known_identity_fragmentation' END
           ],NULL)::text[] AS quality_flags
    FROM aggregate
    JOIN ranked AS critical
      ON critical.pair_a=aggregate.pair_a
     AND critical.pair_b=aggregate.pair_b
     AND critical.event_number=aggregate.event_number
     AND critical.critical_rank=1
)
SELECT combined.*,
       CASE WHEN lane_count > 1 OR role_count > 1
           THEN 'lane_change' ELSE 'rear_end' END::text AS encounter_type,
       CASE WHEN min_ttc_seconds <= 0.5 THEN 'critical'
            WHEN min_ttc_seconds <= 1.0 THEN 'high'
            ELSE 'moderate' END::text AS severity,
       CASE WHEN cardinality(quality_flags) > 0
           THEN 'needs_review' ELSE 'pending' END::text AS qa_status
FROM combined;

INSERT INTO analysis.metric_version
    (metric_definition_id,version,formula,threshold,parameters,
     sumo_version,effective_from)
SELECT definition.id,
       'road-section-physical-gap-ttc-v2',
       '(leader_front_position_m - leader_length_m - ego_front_position_m) / (ego_speed_mps - leader_speed_mps), when physical_gap_m > 0 and closing_speed_mps > 1e-6; SUMO minGap is not subtracted',
       jsonb_build_object(
           'event_maximum_ttc_seconds',1.5,
           'severity_bins_seconds',jsonb_build_array(0.5,1.0,1.5)
       ),
       jsonb_build_object(
           'analysis_method','road-section-physical-bumper-gap-constant-velocity-v2',
           'closing_speed_epsilon_mps',1e-6,
           'vehicle_lengths_m_by_yolo_class',
               jsonb_build_object('2',4.5,'3',2.1,'5',12.0,'7',8.0),
           'subtract_sumo_min_gap',false,
           'constant_velocity_assumption',true
       ),
       context.sumo_version,
       now()
FROM analysis.metric_definition AS definition
CROSS JOIN _ttc_context AS context
WHERE definition.code='TTC'
ON CONFLICT (metric_definition_id,version) DO NOTHING;

CREATE TEMP TABLE _ttc_metric ON COMMIT DROP AS
SELECT version.id AS metric_version_id
FROM analysis.metric_version AS version
JOIN analysis.metric_definition AS definition
  ON definition.id=version.metric_definition_id
WHERE definition.code='TTC'
  AND version.version='road-section-physical-gap-ttc-v2';

ALTER TABLE _ttc_context ADD COLUMN conflict_source_signature text;
UPDATE _ttc_context
SET conflict_source_signature=encode(sha256(convert_to(
    ttc_source_signature
    || 'fhwa-ssam-road-section-physical-gap-ttc-v2'
    || '0.5/1.0/1.5;max_frame_gap=1;max_time_gap=0.5',
    'UTF8'
)),'hex');

INSERT INTO core.run_stage
    (run_id,name,sequence,attempt,status,started_at)
SELECT run_id,'conflicts',5,conflict_attempt,'running',now()
FROM _ttc_context;

INSERT INTO analysis.conflict_analysis_run
    (id,run_id,sumo_run_id,kinematics_run_id,version,status,
     source_signature,parameters)
SELECT conflict_run_id,run_id,sumo_run_id,kinematics_run_id,
       conflict_version,'running',conflict_source_signature,
       jsonb_build_object(
           'analysis_method','fhwa-ssam-road-section-physical-gap-ttc-v2',
           'metric_version','road-section-physical-gap-ttc-v2',
           'ttc_analysis_run_id',ttc_run_id,
           'maximum_ttc_seconds',1.5,
           'critical_ttc_seconds',0.5,
           'high_ttc_seconds',1.0,
           'maximum_frame_gap',1,
           'maximum_time_gap_seconds',0.5,
           'minimum_duration_seconds',0.5,
           'near_zero_gap_m',0.5,
           'ttc_resolution_seconds',0.1,
           'included_metrics',jsonb_build_array('TTC'),
           'unreliable_vehicle_ids',unreliable_vehicle_ids
       )
FROM _ttc_context;

INSERT INTO analysis.conflict_event (
    id,conflict_analysis_run_id,run_id,event_type,encounter_type,
    begin_time_seconds,critical_time_seconds,end_time_seconds,
    geographic_position,aerial_position,severity,qa_status,source_system,metadata
)
SELECT event.event_id,
       context.conflict_run_id,
       context.run_id,
       'road_section_vehicle_conflict',
       event.encounter_type,
       event.begin_time_seconds,
       event.critical_time_seconds,
       event.end_time_seconds,
       source.geographic_position,
       CASE WHEN event.x_m IS NULL OR event.y_m IS NULL THEN NULL
            ELSE ST_MakePoint(event.x_m,event.y_m) END,
       event.severity,
       event.qa_status,
       'custom',
       jsonb_build_object(
           'analysis_method','fhwa-ssam-road-section-physical-gap-ttc-v2',
           'ttc_analysis_run_id',context.ttc_run_id,
           'conflict_analysis_run_id',context.conflict_run_id,
           'sumo_run_id',context.sumo_run_id,
           'begin_frame',event.begin_frame,
           'critical_frame',event.critical_frame,
           'end_frame',event.end_frame,
           'duration_seconds',event.end_time_seconds-event.begin_time_seconds,
           'sample_count',event.sample_count,
           'lane_ids',to_jsonb(event.lane_ids),
           'quality_flags',to_jsonb(event.quality_flags),
           'gap_definition','physical_bumper_clearance',
           'subtract_sumo_min_gap',false,
           'pet_applicability','not_applicable_road_section'
       )
FROM _new_events AS event
CROSS JOIN _ttc_context AS context
LEFT JOIN tracking.normalized_track_sample AS source
  ON source.run_id=context.run_id
 AND source.vehicle_id=event.ego_vehicle_id
 AND source.frame_number=event.critical_frame;

INSERT INTO analysis.conflict_participant
    (event_id,run_id,vehicle_id,role,participant_order)
SELECT event.event_id,context.run_id,event.ego_vehicle_id,'ego',1
FROM _new_events AS event CROSS JOIN _ttc_context AS context
UNION ALL
SELECT event.event_id,context.run_id,event.foe_vehicle_id,'foe',2
FROM _new_events AS event CROSS JOIN _ttc_context AS context;

INSERT INTO analysis.conflict_metric_value
    (event_id,metric_version_id,aggregation,value,value_time_seconds,quality_flags)
SELECT event.event_id,metric.metric_version_id,'min',event.min_ttc_seconds,
       event.critical_time_seconds,'[]'::jsonb
FROM _new_events AS event CROSS JOIN _ttc_metric AS metric;

INSERT INTO analysis.conflict_metric_sample
    (event_id,metric_version_id,frame_number,time_seconds,value,quality_flags)
SELECT event.event_id,metric.metric_version_id,candidate.frame_number,
       candidate.time_seconds,candidate.ttc_seconds,candidate.quality_flags
FROM _new_events AS event
JOIN _grouped_candidates AS candidate
  ON candidate.pair_a=event.pair_a
 AND candidate.pair_b=event.pair_b
 AND candidate.event_number=event.event_number
CROSS JOIN _ttc_metric AS metric;

WITH counts AS (
    SELECT count(*)::integer AS sample_count,
           count(*) FILTER (WHERE applicability='computed')::integer AS computed,
           count(*) FILTER (WHERE applicability='not_closing')::integer AS not_closing,
           count(*) FILTER (WHERE applicability='nonpositive_gap')::integer AS nonpositive_gap,
           count(*) FILTER (WHERE applicability='missing_input')::integer AS missing_input,
           count(*) FILTER (WHERE ttc_seconds BETWEEN 0 AND 1.5)::integer
               AS candidate_sample_count,
           min(ttc_seconds) AS min_ttc,
           percentile_cont(0.5) WITHIN GROUP (ORDER BY ttc_seconds)
               FILTER (WHERE ttc_seconds IS NOT NULL) AS median_ttc,
           avg(ttc_seconds) AS mean_ttc,
           percentile_cont(0.85) WITHIN GROUP (ORDER BY ttc_seconds)
               FILTER (WHERE ttc_seconds IS NOT NULL) AS p85_ttc,
           max(ttc_seconds) AS max_ttc,
           min(physical_gap_m) AS min_physical_gap,
           max(abs((physical_gap_m-source_residual_gap_m)-2.5))
               FILTER (WHERE physical_gap_m IS NOT NULL
                         AND source_residual_gap_m IS NOT NULL)
               AS max_gap_offset_error
    FROM _ttc_samples
), summary AS (
    SELECT jsonb_build_object(
        'run_id',context.run_id,
        'sumo_run_id',context.sumo_run_id,
        'kinematics_run_id',context.kinematics_run_id,
        'ttc_analysis_run_id',context.ttc_run_id,
        'version',context.ttc_version,
        'analysis_method','road-section-physical-bumper-gap-constant-velocity-v2',
        'formula','physical_gap_m / closing_speed_mps; SUMO minGap is not subtracted',
        'source_signature',context.ttc_source_signature,
        'sample_count',counts.sample_count,
        'applicability_counts',jsonb_build_object(
            'computed',counts.computed,
            'not_closing',counts.not_closing,
            'nonpositive_gap',counts.nonpositive_gap,
            'missing_input',counts.missing_input
        ),
        'candidate_sample_count',counts.candidate_sample_count,
        'ttc_seconds',jsonb_build_object(
            'count',counts.computed,'min',counts.min_ttc,
            'median',counts.median_ttc,'mean',counts.mean_ttc,
            'p85',counts.p85_ttc,'max',counts.max_ttc
        ),
        'physical_gap_m',jsonb_build_object('min',counts.min_physical_gap),
        'legacy_gap_correction_m',jsonb_build_object(
            'expected',2.5,'maximum_absolute_error',counts.max_gap_offset_error
        ),
        'parameters',jsonb_build_object(
            'maximum_ttc_seconds',1.5,
            'closing_speed_epsilon_mps',1e-6,
            'subtract_sumo_min_gap',false,
            'constant_velocity_assumption',true
        )
    ) AS value
    FROM _ttc_context AS context CROSS JOIN counts
)
UPDATE analysis.ttc_analysis_run AS run
SET status='succeeded',summary=summary.value,finished_at=now()
FROM _ttc_context AS context CROSS JOIN summary
WHERE run.id=context.ttc_run_id AND run.status='running';

UPDATE core.run_stage AS stage
SET status='succeeded',finished_at=now(),quality_summary=run.summary
FROM _ttc_context AS context
JOIN analysis.ttc_analysis_run AS run ON run.id=context.ttc_run_id
WHERE stage.run_id=context.run_id
  AND stage.name='ttc'
  AND stage.attempt=context.ttc_attempt
  AND stage.status='running';

WITH summary AS (
    SELECT jsonb_build_object(
        'run_id',context.run_id,
        'sumo_run_id',context.sumo_run_id,
        'ttc_analysis_run_id',context.ttc_run_id,
        'conflict_analysis_run_id',context.conflict_run_id,
        'version',context.conflict_version,
        'analysis_method','fhwa-ssam-road-section-physical-gap-ttc-v2',
        'source_signature',context.conflict_source_signature,
        'event_count',count(*),
        'severity_counts',jsonb_build_object(
            'critical',count(*) FILTER (WHERE event.severity='critical'),
            'high',count(*) FILTER (WHERE event.severity='high'),
            'moderate',count(*) FILTER (WHERE event.severity='moderate')
        ),
        'encounter_counts',jsonb_build_object(
            'rear_end',count(*) FILTER (WHERE event.encounter_type='rear_end'),
            'lane_change',count(*) FILTER (WHERE event.encounter_type='lane_change')
        ),
        'qa_status_counts',jsonb_build_object(
            'pending',count(*) FILTER (WHERE event.qa_status='pending'),
            'needs_review',count(*) FILTER (WHERE event.qa_status='needs_review')
        ),
        'metric_distributions',jsonb_build_object(
            'TTC',jsonb_build_object(
                'count',count(*),'min',min(event.min_ttc_seconds),
                'median',percentile_cont(0.5) WITHIN GROUP
                    (ORDER BY event.min_ttc_seconds),
                'mean',avg(event.min_ttc_seconds),
                'p85',percentile_cont(0.85) WITHIN GROUP
                    (ORDER BY event.min_ttc_seconds),
                'max',max(event.min_ttc_seconds)
            )
        ),
        'scope',jsonb_build_object(
            'included',jsonb_build_array('TTC'),
            'excluded',jsonb_build_array(
                'SGAP','TGAP','DRAC','MDRAC','BR','PET','PPET'
            )
        ),
        'parameters',jsonb_build_object(
            'maximum_ttc_seconds',1.5,
            'critical_ttc_seconds',0.5,
            'high_ttc_seconds',1.0,
            'maximum_frame_gap',1,
            'maximum_time_gap_seconds',0.5
        ),
        'metric_version_ids',jsonb_build_object(
            'TTC',(SELECT metric_version_id FROM _ttc_metric)
        )
    ) AS value
    FROM _ttc_context AS context CROSS JOIN _new_events AS event
    GROUP BY context.run_id,context.sumo_run_id,context.ttc_run_id,
             context.conflict_run_id,context.conflict_version,
             context.conflict_source_signature
)
UPDATE analysis.conflict_analysis_run AS run
SET status='succeeded',summary=summary.value,finished_at=now()
FROM _ttc_context AS context CROSS JOIN summary
WHERE run.id=context.conflict_run_id AND run.status='running';

UPDATE core.run_stage AS stage
SET status='succeeded',finished_at=now(),quality_summary=run.summary
FROM _ttc_context AS context
JOIN analysis.conflict_analysis_run AS run ON run.id=context.conflict_run_id
WHERE stage.run_id=context.run_id
  AND stage.name='conflicts'
  AND stage.attempt=context.conflict_attempt
  AND stage.status='running';

SELECT context.ttc_run_id,
       context.ttc_version,
       context.conflict_run_id,
       context.conflict_version,
       (SELECT count(*) FROM _ttc_samples) AS ttc_sample_count,
       (SELECT count(*) FROM _ttc_samples WHERE ttc_seconds IS NOT NULL)
           AS computed_ttc_count,
       (SELECT count(*) FROM _ttc_samples WHERE ttc_seconds BETWEEN 0 AND 1.5)
           AS candidate_sample_count,
       (SELECT count(*) FROM _new_events) AS conflict_event_count
FROM _ttc_context AS context;

\if :{?dry_run}
ROLLBACK;
\else
COMMIT;
\endif
