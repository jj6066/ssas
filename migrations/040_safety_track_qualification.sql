-- Separate traffic-counting coverage from automatic surrogate-safety eligibility.
BEGIN;

ALTER TABLE tracking.physical_track_run
    DROP CONSTRAINT IF EXISTS physical_track_run_run_id_time_basis_id_key;

CREATE INDEX IF NOT EXISTS physical_track_run_basis_version_idx
    ON tracking.physical_track_run (run_id,time_basis_id,version DESC);

DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM pg_constraint
        WHERE conname='physical_track_run_id_run_uq'
          AND conrelid='tracking.physical_track_run'::regclass
    ) THEN
        ALTER TABLE tracking.physical_track_run
            ADD CONSTRAINT physical_track_run_id_run_uq UNIQUE (id,run_id);
    END IF;
END $$;

CREATE TABLE IF NOT EXISTS tracking.safety_track_qualification (
    physical_kinematics_run_id uuid NOT NULL,
    physical_track_run_id uuid NOT NULL,
    run_id uuid NOT NULL,
    vehicle_id bigint NOT NULL,
    model_version text NOT NULL,
    nominal_class_id integer,
    safety_eligible boolean NOT NULL,
    reasons jsonb NOT NULL DEFAULT '[]'::jsonb,
    quality_flags jsonb NOT NULL DEFAULT '[]'::jsonb,
    class_distribution jsonb NOT NULL DEFAULT '[]'::jsonb,
    evidence jsonb NOT NULL DEFAULT '{}'::jsonb,
    created_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (physical_kinematics_run_id,vehicle_id),
    FOREIGN KEY (physical_kinematics_run_id,physical_track_run_id)
        REFERENCES tracking.physical_kinematics_run(id,physical_track_run_id)
        ON DELETE RESTRICT,
    FOREIGN KEY (physical_track_run_id,run_id)
        REFERENCES tracking.physical_track_run(id,run_id)
        ON DELETE RESTRICT,
    FOREIGN KEY (run_id,vehicle_id)
        REFERENCES tracking.normalized_track(run_id,vehicle_id)
        ON DELETE RESTRICT,
    CHECK (jsonb_typeof(reasons)='array'),
    CHECK (jsonb_typeof(quality_flags)='array'),
    CHECK (jsonb_typeof(class_distribution)='array'),
    CHECK (jsonb_typeof(evidence)='object'),
    CHECK (
        (safety_eligible AND jsonb_array_length(reasons)=0)
        OR
        (NOT safety_eligible AND jsonb_array_length(reasons)>0)
    )
);

CREATE INDEX IF NOT EXISTS safety_track_qualification_run_status_idx
    ON tracking.safety_track_qualification
    (run_id,physical_kinematics_run_id,safety_eligible,vehicle_id);

COMMENT ON TABLE tracking.safety_track_qualification IS
    'Automatic per-trajectory qualification for Conflict Point and surrogate-safety analysis; independent of traffic-counting road-axis coverage and manual QA.';
COMMENT ON COLUMN tracking.safety_track_qualification.safety_eligible IS
    'True only when the trajectory can enter automated safety geometry and metric calculations.';
COMMENT ON COLUMN tracking.safety_track_qualification.reasons IS
    'Machine-readable reasons that stop a trajectory before Conflict Point/TTC/PET processing.';
COMMENT ON COLUMN tracking.safety_track_qualification.class_distribution IS
    'Complete confidence-weighted detector class evidence; engineering acceptance limits are not statistical confidence intervals.';
COMMENT ON COLUMN tracking.safety_track_qualification.evidence IS
    'Observed continuity, derivative support, pose flags, residual precision, and declared model limits used by the automatic decision.';

GRANT SELECT,INSERT ON tracking.safety_track_qualification TO ssas_api;

COMMIT;
