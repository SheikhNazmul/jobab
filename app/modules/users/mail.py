"""Password-reset email.

With SMTP configured the link is emailed; without it the link is written to
the server log only, so an operator can hand it over manually. The token is
never returned by any API response.
"""

import asyncio
import logging
import smtplib
from email.message import EmailMessage

from app.core.config import get_settings

log = logging.getLogger("app.users.mail")
settings = get_settings()


def reset_link(token: str) -> str:
    return f"{settings.base_url}/app?reset_token={token}"


def _send_sync(to_email: str, link: str) -> None:
    msg = EmailMessage()
    msg["Subject"] = f"Reset your {settings.APP_NAME} password"
    msg["From"] = settings.SMTP_FROM or settings.SMTP_USER
    msg["To"] = to_email
    msg.set_content(
        "Someone asked to reset the password for this account.\n\n"
        f"Open this link within 1 hour to choose a new password:\n{link}\n\n"
        "If this was not you, ignore this email — your password stays unchanged."
    )
    with smtplib.SMTP(settings.SMTP_HOST, settings.SMTP_PORT, timeout=20) as smtp:
        if settings.SMTP_TLS:
            smtp.starttls()
        if settings.SMTP_USER:
            smtp.login(settings.SMTP_USER, settings.SMTP_PASSWORD.get_secret_value())
        smtp.send_message(msg)


async def send_reset_email(to_email: str, token: str) -> bool:
    """True if emailed. Failures are logged, never raised to the caller, so
    the forgot-password response cannot reveal whether an account exists."""
    link = reset_link(token)
    if not settings.smtp_configured:
        log.warning("SMTP not configured; password reset link for %s: %s", to_email, link)
        return False
    try:
        await asyncio.to_thread(_send_sync, to_email, link)
        return True
    except Exception as exc:  # noqa: BLE001 - must not leak account existence
        log.warning("Password reset email failed (%s); link: %s", type(exc).__name__, link)
        return False
