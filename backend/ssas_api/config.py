from __future__ import annotations

import json
import os
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlparse


def _required(name: str) -> str:
    value = os.getenv(name, "").strip()
    if not value:
        raise RuntimeError(f"Missing required environment variable: {name}")
    return value


def _bool(name: str, default: bool) -> bool:
    value = os.getenv(name)
    if value is None:
        return default
    return value.lower() in {"1", "true", "yes", "on"}


def _google_maps_key() -> str:
    direct = os.getenv("SSAS_GOOGLE_MAPS_API_KEY", "").strip()
    if direct:
        return direct
    config_path = Path(os.getenv("SSAS_PMO_CONFIG", "/var/www/ssas/.env/pmo.json"))
    try:
        payload = json.loads(config_path.read_text(encoding="utf-8"))
        return str(payload.get("GOOGLE_MAPS_API_KEY", "")).strip()
    except (OSError, ValueError, TypeError):
        return ""


def _openclaw_gateway_token() -> str:
    """Read the local Gateway token without placing it in source or logs."""
    token = os.getenv("SSAS_OPENCLAW_TOKEN", "").strip()
    if token:
        return token

    default_path = Path.home() / ".openclaw" / "openclaw.json"
    config_path = Path(os.getenv("OPENCLAW_CONFIG_PATH", str(default_path))).expanduser()
    try:
        config = json.loads(config_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return ""

    gateway = config.get("gateway") if isinstance(config, dict) else None
    auth = gateway.get("auth") if isinstance(gateway, dict) else None
    token = auth.get("token") if isinstance(auth, dict) else None
    return token.strip() if isinstance(token, str) else ""


@dataclass(frozen=True)
class Settings:
    database_dsn: str
    jwt_secret: str
    otp_secret: str
    public_base_url: str
    cookie_secure: bool
    session_hours: int
    otp_minutes: int
    allow_any_otp: bool
    mail_mode: str
    smtp_host: str
    smtp_port: int
    smtp_username: str
    smtp_password: str
    smtp_from: str
    smtp_starttls: bool
    google_client_id: str
    google_client_secret: str
    github_client_id: str
    github_client_secret: str
    google_maps_api_key: str
    chat_backend_url: str
    chat_backend_model: str
    chat_backend_token: str
    chat_backend_timeout_seconds: float

    @property
    def public_origin(self) -> str:
        parsed = urlparse(self.public_base_url)
        return f"{parsed.scheme}://{parsed.netloc}"

    @classmethod
    def from_env(cls) -> "Settings":
        jwt_secret = _required("SSAS_JWT_SECRET")
        otp_secret = _required("SSAS_OTP_SECRET")
        if len(jwt_secret) < 32 or len(otp_secret) < 32:
            raise RuntimeError("SSAS_JWT_SECRET and SSAS_OTP_SECRET must each be at least 32 characters")
        return cls(
            database_dsn=_required("SSAS_DATABASE_DSN"),
            jwt_secret=jwt_secret,
            otp_secret=otp_secret,
            public_base_url=os.getenv("SSAS_PUBLIC_BASE_URL", "http://127.0.0.1").rstrip("/"),
            cookie_secure=_bool("SSAS_COOKIE_SECURE", False),
            session_hours=int(os.getenv("SSAS_SESSION_HOURS", "8")),
            otp_minutes=int(os.getenv("SSAS_OTP_MINUTES", "10")),
            allow_any_otp=_bool("SSAS_ALLOW_ANY_OTP", False),
            mail_mode=os.getenv("SSAS_MAIL_MODE", "disabled").lower(),
            smtp_host=os.getenv("SSAS_SMTP_HOST", ""),
            smtp_port=int(os.getenv("SSAS_SMTP_PORT", "587")),
            smtp_username=os.getenv("SSAS_SMTP_USERNAME", ""),
            smtp_password=os.getenv("SSAS_SMTP_PASSWORD", ""),
            smtp_from=os.getenv("SSAS_SMTP_FROM", ""),
            smtp_starttls=_bool("SSAS_SMTP_STARTTLS", True),
            google_client_id=os.getenv("SSAS_GOOGLE_CLIENT_ID", ""),
            google_client_secret=os.getenv("SSAS_GOOGLE_CLIENT_SECRET", ""),
            github_client_id=os.getenv("SSAS_GITHUB_CLIENT_ID", ""),
            github_client_secret=os.getenv("SSAS_GITHUB_CLIENT_SECRET", ""),
            google_maps_api_key=_google_maps_key(),
            chat_backend_url=os.getenv(
                "SSAS_CHAT_BACKEND_URL",
                "http://127.0.0.1:18789/v1/chat/completions",
            ).strip(),
            chat_backend_model=os.getenv(
                "SSAS_CHAT_BACKEND_MODEL", "openclaw/default"
            ).strip(),
            chat_backend_token=_openclaw_gateway_token(),
            chat_backend_timeout_seconds=float(
                os.getenv("SSAS_CHAT_BACKEND_TIMEOUT_SECONDS", "630")
            ),
        )
