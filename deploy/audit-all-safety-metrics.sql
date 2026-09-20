\set ON_ERROR_STOP on

-- Joint, read-only audit of the eight surrogate safety measures published for
-- one processing run. All temporary objects and checks are rolled back.
BEGIN;

CREATE TEMP TABLE _ssms_context ON COMMIT DROP AS
SELECT conflict.id AS conflict_id,
       conflict.version AS conflict_version,
       conflict.summary AS conflict_summary,
       ttc.id AS ttc_id,
       ttc.version AS ttc_version,
       pet.id AS pet_id,
       pet.version AS pet_version,
       ppet.id AS ppet_id,
       ppet.version AS ppet_version,
       sgap.id AS sgap_id,
       sgap.metric_version_id AS sgap_metric_version_id,
       tgap.id AS tgap_id,
       tgap.metric_version_id AS tgap_metric_version_id,
       drac.id AS drac_id,
       drac.metric_version_id AS drac_metric_version_id,
       mdrac.id AS mdrac_id,
       mdrac.metric_version_id AS mdrac_metric_version_id,
       br.id AS br_id,
       br.metric_version_id AS br_metric_version_id,
       sgap.source_conflict_analysis_run_id AS sgap_conflict_id,
       sgap.source_ttc_analysis_run_id AS sgap_ttc_id,
       tgap.source_conflict_analysis_run_id AS tgap_conflict_id,
       tgap.source_sgap_analysis_run_id AS tgap_sgap_id,
       tgap.source_ttc_analysis_run_id AS tgap_ttc_id,
       drac.source_conflict_analysis_run_id AS drac_conflict_id,
       drac.source_sgap_analysis_run_id AS drac_sgap_id,
       drac.source_ttc_analysis_run_id AS drac_ttc_id,
       mdrac.source_conflict_analysis_run_id AS mdrac_conflict_id,
       mdrac.source_sgap_analysis_run_id AS mdrac_sgap_id,
       mdrac.source_ttc_analysis_run_id AS mdrac_ttc_id,
       mdrac.source_drac_analysis_run_id AS mdrac_drac_id,
       br.source_conflict_analysis_run_id AS br_conflict_id,
       br.source_ttc_analysis_run_id AS br_ttc_id,
       pet.source_conflict_analysis_run_id AS pet_conflict_id,
       ppet.source_conflict_analysis_run_id AS ppet_conflict_id,
       ppet.source_pet_analysis_run_id AS ppet_pet_id
FROM LATERAL (
    SELECT * FROM analysis.conflict_analysis_run
    WHERE run_id=:'run_id'::uuid AND status='succeeded'
    ORDER BY version DESC LIMIT 1
) AS conflict
CROSS JOIN LATERAL (
    SELECT * FROM analysis.ttc_analysis_run
    WHERE run_id=:'run_id'::uuid AND status='succeeded'
    ORDER BY version DESC LIMIT 1
) AS ttc
CROSS JOIN LATERAL (
    SELECT * FROM analysis.pet_analysis_run
    WHERE run_id=:'run_id'::uuid AND status='succeeded'
    ORDER BY version DESC LIMIT 1
) AS pet
CROSS JOIN LATERAL (
    SELECT * FROM analysis.ppet_analysis_run
    WHERE run_id=:'run_id'::uuid AND status='succeeded'
    ORDER BY version DESC LIMIT 1
) AS ppet
CROSS JOIN LATERAL (
    SELECT * FROM analysis.sgap_analysis_run
    WHERE run_id=:'run_id'::uuid AND status='succeeded'
    ORDER BY version DESC LIMIT 1
) AS sgap
CROSS JOIN LATERAL (
    SELECT * FROM analysis.tgap_analysis_run
    WHERE run_id=:'run_id'::uuid AND status='succeeded'
    ORDER BY version DESC LIMIT 1
) AS tgap
CROSS JOIN LATERAL (
    SELECT * FROM analysis.drac_analysis_run
    WHERE run_id=:'run_id'::uuid AND status='succeeded'
    ORDER BY version DESC LIMIT 1
) AS drac
CROSS JOIN LATERAL (
    SELECT * FROM analysis.mdrac_analysis_run
    WHERE run_id=:'run_id'::uuid AND status='succeeded'
    ORDER BY version DESC LIMIT 1
) AS mdrac
CROSS JOIN LATERAL (
    SELECT * FROM analysis.br_analysis_run
    WHERE run_id=:'run_id'::uuid AND status='succeeded'
    ORDER BY version DESC LIMIT 1
) AS br;

