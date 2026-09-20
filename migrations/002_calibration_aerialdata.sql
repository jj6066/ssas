BEGIN;

ALTER TABLE core.calibration_version
    ADD COLUMN IF NOT EXISTS lt_image_x integer,
    ADD COLUMN IF NOT EXISTS lt_image_y integer,
    ADD COLUMN IF NOT EXISTS lb_image_x integer,
    ADD COLUMN IF NOT EXISTS lb_image_y integer,
    ADD COLUMN IF NOT EXISTS rt_image_x integer,
    ADD COLUMN IF NOT EXISTS rt_image_y integer,
    ADD COLUMN IF NOT EXISTS rb_image_x integer,
    ADD COLUMN IF NOT EXISTS rb_image_y integer,
    ADD COLUMN IF NOT EXISTS lte_latitude double precision,
    ADD COLUMN IF NOT EXISTS lte_longitude double precision,
    ADD COLUMN IF NOT EXISTS lbe_latitude double precision,
    ADD COLUMN IF NOT EXISTS lbe_longitude double precision,
    ADD COLUMN IF NOT EXISTS rte_latitude double precision,
    ADD COLUMN IF NOT EXISTS rte_longitude double precision,
    ADD COLUMN IF NOT EXISTS rbe_latitude double precision,
    ADD COLUMN IF NOT EXISTS rbe_longitude double precision;

DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM pg_constraint
        WHERE conrelid = 'core.calibration_version'::regclass
          AND contype = 'c'
          AND pg_get_constraintdef(oid) LIKE '%lt_image_x%'
          AND pg_get_constraintdef(oid) LIKE '%rb_image_y%'
    ) THEN
        ALTER TABLE core.calibration_version
            ADD CONSTRAINT calibration_image_points_nonnegative_ck CHECK (
                (lt_image_x IS NULL OR lt_image_x >= 0) AND
                (lt_image_y IS NULL OR lt_image_y >= 0) AND
                (lb_image_x IS NULL OR lb_image_x >= 0) AND
                (lb_image_y IS NULL OR lb_image_y >= 0) AND
                (rt_image_x IS NULL OR rt_image_x >= 0) AND
                (rt_image_y IS NULL OR rt_image_y >= 0) AND
                (rb_image_x IS NULL OR rb_image_x >= 0) AND
                (rb_image_y IS NULL OR rb_image_y >= 0)
            );
    END IF;
    IF NOT EXISTS (
        SELECT 1 FROM pg_constraint
        WHERE conrelid = 'core.calibration_version'::regclass
          AND contype = 'c'
          AND pg_get_constraintdef(oid) LIKE '%lte_latitude%'
          AND pg_get_constraintdef(oid) LIKE '%rbe_longitude%'
    ) THEN
        ALTER TABLE core.calibration_version
            ADD CONSTRAINT calibration_earth_points_range_ck CHECK (
                (lte_latitude IS NULL OR lte_latitude BETWEEN -90 AND 90) AND
                (lte_longitude IS NULL OR lte_longitude BETWEEN -180 AND 180) AND
                (lbe_latitude IS NULL OR lbe_latitude BETWEEN -90 AND 90) AND
                (lbe_longitude IS NULL OR lbe_longitude BETWEEN -180 AND 180) AND
                (rte_latitude IS NULL OR rte_latitude BETWEEN -90 AND 90) AND
                (rte_longitude IS NULL OR rte_longitude BETWEEN -180 AND 180) AND
                (rbe_latitude IS NULL OR rbe_latitude BETWEEN -90 AND 90) AND
                (rbe_longitude IS NULL OR rbe_longitude BETWEEN -180 AND 180)
            );
    END IF;
END;
$$;

