BEGIN;

CREATE TABLE iam.email_verification_code (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id uuid NOT NULL REFERENCES iam.app_user(id) ON DELETE CASCADE,
    sent_to text NOT NULL,
    code_digest bytea NOT NULL,
    attempts integer NOT NULL DEFAULT 0 CHECK (attempts BETWEEN 0 AND 10),
    expires_at timestamptz NOT NULL,
    consumed_at timestamptz,
    created_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX email_verification_user_created_idx
    ON iam.email_verification_code (user_id, created_at DESC);
CREATE INDEX email_verification_expiry_idx
    ON iam.email_verification_code (expires_at) WHERE consumed_at IS NULL;

CREATE TABLE iam.auth_session (
    jti uuid PRIMARY KEY,
    user_id uuid NOT NULL REFERENCES iam.app_user(id) ON DELETE CASCADE,
    issued_at timestamptz NOT NULL DEFAULT now(),
    expires_at timestamptz NOT NULL,
    revoked_at timestamptz,
    ip_address inet,
    user_agent text
);
CREATE INDEX auth_session_user_active_idx
    ON iam.auth_session (user_id, expires_at DESC) WHERE revoked_at IS NULL;

CREATE TABLE iam.oauth_state (
    state_digest bytea PRIMARY KEY,
    provider text NOT NULL CHECK (provider IN ('google', 'github')),
    code_verifier text NOT NULL,
    return_to text NOT NULL DEFAULT '/',
    expires_at timestamptz NOT NULL,
    consumed_at timestamptz,
    created_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX oauth_state_expiry_idx
    ON iam.oauth_state (expires_at) WHERE consumed_at IS NULL;

CREATE TABLE iam.login_attempt (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    email text NOT NULL,
    ip_address inet,
    successful boolean NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX login_attempt_email_time_idx ON iam.login_attempt (lower(email), created_at DESC);
CREATE INDEX login_attempt_ip_time_idx ON iam.login_attempt (ip_address, created_at DESC);

COMMIT;
