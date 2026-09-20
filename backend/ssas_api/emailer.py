from __future__ import annotations

import asyncio
import logging
import smtplib
import ssl
from email.message import EmailMessage

from .config import Settings


LOGGER = logging.getLogger("ssas.email")


class MailUnavailable(RuntimeError):
    pass


def _send_smtp(settings: Settings, recipient: str, code: str) -> None:
    if not settings.smtp_host or not settings.smtp_from:
        raise MailUnavailable("SMTP is not configured")

    message = EmailMessage()
    message["Subject"] = "AI-SSAS 電子郵件驗證碼"
    message["From"] = settings.smtp_from
    message["To"] = recipient
    message.set_content(
        "您好：\n\n"
        f"您的 AI-SSAS 驗證碼是：{code}\n\n"
        f"驗證碼將在 {settings.otp_minutes} 分鐘後失效。若不是您提出申請，請忽略此郵件。\n"
    )

    with smtplib.SMTP(settings.smtp_host, settings.smtp_port, timeout=20) as smtp:
        if settings.smtp_starttls:
            smtp.starttls(context=ssl.create_default_context())
        if settings.smtp_username:
            smtp.login(settings.smtp_username, settings.smtp_password)
        smtp.send_message(message)


async def send_verification_code(settings: Settings, recipient: str, code: str) -> None:
    if settings.mail_mode == "console":
        LOGGER.warning("Development verification code for %s: %s", recipient, code)
        return
    if settings.mail_mode != "smtp":
        raise MailUnavailable("Verification email service is not configured")
    await asyncio.to_thread(_send_smtp, settings, recipient, code)
