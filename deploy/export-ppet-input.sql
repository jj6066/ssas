\set ON_ERROR_STOP on

\if :{?run_id}
\else
\echo 'run_id psql variable is required'
\quit
\endif

WITH latest_conflict AS (
    SELECT conflict.id,conflict.run_id,conflict.kinematics_run_id,
           conflict.version,conflict.source_signature
    FROM analysis.conflict_analysis_run AS conflict
    WHERE conflict.run_id=:'run_id'::uuid
      AND conflict.status='succeeded'
    ORDER BY conflict.version DESC
    LIMIT 1
), latest_pet AS (
    SELECT pet.id,pet.run_id,pet.source_conflict_analysis_run_id,
           pet.kinematics_run_id,pet.version,pet.source_signature,
           pet.parameters
    FROM analysis.pet_analysis_run AS pet
    JOIN latest_conflict AS conflict
      ON conflict.id=pet.source_conflict_analysis_run_id
     AND conflict.run_id=pet.run_id
     AND conflict.kinematics_run_id=pet.kinematics_run_id
    WHERE pet.status='succeeded'
    ORDER BY pet.version DESC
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
               'geometry',jsonb_build_object(
                   'valid',result.geometry_valid,
                   'reason',CASE WHEN result.geometry_valid
                       THEN NULL ELSE 'paths_do_not_share_location' END,
                   'x',result.conflict_x_m,
                   'y',result.conflict_y_m,
                   'path_separation_m',result.path_separation_m,
                   'arrival_times_by_vehicle',CASE
                       WHEN result.geometry_valid THEN jsonb_build_object(
                           result.participant_1_vehicle_id::text,
                           CASE
                               WHEN result.encroaching_vehicle_id=result.participant_1_vehicle_id
                               THEN result.encroaching_arrival_time_seconds
                               ELSE result.subsequent_arrival_time_seconds
                           END,
                           result.participant_2_vehicle_id::text,
                           CASE
                               WHEN result.encroaching_vehicle_id=result.participant_2_vehicle_id
                               THEN result.encroaching_arrival_time_seconds
                               ELSE result.subsequent_arrival_time_seconds
                           END
                       )
                       ELSE '{}'::jsonb
                   END
               ),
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
                                      'speed_mps',kinematics.speed_mps,
                                      'source_kind',kinematics.source_kind,
                                      'quality_flags',kinematics.quality_flags
                                  )
                                  ORDER BY kinematics.time_seconds,
                                           kinematics.frame_number
                              ) AS samples
                       FROM analysis.conflict_participant AS participant
                       JOIN analysis.kinematics_sample AS kinematics
                         ON kinematics.kinematics_run_id=latest_pet.kinematics_run_id
                        AND kinematics.run_id=participant.run_id
                        AND kinematics.vehicle_id=participant.vehicle_id
                       WHERE participant.event_id=event.id
                         AND kinematics.time_seconds BETWEEN
                             GREATEST(
                                 0.0,
                                 CASE
                                     WHEN result.geometry_valid THEN
                                         LEAST(
                                             result.encroaching_arrival_time_seconds,
                                             result.subsequent_arrival_time_seconds
                                         ) - 3.0
                                     ELSE event.begin_time_seconds - 3.0
                                 END
                             )
                             AND CASE
                                 WHEN result.geometry_valid THEN
                                     GREATEST(
                                         result.encroaching_arrival_time_seconds,
                                         result.subsequent_arrival_time_seconds
                                     ) + 0.5
                                 ELSE event.end_time_seconds + 3.0
                             END
                         AND kinematics.x_smooth_m IS NOT NULL
                         AND kinematics.y_smooth_m IS NOT NULL
                       GROUP BY participant.vehicle_id
                   ) AS trajectory
               ),'{}'::jsonb)
           ) AS value
    FROM latest_conflict
    JOIN latest_pet ON true
    JOIN analysis.conflict_event AS event
      ON event.conflict_analysis_run_id=latest_conflict.id
    JOIN analysis.conflict_pet_result AS result
      ON result.pet_analysis_run_id=latest_pet.id
     AND result.source_event_id=event.id
)
SELECT jsonb_build_object(
    'context',jsonb_build_object(
        'run_id',latest_conflict.run_id,
        'kinematics_run_id',latest_conflict.kinematics_run_id,
        'conflict_analysis_run_id',latest_conflict.id,
        'conflict_version',latest_conflict.version,
        'conflict_source_signature',latest_conflict.source_signature,
        'pet_analysis_run_id',latest_pet.id,
        'pet_version',latest_pet.version,
        'pet_source_signature',latest_pet.source_signature,
        'geometry_tolerance_m',
            (latest_pet.parameters->>'geometry_tolerance_m')::double precision,
        'prediction_window_seconds',3.0
    ),
    'events',COALESCE(
        jsonb_agg(
            event_payload.value
            ORDER BY event_payload.critical_time_seconds,event_payload.id
        ),
        '[]'::jsonb
    )
)::text
FROM latest_conflict
JOIN latest_pet ON true
LEFT JOIN event_payload ON true
GROUP BY latest_conflict.id,latest_conflict.run_id,
         latest_conflict.kinematics_run_id,latest_conflict.version,
         latest_conflict.source_signature,latest_pet.id,latest_pet.version,
         latest_pet.source_signature,latest_pet.parameters;