CREATE TEMP TABLE _ssms_metric_version ON COMMIT DROP AS
SELECT 'TTC'::text AS code,
       (conflict_summary->'metric_version_ids'->>'TTC')::uuid AS metric_version_id
FROM _ssms_context
UNION ALL SELECT 'SGAP',sgap_metric_version_id FROM _ssms_context
UNION ALL SELECT 'TGAP',tgap_metric_version_id FROM _ssms_context
UNION ALL SELECT 'DRAC',drac_metric_version_id FROM _ssms_context
UNION ALL SELECT 'MDRAC',mdrac_metric_version_id FROM _ssms_context
UNION ALL SELECT 'BR',br_metric_version_id FROM _ssms_context;

DO $$
DECLARE
    context_row record;
    mismatch_total integer;
BEGIN
    IF (SELECT count(*) FROM _ssms_context) <> 1 THEN
        RAISE EXCEPTION 'all-metric audit could not resolve one complete latest context';
    END IF;
    SELECT * INTO context_row FROM _ssms_context;

    IF context_row.conflict_id <> 'a8400f3a-81ff-4623-83f1-917993d40ba5'::uuid
       OR context_row.ttc_id <> '10aa3351-9021-4e2b-855a-fe141dc6bc12'::uuid
       OR context_row.pet_id <> 'a1b68927-8c40-4ce7-8b3e-cd168a7ec296'::uuid
       OR context_row.ppet_id <> 'ab49774f-939e-4421-b363-6f764d5a4d0d'::uuid
       OR context_row.sgap_id <> '74f75fc6-323a-486f-9154-6b6a000be8cb'::uuid
       OR context_row.tgap_id <> '4274c3cf-d02c-4496-9388-e0e04298e2c9'::uuid
       OR context_row.drac_id <> '6a2335a4-91cd-4bbc-94ad-dfb18d657c5b'::uuid
       OR context_row.mdrac_id <> '58496228-9923-4c6c-94a6-9ef7984b3548'::uuid
       OR context_row.br_id <> 'dc7b00a5-cda1-4e78-8fbf-9a79a06e16f7'::uuid THEN
        RAISE EXCEPTION 'latest analysis IDs differ from the jointly reviewed versions';
    END IF;

    IF context_row.conflict_version <> 3 OR context_row.ttc_version <> 1
       OR context_row.pet_version <> 1 OR context_row.ppet_version <> 1 THEN
        RAISE EXCEPTION 'core metric version numbers differ from expected v3/v1 lineage';
    END IF;

    IF context_row.pet_conflict_id <> context_row.conflict_id
       OR context_row.ppet_conflict_id <> context_row.conflict_id
       OR context_row.ppet_pet_id <> context_row.pet_id
       OR context_row.sgap_conflict_id <> context_row.conflict_id
       OR context_row.sgap_ttc_id <> context_row.ttc_id
       OR context_row.tgap_conflict_id <> context_row.conflict_id
       OR context_row.tgap_sgap_id <> context_row.sgap_id
       OR context_row.tgap_ttc_id <> context_row.ttc_id
       OR context_row.drac_conflict_id <> context_row.conflict_id
       OR context_row.drac_sgap_id <> context_row.sgap_id
       OR context_row.drac_ttc_id <> context_row.ttc_id
       OR context_row.mdrac_conflict_id <> context_row.conflict_id
       OR context_row.mdrac_sgap_id <> context_row.sgap_id
       OR context_row.mdrac_ttc_id <> context_row.ttc_id
       OR context_row.mdrac_drac_id <> context_row.drac_id
       OR context_row.br_conflict_id <> context_row.conflict_id
       OR context_row.br_ttc_id <> context_row.ttc_id THEN
        RAISE EXCEPTION 'cross-metric immutable source lineage mismatch';
    END IF;

    IF (SELECT count(*) FROM analysis.conflict_event AS event
        WHERE event.conflict_analysis_run_id=context_row.conflict_id) <> 124 THEN
        RAISE EXCEPTION 'latest conflict candidate count is not 124';
    END IF;
    IF (SELECT count(*) FROM analysis.conflict_pet_result
        WHERE pet_analysis_run_id=context_row.pet_id) <> 124 THEN
        RAISE EXCEPTION 'PET result count is not 124';
    END IF;
    IF (SELECT count(*) FROM analysis.conflict_ppet_result
        WHERE ppet_analysis_run_id=context_row.ppet_id) <> 124
       OR (SELECT count(*) FROM analysis.conflict_ppet_sample
           WHERE ppet_analysis_run_id=context_row.ppet_id) <> 104 THEN
        RAISE EXCEPTION 'PPET result/sample count differs from 124/104';
    END IF;

    SELECT count(*) INTO mismatch_total
    FROM _ssms_metric_version AS metric
    CROSS JOIN LATERAL (
        SELECT count(*) AS event_total
        FROM analysis.conflict_metric_value AS value
        JOIN analysis.conflict_event AS event ON event.id=value.event_id
        WHERE event.conflict_analysis_run_id=context_row.conflict_id
          AND value.metric_version_id=metric.metric_version_id
    ) AS event_count
    CROSS JOIN LATERAL (
        SELECT count(*) AS sample_total
        FROM analysis.conflict_metric_sample AS sample
        JOIN analysis.conflict_event AS event ON event.id=sample.event_id
        WHERE event.conflict_analysis_run_id=context_row.conflict_id
          AND sample.metric_version_id=metric.metric_version_id
    ) AS sample_count
    WHERE event_count.event_total <> 124 OR sample_count.sample_total <> 499;
    IF mismatch_total <> 0 THEN
        RAISE EXCEPTION 'one or more generic metrics differ from 124 events/499 samples';
    END IF;

    IF EXISTS (
        SELECT 1
        FROM analysis.road_section_ttc_sample AS sample
        WHERE sample.ttc_analysis_run_id=context_row.ttc_id
          AND (
              (sample.applicability='computed' AND (
                  sample.physical_gap_m <= 0
                  OR sample.closing_speed_mps <= 0
                  OR abs(sample.ttc_seconds
                      - sample.physical_gap_m/sample.closing_speed_mps)>1e-8
              ))
              OR (sample.applicability<>'computed' AND sample.ttc_seconds IS NOT NULL)
          )
    ) THEN
        RAISE EXCEPTION 'TTC source formula/applicability audit failed';
    END IF;

    IF EXISTS (
        SELECT 1
        FROM analysis.conflict_metric_sample AS stored
        JOIN _ssms_metric_version AS metric
          ON metric.code='TTC' AND metric.metric_version_id=stored.metric_version_id
        JOIN analysis.conflict_event AS event ON event.id=stored.event_id
        JOIN analysis.conflict_participant AS ego
          ON ego.event_id=event.id AND ego.role='ego'
        LEFT JOIN analysis.road_section_ttc_sample AS source
          ON source.ttc_analysis_run_id=context_row.ttc_id
         AND source.vehicle_id=ego.vehicle_id
         AND source.frame_number=stored.frame_number
        WHERE event.conflict_analysis_run_id=context_row.conflict_id
          AND (
              source.frame_number IS NULL
              OR stored.value IS DISTINCT FROM source.ttc_seconds
              OR abs(stored.time_seconds-source.time_seconds)>1e-8
          )
    ) THEN
        RAISE EXCEPTION 'generic TTC samples differ from immutable TTC source';
    END IF;

    IF EXISTS (
        SELECT 1
        FROM analysis.conflict_pet_result AS result
        WHERE result.pet_analysis_run_id=context_row.pet_id
          AND result.pet_seconds IS NOT NULL
          AND abs(result.pet_seconds-GREATEST(
              0::double precision,
              result.subsequent_arrival_time_seconds
                  - result.encroaching_departure_time_seconds
          ))>1e-8
    ) THEN
        RAISE EXCEPTION 'PET formula audit failed';
    END IF;

    IF EXISTS (
        SELECT 1
        FROM analysis.conflict_ppet_sample AS sample
        WHERE sample.ppet_analysis_run_id=context_row.ppet_id
          AND (
              abs(sample.ppet_seconds-GREATEST(
                  0::double precision,
                  sample.subsequent_predicted_arrival_time_seconds
                      - sample.first_predicted_clearance_time_seconds
              ))>1e-8
              OR sample.occupancy_overlap<>(
                  sample.subsequent_predicted_arrival_time_seconds
                      <=sample.first_predicted_clearance_time_seconds+1e-12
              )
          )
    ) THEN
        RAISE EXCEPTION 'PPET sample formula audit failed';
    END IF;

    IF EXISTS (
        SELECT 1
        FROM analysis.conflict_ppet_result AS result
        LEFT JOIN LATERAL (
            SELECT sample.ppet_seconds,sample.time_seconds,count(*) OVER () AS total
            FROM analysis.conflict_ppet_sample AS sample
            WHERE sample.ppet_analysis_run_id=result.ppet_analysis_run_id
              AND sample.source_event_id=result.source_event_id
            ORDER BY sample.ppet_seconds,sample.time_seconds,sample.frame_number
            LIMIT 1
        ) AS minimum ON true
        WHERE result.ppet_analysis_run_id=context_row.ppet_id
          AND (
              result.prediction_sample_count<>COALESCE(minimum.total,0)
              OR result.minimum_ppet_seconds IS DISTINCT FROM minimum.ppet_seconds
              OR result.minimum_ppet_time_seconds IS DISTINCT FROM minimum.time_seconds
          )
    ) THEN
        RAISE EXCEPTION 'PPET event minimum/sample-count audit failed';
    END IF;

    IF (SELECT count(*) FROM analysis.conflict_pet_result AS pet_result
        JOIN analysis.conflict_event AS event ON event.id=pet_result.source_event_id
        WHERE pet_result.pet_analysis_run_id=context_row.pet_id
          AND pet_result.geometry_valid) <> 15
       OR (SELECT count(*) FROM analysis.conflict_pet_result AS pet_result
           JOIN analysis.conflict_event AS event ON event.id=pet_result.source_event_id
           WHERE pet_result.pet_analysis_run_id=context_row.pet_id
             AND pet_result.geometry_valid AND event.qa_status='rejected') <> 2
       OR (SELECT count(*) FROM analysis.conflict_pet_result AS pet_result
           JOIN analysis.conflict_event AS event ON event.id=pet_result.source_event_id
           WHERE pet_result.pet_analysis_run_id=context_row.pet_id
             AND pet_result.geometry_valid AND event.qa_status<>'rejected') <> 13 THEN
        RAISE EXCEPTION 'dynamic geometry/rejected/effective counts differ from 15/2/13';
    END IF;
