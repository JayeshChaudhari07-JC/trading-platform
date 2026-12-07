"""Best-effort transactional email for password resets.

Email delivery is optional: when SMTP is not configured the reset token is
still created but never disclosed over HTTP (it is only returned to the caller
that generated it), and the operator can issue a link with
scripts/manage_users.py. The token is never logged.
"""
from __future__ import annotations

import logging
import smtplib
from email.message import EmailMessage

from app.config import settings

logger = logging.getLogger("nse_platform.mailer")


def email_configured() -> bool:
    return bool(settings.SMTP_HOST)


def build_reset_link(token: str) -> str:
    base = (settings.APP_BASE_URL or "").rstrip("/")
    if not base:
        # No configured public origin: the operator can still copy the path.
        return f"/reset-password?token={token}"
    return f"{base}/reset-password?token={token}"


def send_password_reset_email(to_email: str, token: str) -> bool:
    """Send the reset email. Returns False when delivery is not configured or
    fails; never raises and never logs the token."""
    if not email_configured():
        logger.warning(
            "Password reset requested but SMTP is not configured; no email sent."
        )
        return False

    message = EmailMessage()
    message["Subject"] = "Reset your JAYU Terminal password"
    message["From"] = settings.MAIL_FROM
    message["To"] = to_email
    message.set_content(
        "A password reset was requested for this address.\n\n"
        f"Open this single-use link within 30 minutes:\n{build_reset_link(token)}\n\n"
        "If you did not request this, you can ignore this message — your "
        "password has not changed.\n"
    )

    try:
        with smtplib.SMTP(settings.SMTP_HOST, settings.SMTP_PORT, timeout=10) as smtp:
            smtp.ehlo()
            if settings.SMTP_USE_TLS:
                smtp.starttls()
                smtp.ehlo()
            if settings.SMTP_USERNAME:
                smtp.login(settings.SMTP_USERNAME, settings.SMTP_PASSWORD or "")
            smtp.send_message(message)
        return True
    except Exception as exc:  # noqa: BLE001
        logger.warning("Password reset email delivery failed: %s", type(exc).__name__)
        return False
