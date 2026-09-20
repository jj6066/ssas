\set ON_ERROR_STOP on

\if :{?run_id}
\else
\echo 'run_id psql variable is required'
\quit
\endif

WITH latest AS (
    SELECT conflict.id,conflict.run_id,conflict.kinematics_run_id,
           conflict.version,conflict.source_signature,conflict.parameters,
           COALESCE(
               (conflict.parameters->>'conflict_point_tolerance_m')::double precision,
               1.0
           ) AS geometry_tolerance_m,
           COALESCE(
               (conflict.parameters->>'conflict_point_window_seconds')::double precision,
               3.0
           ) AS trajectory_window_seconds
    FROM analysis.conflict_analysis_run AS conflict
    WHERE conflict.run_id=:'run_id'::uuid
      AND conflict.status='succeeded'
    ORDER BY conflict.version DESC
    LIMIT 1
), event_payload AS (
    SELECT event.critical_time_seconds,event.id,
           jsonb_build_object(
               'id',event.id,
               'run_id',event.run_id,
               'encounter_type',event.encounter_type,
               'qa_status',event.qa_status,
               'begin_time_seconds',event.begin_time_seconds,
               'critical_time_seconds',event.critical_time_seconds,
               'end_time_seconds',event.end_time_seconds,
               'seed',jsonb_build_object(
                   'x',ST_X(event.aerial_position),
                   'y',ST_Y(event.aerial_position)
               ),
               'participants',COALESCE((
                   SELECT jsonb_agg(
                       jsonb_build_object(
                           'vehicle_id',participant.vehicle_id,
                           'participant_order',participant.participant_order,
                           'role',participant.role,
                           'class_id',track.class_id
                       )
                       ORDER BY participant.participant_order,participant.vehicle_id
                   )
                   FROM analysis.conflict_participant AS participant
                   JOIN tracking.normalized_track AS track
                     ON track.run_id=participant.run_id
                    AND track.vehicle_id=participant.vehicle_id
                   WHERE participant.event_id=event.id
               ),'[]'::jsonb),
               'trajectories',COALESCE((
                   SELECT jsonb_object_agg(
                       trajectory.vehicle_id::text,
                       trajectory.samples
                   )
                   FROM (
                       SELECT participant.vehicle_id,
                              jsonb_agg(
                                  jsonb_build_object(
                                      'vehicle_id',participant.vehicle_id,
                                      'frame_number',kinematics.frame_number,
                                      'time_seconds',kinematics.time_seconds,
                                      'x',kinematics.x_smooth_m,
                                      'y',kinematics.y_smooth_m,
                                      'source_kind',kinematics.source_kind,
                                      'quality_flags',kinematics.quality_flags
                                  )
                                  ORDER BY kinematics.time_seconds,
                                           kinematics.frame_number
                              ) AS samples
                       FROM analysis.conflict_participant AS participant
                       JOIN analysis.kinematics_sample AS kinematics
                         ON kinematics.kinematics_run_id=latest.kinematics_run_id
                        AND kinematics.run_id=participant.run_id
                        AND kinematics.vehicle_id=participant.vehicle_id
                       WHERE participant.event_id=event.id
                         AND kinematics.time_seconds BETWEEN
                             GREATEST(
                                 0.0,
                                 event.begin_time_seconds
                                     - latest.trajectory_window_seconds
                             )
                             AND event.end_time_seconds
                                 + latest.trajectory_window_seconds
                         AND kinematics.x_smooth_m IS NOT NULL
                         AND kinematics.y_smooth_m IS NOT NULL
                       GROUP BY participant.vehicle_id
                   ) AS trajectory
               ),'{}'::jsonb)
           ) AS value
    FROM latest
    JOIN analysis.conflict_event AS event
      ON event.conflict_analysis_run_id=latest.id
)
SELECT jsonb_build_object(
    'context',jsonb_build_object(
        'conflict_analysis_run_id',latest.id,
        'run_id',latest.run_id,
        'kinematics_run_id',latest.kinematics_run_id,
        'version',latest.version,
        'source_signature',latest.source_signature,
        'geometry_tolerance_m',latest.geometry_tolerance_m,
        'trajectory_window_seconds',latest.trajectory_window_seconds
    ),
    'events',COALESCE(
        jsonb_agg(event_payload.value ORDER BY event_payload.critical_time_seconds,event_payload.id),
        '[]'::jsonb
    )
)::text
FROM latest
LEFT JOIN event_payload ON true
GROUP BY latest.id,latest.run_id,latest.kinematics_run_id,latest.version,
         latest.source_signature,latest.geometry_tolerance_m,
         latest.trajectory_window_seconds;
