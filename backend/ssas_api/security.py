from __future__ import annotations

import base64
import hashlib
import hmac
import secrets
from datetime import datetime, timedelta, timezone
from uuid import UUID, uuid4

import jwt
from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError, VerifyMismatchError


PASSWORD_HASHER = PasswordHasher(time_cost=3, memory_cost=65536, parallelism=4)
DUMMY_PASSWORD_HASH = PASSWORD_HASHER.hash("not-a-real-ssas-password")


def hash_password(password: str) -> str:
    return PASSWORD_HASHER.hash(password)


def verify_password(password_hash: str | None, password: str) -> bool:
    candidate = password_hash or DUMMY_PASSWORD_HASH
    try:
        return PASSWORD_HASHER.verify(candidate, password) and password_hash is not None
    except (VerifyMismatchError, VerificationError, InvalidHashError):
        return False


def generate_otp() -> str:
    return f"{secrets.randbelow(1_000_000):06d}"


def digest_secret(secret: str, *parts: str) -> bytes:
    message = "\x1f".join(parts).encode("utf-8")
    return hmac.new(secret.encode("utf-8"), message, hashlib.sha256).digest()


def generate_pkce() -> tuple[str, str]:
    verifier = secrets.token_urlsafe(64)
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
    return verifier, challenge


def create_session_token(secret: str, user_id: UUID, hours: int) -> tuple[str, UUID, datetime]:
    now = datetime.now(timezone.utc)
    expires_at = now + timedelta(hours=hours)
    jti = uuid4()
    token = jwt.encode(
        {
            "sub": str(user_id),
            "jti": str(jti),
            "iat": now,
            "exp": expires_at,
            "iss": "ai-ssas",
            "aud": "ai-ssas-web",
        },
        secret,
        algorithm="HS256",
    )
    return token, jti, expires_at


def decode_session_token(secret: str, token: str) -> dict:
    return jwt.decode(token, secret, algorithms=["HS256"], issuer="ai-ssas", audience="ai-ssas-web")
