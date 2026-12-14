BEGIN;

CREATE TABLE IF NOT EXISTS core.tracking_mode (
    id smallint PRIMARY KEY,
    name text NOT NULL UNIQUE CHECK (btrim(name) <> '')
);

INSERT INTO core.tracking_mode (id, name) VALUES
    (1, '低位架設相機'),
    (2, '高位架設相機')
ON CONFLICT (id) DO NOTHING;

-- An unset Site has no inferred camera position. Existing analyses are untouched.
ALTER TABLE core.site
    ADD COLUMN IF NOT EXISTS tracking_mode_id smallint REFERENCES core.tracking_mode(id);

COMMIT;
