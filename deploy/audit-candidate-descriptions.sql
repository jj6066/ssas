\set ON_ERROR_STOP on

CREATE TEMP TABLE _description_context AS
SELECT id AS conflict_analysis_run_id,run_id,version
FROM analysis.conflict_analysis_run
WHERE run_id=:'run_id'::uuid AND status='succeeded'
ORDER BY version DESC
LIMIT 1;

DO $$
DECLARE
    candidate_total integer;
    description_total integer;
    invalid_total integer;
BEGIN
    SELECT count(*),count(event.calculation_description)
    INTO candidate_total,description_total
    FROM analysis.conflict_event AS event
    JOIN _description_context AS context
      ON context.conflict_analysis_run_id=event.conflict_analysis_run_id;

    IF candidate_total=0 OR description_total<>candidate_total THEN
        RAISE EXCEPTION 'description coverage failed: % of %',description_total,candidate_total;
    END IF;

    SELECT count(*) INTO invalid_total
    FROM analysis.conflict_event AS event
    JOIN _description_context AS context
      ON context.conflict_analysis_run_id=event.conflict_analysis_run_id
    WHERE event.calculation_description ~ '(可能|疑似|推測)'
       OR event.calculation_description !~ 'TTC'
       OR event.calculation_description !~ 'PET'
       OR event.calculation_description !~ 'PPET'
       OR event.calculation_description !~ 'SGAP'
       OR event.calculation_description !~ 'TGAP'
       OR event.calculation_description !~ 'DRAC'
       OR event.calculation_description !~ 'MDRAC'
       OR event.calculation_description !~ 'BR'
       OR event.calculation_description !~ '本事件(不)?屬於最終有效衝突。$';
    IF invalid_total<>0 THEN
        RAISE EXCEPTION 'description content audit failed for % events',invalid_total;
    END IF;
END $$;

SELECT context.conflict_analysis_run_id,
       context.version AS conflict_version,
       count(*)::integer AS candidate_total,
       count(event.calculation_description)::integer AS description_total,
       min(length(event.calculation_description)) AS minimum_characters,
       max(length(event.calculation_description)) AS maximum_characters
FROM _description_context AS context
JOIN analysis.conflict_event AS event
  ON event.conflict_analysis_run_id=context.conflict_analysis_run_id
GROUP BY context.conflict_analysis_run_id,context.version;

SELECT event.id,event.calculation_description
FROM _description_context AS context
JOIN analysis.conflict_event AS event
  ON event.conflict_analysis_run_id=context.conflict_analysis_run_id
WHERE event.id='df876a52-2b20-4f8d-bb4d-53b275dbbc8a'::uuid;
