#!/usr/bin/env python3
from __future__ import annotations

import getpass
import json
import secrets
import urllib.error
import urllib.request


def main() -> None:
    password = getpass.getpass("Shared development password: ")
    if len(password) < 6:
        raise SystemExit("Password must contain at least 6 characters")

    created: list[str] = []
    for _ in range(5):
        email = f"dev-{secrets.token_hex(4)}@ai-ssas.dev"
        payload = json.dumps({"email": email, "password": password}).encode()
        request = urllib.request.Request(
            "http://127.0.0.1/api/auth/register",
            payload,
            {"Content-Type": "application/json", "Origin": "http://127.0.0.1"},
        )
        try:
            with urllib.request.urlopen(request) as response:
                if response.status != 201:
                    raise RuntimeError(f"Unexpected registration status: {response.status}")
        except urllib.error.HTTPError as error:
            raise RuntimeError(f"Registration failed with HTTP {error.code}") from error
        created.append(email)

    print("Created development accounts:")
    for email in created:
        print(email)


if __name__ == "__main__":
    main()
