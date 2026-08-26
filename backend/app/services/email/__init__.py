"""Email backend selection and the transactional message templates."""

from __future__ import annotations

from functools import lru_cache
from urllib.parse import quote

import structlog

from app.core.config import settings
from app.services.email.backends import (
    BrevoEmailSender,
    ConsoleEmailSender,
    NullEmailSender,
    ResendEmailSender,
)
from app.services.email.base import EmailMessage, EmailSender

log = structlog.get_logger(__name__)

__all__ = [
    "EmailMessage",
    "EmailSender",
    "get_email_sender",
    "invite_link",
    "reset_link",
    "send_email",
]


@lru_cache
def get_email_sender() -> EmailSender:
    backend = settings.email_backend
    if backend == "resend":
        if not settings.resend_api_key:
            raise RuntimeError("EMAIL_BACKEND=resend requires RESEND_API_KEY to be set.")
        return ResendEmailSender(settings.resend_api_key)
    if backend == "brevo":
        if not settings.brevo_api_key:
            raise RuntimeError("EMAIL_BACKEND=brevo requires BREVO_API_KEY to be set.")
        return BrevoEmailSender(settings.brevo_api_key)
    if settings.is_production:
        # Console mode in production would print reset links into the server log
        # and tell the user to check an inbox nothing was sent to. Rather than
        # refuse to boot over it, degrade to a sender that drops the message
        # loudly; the endpoints that need delivery check `email_configured` and
        # say so plainly instead of pretending.
        return NullEmailSender()
    return ConsoleEmailSender()


async def send_email(message: EmailMessage) -> bool:
    return await get_email_sender().send(message)


# ---------------------------------------------------------------------------
# Templates. Plain text plus a minimal HTML part - deliberately dependency-free
# (no Jinja) while there are only three messages.
# ---------------------------------------------------------------------------
def _link(path: str, token: str) -> str:
    return f"{settings.frontend_url}{path}?token={quote(token)}"


def invite_link(token: str) -> str:
    """The invitation URL on its own. See :func:`reset_link` for why it exists."""
    return _link("/accept-invite", token)


def reset_link(token: str) -> str:
    """The reset URL on its own, built exactly as the email builds it.

    Exists so the development-only branch in ``/auth/forgot-password`` cannot
    drift from the link that is actually mailed: one formatter, one base URL,
    one place to change when either moves.
    """
    return _link("/reset-password", token)


# Email clients strip <style> blocks, so everything has to be inline. Pulling
# the declarations out as constants keeps the markup itself readable.
_BODY_STYLE = (
    "font-family:system-ui,-apple-system,Segoe UI,sans-serif;"
    "max-width:520px;margin:0 auto;color:#1f2933"
)
_BUTTON_STYLE = (
    "background:#2563eb;color:#fff;padding:10px 18px;"
    "border-radius:6px;text-decoration:none;display:inline-block"
)
_HINT_STYLE = "margin:0 0 8px;font-size:13px;color:#616e7c"
_URL_STYLE = "margin:0 0 24px;font-size:13px;word-break:break-all"
_FOOTER_STYLE = "margin:0;font-size:12px;color:#7b8794"


def _wrap_html(heading: str, paragraph: str, cta_label: str, url: str, footer: str) -> str:
    return f"""<div style="{_BODY_STYLE}">
  <h2 style="margin:0 0 16px;font-size:20px">{heading}</h2>
  <p style="margin:0 0 20px;line-height:1.6">{paragraph}</p>
  <p style="margin:0 0 24px">
    <a href="{url}" style="{_BUTTON_STYLE}">{cta_label}</a>
  </p>
  <p style="{_HINT_STYLE}">Or paste this link into your browser:</p>
  <p style="{_URL_STYLE}"><a href="{url}">{url}</a></p>
  <p style="{_FOOTER_STYLE}">{footer}</p>
</div>"""


def verification_email(*, to: str, full_name: str, token: str) -> EmailMessage:
    url = _link("/verify-email", token)
    hours = settings.email_verify_ttl_hours
    return EmailMessage(
        to=to,
        subject="Verify your email address",
        text_body=(
            f"Hi {full_name},\n\n"
            f"Confirm your email address to activate your account:\n{url}\n\n"
            f"This link expires in {hours} hours.\n"
            "If you did not create an account, you can ignore this message."
        ),
        html_body=_wrap_html(
            "Verify your email address",
            f"Hi {full_name}, confirm your address to activate your account.",
            "Verify email",
            url,
            f"This link expires in {hours} hours. "
            "If you did not create an account, you can ignore this message.",
        ),
    )


def password_reset_email(*, to: str, full_name: str, token: str) -> EmailMessage:
    url = _link("/reset-password", token)
    minutes = settings.password_reset_ttl_minutes
    return EmailMessage(
        to=to,
        subject="Reset your password",
        text_body=(
            f"Hi {full_name},\n\n"
            f"Use this link to choose a new password:\n{url}\n\n"
            f"This link expires in {minutes} minutes and can be used once.\n"
            "If you did not request a reset, no action is needed - your password "
            "has not changed."
        ),
        html_body=_wrap_html(
            "Reset your password",
            f"Hi {full_name}, use the button below to choose a new password.",
            "Reset password",
            url,
            f"This link expires in {minutes} minutes and can be used once. "
            "If you did not request a reset, your password has not changed.",
        ),
    )


def invite_email(
    *, to: str, full_name: str, token: str, organization_name: str, inviter_name: str
) -> EmailMessage:
    url = _link("/accept-invite", token)
    hours = settings.email_verify_ttl_hours
    return EmailMessage(
        to=to,
        subject=f"{inviter_name} invited you to {organization_name}",
        text_body=(
            f"Hi {full_name},\n\n"
            f"{inviter_name} invited you to join {organization_name}.\n"
            f"Set your password to get started:\n{url}\n\n"
            f"This invitation expires in {hours} hours."
        ),
        html_body=_wrap_html(
            f"Join {organization_name}",
            f"{inviter_name} invited you to join {organization_name}. "
            "Set a password to get started.",
            "Accept invitation",
            url,
            f"This invitation expires in {hours} hours.",
        ),
    )
