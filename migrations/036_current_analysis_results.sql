-- Replace versioned calculation publications with one current result per Run.
BEGIN;

-- Break historical self-links before pruning.  Formula definitions in
-- analysis.metric_version remain a registry; calculated rows do not.
UPDATE analysis.ttc_analysis_run SET supersedes_id=NULL WHERE supersedes_id IS NOT NULL;
UPDATE analysis.conflict_analysis_run SET supersedes_id=NULL WHERE supersedes_id IS NOT NULL;

-- Remove manual-review rows that point at conflict events which are about to
-- be removed.  Audit events remain as the append-only system activity log.
WITH ranked AS (
    SELECT id, row_number() OVER (
        PARTITION BY run_id
        ORDER BY (status='succeeded') DESC, version DESC, finished_at DESC NULLS LAST, id DESC
    ) AS position
    FROM analysis.conflict_analysis_run
), removed_events AS (
    SELECT event.id
    FROM analysis.conflict_event AS event
    JOIN ranked ON ranked.id=event.conflict_analysis_run_id
    WHERE ranked.position > 1
)
DELETE FROM review.review_task AS task
USING removed_events
WHERE task.object_type='conflict' AND task.object_id=removed_events.id;

WITH ranked AS (
    SELECT id, row_number() OVER (
        PARTITION BY run_id
        ORDER BY (status='succeeded') DESC, version DESC, finished_at DESC NULLS LAST, id DESC
    ) AS position
    FROM analysis.conflict_analysis_run
)
DELETE FROM analysis.conflict_analysis_run AS result
USING ranked
WHERE result.id=ranked.id AND ranked.position > 1;

-- Child result tables referring to removed conflicts are deleted by their
-- existing cascading foreign keys.  Prune any remaining standalone history.
WITH ranked AS (
    SELECT id, row_number() OVER (
        PARTITION BY run_id
        ORDER BY (status='succeeded') DESC, version DESC, finished_at DESC NULLS LAST, id DESC
    ) AS position
    FROM analysis.ttc_analysis_run
)
DELETE FROM analysis.ttc_analysis_run AS result
USING ranked
WHERE result.id=ranked.id AND ranked.position > 1;

DO $$
DECLARE
    table_name text;
BEGIN
    FOREACH table_name IN ARRAY ARRAY[
        'pet_analysis_run','ppet_analysis_run','sgap_analysis_run',
        'tgap_analysis_run','drac_analysis_run','mdrac_analysis_run','br_analysis_run'
    ] LOOP
        EXECUTE format(
            'WITH ranked AS ('
            ' SELECT id,row_number() OVER ('
            '  PARTITION BY run_id ORDER BY (status=''succeeded'') DESC,'
            '  version DESC,finished_at DESC NULLS LAST,id DESC) AS position'
            ' FROM analysis.%I)'
            ' DELETE FROM analysis.%I AS result USING ranked'
            ' WHERE result.id=ranked.id AND ranked.position>1',
            table_name, table_name
        );
    END LOOP;
END $$;

-- On each retained event keep one calculated value/sample series per metric.
WITH ranked AS (
    SELECT value.ctid,
           row_number() OVER (
               PARTITION BY value.event_id,definition.code,value.aggregation
               ORDER BY version.effective_from DESC,version.id DESC
           ) AS position
    FROM analysis.conflict_metric_value AS value
    JOIN analysis.metric_version AS version ON version.id=value.metric_version_id
    JOIN analysis.metric_definition AS definition ON definition.id=version.metric_definition_id
)
DELETE FROM analysis.conflict_metric_value AS value
USING ranked
WHERE value.ctid=ranked.ctid AND ranked.position>1;

WITH ranked AS (
    SELECT sample.ctid,
           row_number() OVER (
               PARTITION BY sample.event_id,definition.code,sample.frame_number
               ORDER BY version.effective_from DESC,version.id DESC
           ) AS position
    FROM analysis.conflict_metric_sample AS sample
    JOIN analysis.metric_version AS version ON version.id=sample.metric_version_id
    JOIN analysis.metric_definition AS definition ON definition.id=version.metric_definition_id
)
DELETE FROM analysis.conflict_metric_sample AS sample
USING ranked
WHERE sample.ctid=ranked.ctid AND ranked.position>1;

