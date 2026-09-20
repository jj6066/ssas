-- Versioned road-section DRAC derived from immutable physical-bumper SGAP.
BEGIN;

CREATE TABLE IF NOT EXISTS analysis.drac_analysis_run (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    run_id uuid NOT NULL REFERENCES core.processing_run(id) ON DELETE CASCADE,
    source_conflict_analysis_run_id uuid NOT NULL
        REFERENCES analysis.conflict_analysis_run(id) ON DELETE CASCADE,
    source_sgap_analysis_run_id uuid NOT NULL
        REFERENCES analysis.sgap_analysis_run(id) ON DELETE CASCADE,
    source_ttc_analysis_run_id uuid NOT NULL
        REFERENCES analysis.ttc_analysis_run(id) ON DELETE CASCADE,
    metric_version_id uuid NOT NULL REFERENCES analysis.metric_version(id),
    version integer NOT NULL CHECK (version > 0),
    status text NOT NULL DEFAULT 'running'
        CHECK (status IN ('running', 'succeeded', 'failed')),
    method text NOT NULL,
    formula text NOT NULL,
    source_signature text NOT NULL,
    parameters jsonb NOT NULL DEFAULT '{}'::jsonb,
    summary jsonb NOT NULL DEFAULT '{}'::jsonb,
    error jsonb,
    started_at timestamptz NOT NULL DEFAULT now(),
    finished_at timestamptz,
    UNIQUE (run_id, version),
    UNIQUE (run_id, source_signature)
);

CREATE INDEX IF NOT EXISTS drac_analysis_run_latest_idx
    ON analysis.drac_analysis_run (run_id, status, version DESC);
CREATE INDEX IF NOT EXISTS drac_analysis_run_source_idx
    ON analysis.drac_analysis_run (
        source_conflict_analysis_run_id,
        source_sgap_analysis_run_id,
        source_ttc_analysis_run_id
    );

COMMENT ON TABLE analysis.drac_analysis_run IS
    'Immutable DRAC analysis version. Event maxima and samples are stored in shared conflict_metric tables.';
COMMENT ON COLUMN analysis.drac_analysis_run.source_sgap_analysis_run_id IS
    'Immutable physical-bumper SGAP version used in the DRAC denominator.';

GRANT SELECT ON analysis.drac_analysis_run TO ssas_api;

COMMIT;
