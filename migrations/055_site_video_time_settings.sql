BEGIN;
CREATE TABLE IF NOT EXISTS core.user_site_video_time_settings (
    user_id uuid NOT NULL REFERENCES iam.app_user(id) ON DELETE CASCADE,
    site_id uuid NOT NULL REFERENCES core.site(id) ON DELETE CASCADE,
    auto_recognize_time boolean NOT NULL,
    updated_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY(user_id,site_id)
);
-- NULL denotes a pre-existing receipt: retain its original stored policy.
ALTER TABLE core.video_intake ADD COLUMN IF NOT EXISTS auto_recognize_time boolean;
COMMIT;