END
$$;

CREATE TEMP TABLE _effective_metric_coverage ON COMMIT DROP AS
SELECT metric.code,
       count(*)::integer AS effective_event_total,
       count(value.value)::integer AS effective_value_total
FROM _ssms_metric_version AS metric
CROSS JOIN _ssms_context AS context
JOIN analysis.conflict_pet_result AS pet_result
  ON pet_result.pet_analysis_run_id=context.pet_id
JOIN analysis.conflict_event AS event
  ON event.id=pet_result.source_event_id
CROSS JOIN LATERAL (
    SELECT stored.value
    FROM analysis.conflict_metric_value AS stored
    WHERE stored.event_id=event.id
      AND stored.metric_version_id=metric.metric_version_id
    LIMIT 1
) AS value
WHERE pet_result.geometry_valid AND event.qa_status<>'rejected'
GROUP BY metric.code;

DO $$
BEGIN
    IF EXISTS (
        SELECT 1 FROM _effective_metric_coverage
        WHERE effective_event_total<>13
           OR effective_value_total<>CASE WHEN code='MDRAC' THEN 11 ELSE 13 END
    ) OR (SELECT count(*) FROM _effective_metric_coverage)<>6 THEN
        RAISE EXCEPTION 'effective generic metric coverage mismatch';
    END IF;
    IF (SELECT count(pet_result.pet_seconds)
        FROM _ssms_context AS context
        JOIN analysis.conflict_pet_result AS pet_result
          ON pet_result.pet_analysis_run_id=context.pet_id
        JOIN analysis.conflict_event AS event ON event.id=pet_result.source_event_id
        WHERE pet_result.geometry_valid AND event.qa_status<>'rejected')<>13 THEN
        RAISE EXCEPTION 'effective PET coverage is not 13';
    END IF;
    IF (SELECT count(ppet_result.minimum_ppet_seconds)
        FROM _ssms_context AS context
        JOIN analysis.conflict_ppet_result AS ppet_result
          ON ppet_result.ppet_analysis_run_id=context.ppet_id
        JOIN analysis.conflict_event AS event ON event.id=ppet_result.source_event_id
        WHERE ppet_result.geometry_valid AND event.qa_status<>'rejected')<>9 THEN
        RAISE EXCEPTION 'effective PPET coverage is not 9';
    END IF;