CREATE TABLE IF NOT EXISTS core.aerialdata_dataset (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    calibration_id uuid NOT NULL UNIQUE REFERENCES core.calibration_version(id) ON DELETE CASCADE,
    status text NOT NULL DEFAULT 'draft' CHECK (status IN ('draft', 'importing', 'ready', 'failed', 'superseded')),
    row_count bigint NOT NULL DEFAULT 0 CHECK (row_count >= 0),
    image_x_min integer,
    image_x_max integer,
    image_y_min integer,
    image_y_max integer,
    aerial_x_min integer,
    aerial_x_max integer,
    aerial_y_min integer,
    aerial_y_max integer,
    latitude_min double precision,
    latitude_max double precision,
    longitude_min double precision,
    longitude_max double precision,
    checksum_sha256 text,
    source_artifact_id uuid REFERENCES storage.artifact(id),
    metadata jsonb NOT NULL DEFAULT '{}'::jsonb,
    imported_at timestamptz,
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now(),
    CHECK (image_x_min IS NULL OR image_x_max IS NULL OR image_x_max >= image_x_min),
    CHECK (image_y_min IS NULL OR image_y_max IS NULL OR image_y_max >= image_y_min),
    CHECK (aerial_x_min IS NULL OR aerial_x_max IS NULL OR aerial_x_max >= aerial_x_min),
    CHECK (aerial_y_min IS NULL OR aerial_y_max IS NULL OR aerial_y_max >= aerial_y_min),
    CHECK (latitude_min IS NULL OR latitude_min BETWEEN -90 AND 90),
    CHECK (latitude_max IS NULL OR latitude_max BETWEEN -90 AND 90),
    CHECK (longitude_min IS NULL OR longitude_min BETWEEN -180 AND 180),
    CHECK (longitude_max IS NULL OR longitude_max BETWEEN -180 AND 180)
);

CREATE TABLE IF NOT EXISTS core.aerialdata (
    dataset_id uuid NOT NULL REFERENCES core.aerialdata_dataset(id) ON DELETE CASCADE,
    x integer NOT NULL,
    y integer NOT NULL,
    latitude double precision NOT NULL CHECK (latitude BETWEEN -90 AND 90),
    longitude double precision NOT NULL CHECK (longitude BETWEEN -180 AND 180),
    image_x integer NOT NULL CHECK (image_x >= 0),
    image_y integer NOT NULL CHECK (image_y >= 0),
    PRIMARY KEY (dataset_id, image_x, image_y)
);

CREATE INDEX IF NOT EXISTS aerialdata_dataset_aerial_xy_idx
    ON core.aerialdata (dataset_id, x, y);
CREATE INDEX IF NOT EXISTS aerialdata_dataset_lat_lon_idx
    ON core.aerialdata (dataset_id, latitude, longitude);
CREATE INDEX IF NOT EXISTS aerialdata_geographic_gix
    ON core.aerialdata USING gist (
        ST_SetSRID(ST_MakePoint(longitude, latitude), 4326)
    );

CREATE OR REPLACE FUNCTION core.enforce_ready_calibration()
RETURNS trigger
LANGUAGE plpgsql
AS $$
DECLARE
    dataset_uuid uuid;
BEGIN
    IF NEW.status NOT IN ('approved', 'active') THEN
        RETURN NEW;
    END IF;

    IF NEW.lt_image_x IS NULL OR NEW.lt_image_y IS NULL OR
       NEW.lb_image_x IS NULL OR NEW.lb_image_y IS NULL OR
       NEW.rt_image_x IS NULL OR NEW.rt_image_y IS NULL OR
       NEW.rb_image_x IS NULL OR NEW.rb_image_y IS NULL OR
       NEW.lte_latitude IS NULL OR NEW.lte_longitude IS NULL OR
       NEW.lbe_latitude IS NULL OR NEW.lbe_longitude IS NULL OR
       NEW.rte_latitude IS NULL OR NEW.rte_longitude IS NULL OR
       NEW.rbe_latitude IS NULL OR NEW.rbe_longitude IS NULL THEN
        RAISE EXCEPTION 'approved/active calibration % requires LT/LB/RT/RB and LTE/LBE/RTE/RBE', NEW.id;
    END IF;

    SELECT id INTO dataset_uuid
    FROM core.aerialdata_dataset
    WHERE calibration_id = NEW.id AND status = 'ready';

    IF dataset_uuid IS NULL OR NOT EXISTS (
        SELECT 1 FROM core.aerialdata WHERE dataset_id = dataset_uuid
    ) THEN
        RAISE EXCEPTION 'approved/active calibration % requires one ready, non-empty aerialdata dataset', NEW.id;
    END IF;

    RETURN NEW;
END;
$$;

DROP TRIGGER IF EXISTS calibration_ready_dataset_ck ON core.calibration_version;
CREATE CONSTRAINT TRIGGER calibration_ready_dataset_ck
AFTER INSERT OR UPDATE OF status, lt_image_x, lt_image_y, lb_image_x, lb_image_y,
    rt_image_x, rt_image_y, rb_image_x, rb_image_y,
    lte_latitude, lte_longitude, lbe_latitude, lbe_longitude,
    rte_latitude, rte_longitude, rbe_latitude, rbe_longitude
ON core.calibration_version
DEFERRABLE INITIALLY DEFERRED
FOR EACH ROW EXECUTE FUNCTION core.enforce_ready_calibration();

COMMIT;