UPDATE analysis.ttc_analysis_run
SET version=1,supersedes_id=NULL,
    summary=(summary - 'supersedes_id') || '{"version":1}'::jsonb;
UPDATE analysis.conflict_analysis_run
SET version=1,supersedes_id=NULL,
    parameters=parameters - 'supersedes_conflict_analysis_run_id',
    summary=(summary - 'supersedes_id' - 'supersedes_conflict_analysis_run_id')
            || '{"version":1}'::jsonb;
UPDATE analysis.conflict_event
SET metadata=metadata - 'supersedes_event_id'
WHERE metadata ? 'supersedes_event_id';
UPDATE analysis.pet_analysis_run
SET version=1,summary=summary || '{"version":1}'::jsonb;
UPDATE analysis.ppet_analysis_run
SET version=1,summary=summary || '{"version":1}'::jsonb;
UPDATE analysis.sgap_analysis_run
SET version=1,summary=summary || '{"version":1}'::jsonb;
UPDATE analysis.tgap_analysis_run
SET version=1,summary=summary || '{"version":1}'::jsonb;
UPDATE analysis.drac_analysis_run
SET version=1,summary=summary || '{"version":1}'::jsonb;
UPDATE analysis.mdrac_analysis_run
SET version=1,summary=summary || '{"version":1}'::jsonb;
UPDATE analysis.br_analysis_run
SET version=1,summary=summary || '{"version":1}'::jsonb;

WITH ranked AS (
    SELECT id, row_number() OVER (
        PARTITION BY run_id
        ORDER BY (status='succeeded') DESC, version DESC, finished_at DESC NULLS LAST, id DESC
    ) AS position
    FROM analysis.traffic_analysis_run
)
DELETE FROM analysis.traffic_analysis_run AS result
USING ranked
WHERE result.id=ranked.id AND ranked.position>1;
UPDATE analysis.traffic_analysis_run SET version=1;

CREATE UNIQUE INDEX IF NOT EXISTS ttc_analysis_run_one_current_uq
    ON analysis.ttc_analysis_run(run_id);
CREATE UNIQUE INDEX IF NOT EXISTS conflict_analysis_run_one_current_uq
    ON analysis.conflict_analysis_run(run_id);
CREATE UNIQUE INDEX IF NOT EXISTS pet_analysis_run_one_current_uq
    ON analysis.pet_analysis_run(run_id);
CREATE UNIQUE INDEX IF NOT EXISTS ppet_analysis_run_one_current_uq
    ON analysis.ppet_analysis_run(run_id);
CREATE UNIQUE INDEX IF NOT EXISTS sgap_analysis_run_one_current_uq
    ON analysis.sgap_analysis_run(run_id);
CREATE UNIQUE INDEX IF NOT EXISTS tgap_analysis_run_one_current_uq
    ON analysis.tgap_analysis_run(run_id);
CREATE UNIQUE INDEX IF NOT EXISTS drac_analysis_run_one_current_uq
    ON analysis.drac_analysis_run(run_id);
CREATE UNIQUE INDEX IF NOT EXISTS mdrac_analysis_run_one_current_uq
    ON analysis.mdrac_analysis_run(run_id);
CREATE UNIQUE INDEX IF NOT EXISTS br_analysis_run_one_current_uq
    ON analysis.br_analysis_run(run_id);
CREATE UNIQUE INDEX IF NOT EXISTS traffic_analysis_run_one_current_uq
    ON analysis.traffic_analysis_run(run_id);

CREATE OR REPLACE FUNCTION analysis.replace_current_ttc_result()
RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    DELETE FROM review.review_task AS task
    USING analysis.conflict_event AS event
    WHERE task.object_type='conflict' AND task.object_id=event.id
      AND event.run_id=NEW.run_id;
    UPDATE analysis.conflict_analysis_run SET supersedes_id=NULL WHERE run_id=NEW.run_id;
    DELETE FROM analysis.conflict_analysis_run WHERE run_id=NEW.run_id;
    UPDATE analysis.ttc_analysis_run SET supersedes_id=NULL WHERE run_id=NEW.run_id;
    DELETE FROM analysis.ttc_analysis_run WHERE run_id=NEW.run_id;
    NEW.version := 1;
    NEW.supersedes_id := NULL;
    RETURN NEW;
