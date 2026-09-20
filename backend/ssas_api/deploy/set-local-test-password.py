#!/usr/bin/env python3
from __future__ import annotations

from getpass import getpass

import psycopg

from ssas_api.config import Settings
from ssas_api.security import hash_password


LEGACY_TEST_EMAIL = "local-test@localhost.invalid"
TEST_EMAIL = "local-test@ai-ssas.dev"


def main() -> None:
    password = getpass("Local test account password: ")
    confirmation = getpass("Confirm password: ")
    if password != confirmation:
        raise SystemExit("Passwords do not match")
    if not password:
        raise SystemExit("Password cannot be empty")

    settings = Settings.from_env()
    with psycopg.connect(settings.database_dsn) as conn, conn.cursor() as cur:
        cur.execute(
            """
            UPDATE iam.app_user
            SET email = %s, password_hash = %s, status = 'active', updated_at = now()
            WHERE lower(email) IN (%s, %s)
            """,
            (TEST_EMAIL, hash_password(password), LEGACY_TEST_EMAIL, TEST_EMAIL),
        )
        if cur.rowcount != 1:
            raise SystemExit("Local test account does not exist")
    print("Local test account password updated")


if __name__ == "__main__":
    main()