END
$$;

SELECT conflict_id,conflict_version,ttc_id,ttc_version,pet_id,ppet_id,
       sgap_id,tgap_id,drac_id,mdrac_id,br_id
FROM _ssms_context;

SELECT metric.code,
       count(DISTINCT value.event_id)::integer AS event_total,
       count(sample.*)::integer AS sample_total
FROM _ssms_metric_version AS metric
CROSS JOIN _ssms_context AS context
JOIN analysis.conflict_event AS event
  ON event.conflict_analysis_run_id=context.conflict_id
LEFT JOIN analysis.conflict_metric_value AS value
  ON value.event_id=event.id AND value.metric_version_id=metric.metric_version_id
LEFT JOIN analysis.conflict_metric_sample AS sample
  ON sample.event_id=event.id AND sample.metric_version_id=metric.metric_version_id
GROUP BY metric.code
ORDER BY metric.code;

SELECT * FROM _effective_metric_coverage ORDER BY code;

SELECT count(*)::integer AS candidate_total,
       count(*) FILTER (WHERE pet_result.geometry_valid)::integer
           AS geometry_valid_total,
       count(*) FILTER (
           WHERE pet_result.geometry_valid AND event.qa_status='rejected'
       )::integer AS rejected_valid_total,
       count(*) FILTER (
           WHERE pet_result.geometry_valid AND event.qa_status<>'rejected'
       )::integer AS effective_total,
       count(pet_result.pet_seconds) FILTER (
           WHERE pet_result.geometry_valid AND event.qa_status<>'rejected'
       )::integer AS effective_pet_total,
       count(ppet_result.minimum_ppet_seconds) FILTER (
           WHERE pet_result.geometry_valid AND event.qa_status<>'rejected'
       )::integer AS effective_ppet_total
FROM _ssms_context AS context
JOIN analysis.conflict_pet_result AS pet_result
  ON pet_result.pet_analysis_run_id=context.pet_id
JOIN analysis.conflict_ppet_result AS ppet_result
  ON ppet_result.ppet_analysis_run_id=context.ppet_id
 AND ppet_result.source_event_id=pet_result.source_event_id
JOIN analysis.conflict_event AS event ON event.id=pet_result.source_event_id;

ROLLBACK;