END;
$$;

CREATE OR REPLACE FUNCTION analysis.replace_current_conflict_result()
RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    DELETE FROM review.review_task AS task
    USING analysis.conflict_event AS event
    WHERE task.object_type='conflict' AND task.object_id=event.id
      AND event.run_id=NEW.run_id;
    UPDATE analysis.conflict_analysis_run SET supersedes_id=NULL WHERE run_id=NEW.run_id;
    DELETE FROM analysis.conflict_analysis_run WHERE run_id=NEW.run_id;
    NEW.version := 1;
    NEW.supersedes_id := NULL;
    RETURN NEW;
END;
$$;

CREATE OR REPLACE FUNCTION analysis.replace_current_metric_result()
RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE
    metric_code text;
BEGIN
    FOREACH metric_code IN ARRAY TG_ARGV LOOP
        DELETE FROM analysis.conflict_metric_sample AS sample
        USING analysis.conflict_event AS event,
              analysis.metric_version AS version,
              analysis.metric_definition AS definition
        WHERE sample.event_id=event.id
          AND sample.metric_version_id=version.id
          AND version.metric_definition_id=definition.id
          AND event.run_id=NEW.run_id AND definition.code=metric_code;
        DELETE FROM analysis.conflict_metric_value AS value
        USING analysis.conflict_event AS event,
              analysis.metric_version AS version,
              analysis.metric_definition AS definition
        WHERE value.event_id=event.id
          AND value.metric_version_id=version.id
          AND version.metric_definition_id=definition.id
          AND event.run_id=NEW.run_id AND definition.code=metric_code;
    END LOOP;
    EXECUTE format('DELETE FROM analysis.%I WHERE run_id=$1', TG_TABLE_NAME)
        USING NEW.run_id;
    NEW.version := 1;
    RETURN NEW;
END;
$$;

CREATE TRIGGER ttc_analysis_run_replace_current
BEFORE INSERT ON analysis.ttc_analysis_run
FOR EACH ROW EXECUTE FUNCTION analysis.replace_current_ttc_result();
CREATE TRIGGER conflict_analysis_run_replace_current
BEFORE INSERT ON analysis.conflict_analysis_run
FOR EACH ROW EXECUTE FUNCTION analysis.replace_current_conflict_result();
CREATE TRIGGER pet_analysis_run_replace_current
BEFORE INSERT ON analysis.pet_analysis_run
FOR EACH ROW EXECUTE FUNCTION analysis.replace_current_metric_result('PET','PPET');
CREATE TRIGGER ppet_analysis_run_replace_current
BEFORE INSERT ON analysis.ppet_analysis_run
FOR EACH ROW EXECUTE FUNCTION analysis.replace_current_metric_result('PPET');
CREATE TRIGGER sgap_analysis_run_replace_current
BEFORE INSERT ON analysis.sgap_analysis_run
FOR EACH ROW EXECUTE FUNCTION analysis.replace_current_metric_result('SGAP','TGAP','DRAC','MDRAC');
CREATE TRIGGER tgap_analysis_run_replace_current
BEFORE INSERT ON analysis.tgap_analysis_run
FOR EACH ROW EXECUTE FUNCTION analysis.replace_current_metric_result('TGAP');
CREATE TRIGGER drac_analysis_run_replace_current
BEFORE INSERT ON analysis.drac_analysis_run
FOR EACH ROW EXECUTE FUNCTION analysis.replace_current_metric_result('DRAC','MDRAC');
CREATE TRIGGER mdrac_analysis_run_replace_current
BEFORE INSERT ON analysis.mdrac_analysis_run
FOR EACH ROW EXECUTE FUNCTION analysis.replace_current_metric_result('MDRAC');
CREATE TRIGGER br_analysis_run_replace_current
BEFORE INSERT ON analysis.br_analysis_run
FOR EACH ROW EXECUTE FUNCTION analysis.replace_current_metric_result('BR');

COMMENT ON FUNCTION analysis.replace_current_ttc_result() IS
    'Enforces one directly replaceable current safety result per Processing Run.';

COMMIT;
