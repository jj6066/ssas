BEGIN;
CREATE SCHEMA simulation;
CREATE TABLE simulation.runtime (
    worker_id uuid PRIMARY KEY,
    heartbeat_at timestamptz NOT NULL DEFAULT now(),
    sumo_version text NOT NULL,
    policy_hash text NOT NULL
);
CREATE TABLE simulation.source_check (
    artifact_id uuid PRIMARY KEY REFERENCES storage.artifact ON DELETE CASCADE,
    fingerprint text NOT NULL,
    report jsonb NOT NULL,
    checked_at timestamptz NOT NULL DEFAULT now()
);
CREATE TABLE simulation.experiment (
    simulation_id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    run_id uuid NOT NULL REFERENCES core.processing_run ON DELETE CASCADE,
    workspace_id uuid NOT NULL REFERENCES iam.workspace,
    actor uuid NOT NULL REFERENCES iam.app_user,
    request_key uuid NOT NULL,
    request_hash text NOT NULL,
    status text NOT NULL DEFAULT 'queued' CHECK(status IN
        ('queued','running','cancelling','failed','succeeded','cancelled')),
    phase text NOT NULL DEFAULT 'queued' CHECK(phase IN
        ('queued','validating','simulating','processing','completed','failed','cancelled')),
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now(),
    started_at timestamptz, finished_at timestamptz, heartbeat_at timestamptz,
    lease_until timestamptz, worker_id uuid,
    parameters jsonb NOT NULL,
    policy jsonb NOT NULL,
    fingerprint text NOT NULL,
    source jsonb NOT NULL,
    runtime jsonb NOT NULL DEFAULT '{}',
    progress jsonb NOT NULL DEFAULT '{}',
    counts jsonb NOT NULL,
    warnings jsonb NOT NULL DEFAULT '[]',
    error jsonb,
    scene jsonb, comparison jsonb,
    UNIQUE(actor,run_id,request_key),
    CHECK ((status='succeeded') = (scene IS NOT NULL AND comparison IS NOT NULL))
);
CREATE INDEX experiment_list ON simulation.experiment(run_id,created_at DESC,simulation_id DESC);
CREATE INDEX experiment_queue ON simulation.experiment(status,created_at);
CREATE TABLE simulation.file (
    artifact_id uuid PRIMARY KEY REFERENCES storage.artifact ON DELETE CASCADE,
    simulation_id uuid NOT NULL REFERENCES simulation.experiment ON DELETE CASCADE,
    filename text NOT NULL,
    UNIQUE(simulation_id,filename)
);
CREATE TABLE simulation.vehicle (
    simulation_id uuid NOT NULL REFERENCES simulation.experiment ON DELETE CASCADE,
    vehicle_id bigint NOT NULL,
    detail jsonb NOT NULL,
    PRIMARY KEY(simulation_id,vehicle_id)
);
CREATE FUNCTION simulation.archive_cancel() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    UPDATE simulation.experiment SET
      status=CASE WHEN status='queued' THEN 'cancelled' ELSE 'cancelling' END,
      phase=CASE WHEN status='queued' THEN 'cancelled' ELSE phase END,
      finished_at=CASE WHEN status='queued' THEN now() ELSE NULL END,updated_at=now()
    WHERE run_id IN (SELECT id FROM core.processing_run WHERE project_id=NEW.id)
      AND status IN ('queued','running');
    RETURN NEW;
END $$;
CREATE TRIGGER simulation_archive AFTER UPDATE OF status ON core.project
FOR EACH ROW WHEN (NEW.status='archived' AND OLD.status IS DISTINCT FROM NEW.status)
EXECUTE FUNCTION simulation.archive_cancel();
COMMIT;
