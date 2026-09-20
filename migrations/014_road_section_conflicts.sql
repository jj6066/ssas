-- Versioned road-section conflict-event analysis.
BEGIN;

CREATE TABLE IF NOT EXISTS analysis.conflict_analysis_run (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    run_id uuid NOT NULL REFERENCES core.processing_run(id) ON DELETE CASCADE,
    sumo_run_id uuid NOT NULL REFERENCES analysis.sumo_run(id) ON DELETE CASCADE,
    kinematics_run_id uuid NOT NULL REFERENCES analysis.kinematics_run(id) ON DELETE CASCADE,
    version integer NOT NULL CHECK (version > 0),
    status text NOT NULL DEFAULT 'running'
        CHECK (status IN ('running', 'succeeded', 'failed')),
    source_signature text NOT NULL,
    parameters jsonb NOT NULL DEFAULT '{}'::jsonb,
    summary jsonb NOT NULL DEFAULT '{}'::jsonb,
    error jsonb,
    started_at timestamptz NOT NULL DEFAULT now(),
    finished_at timestamptz,
    UNIQUE (run_id, version)
);

ALTER TABLE analysis.conflict_event
    ADD COLUMN IF NOT EXISTS conflict_analysis_run_id uuid
        REFERENCES analysis.conflict_analysis_run(id) ON DELETE CASCADE;

CREATE INDEX IF NOT EXISTS conflict_analysis_run_latest_idx
    ON analysis.conflict_analysis_run (run_id, status, version DESC);
CREATE INDEX IF NOT EXISTS conflict_event_analysis_run_time_idx
    ON analysis.conflict_event (conflict_analysis_run_id, critical_time_seconds);
CREATE INDEX IF NOT EXISTS conflict_participant_vehicle_idx
    ON analysis.conflict_participant (run_id, vehicle_id, event_id);

COMMENT ON TABLE analysis.conflict_analysis_run IS
    'Immutable, versioned aggregation of per-frame safety samples into conflict events.';
COMMENT ON COLUMN analysis.conflict_event.conflict_analysis_run_id IS
    'Owning versioned conflict analysis; nullable only for legacy events created before migration 014.';

GRANT SELECT ON
    analysis.conflict_analysis_run,
    analysis.conflict_event,
    analysis.conflict_participant,
    analysis.conflict_metric_value,
    analysis.conflict_metric_sample,
    analysis.metric_definition,
    analysis.metric_version
TO ssas_api;

COMMIT;
