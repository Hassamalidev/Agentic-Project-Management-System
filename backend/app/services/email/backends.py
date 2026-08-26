"""Concrete email backends: console (dev), Resend, Brevo."""

from __future__ import annotations

import httpx
import structlog

from app.core.config import settings
from app.services.email.base import EmailMessage

log = structlog.get_logger(__name__)

_TIMEOUT = httpx.Timeout(10.0, connect=5.0)


class ConsoleEmailSender:
    """Development backend: writes the message to the log instead of sending it.

    Verification and reset links are printed in full so the whole auth flow is
    testable with no provider account and no API key.
    """

    async def send(self, message: EmailMessage) -> bool:
        log.info(
            "email_not_sent_console_backend",
            to=message.to,
            subject=message.subject,
            body=message.text_body,
        )
        return True


class NullEmailSender:
    """Production with no provider configured: nothing is sent, and it says so.

    This exists so the application can be deployed with a database URL and
    nothing else. The alternative was refusing to boot, which turned "I have not
    set up a mail provider yet" into "the site is down".

    What it must never become is a quiet drain. Every dropped message is logged
    at WARNING with its recipient and subject, and the endpoints that depend on
    delivery check :attr:`Settings.email_configured` and tell the caller the
    truth rather than claiming an email is on its way.
    """

    async def send(self, message: EmailMessage) -> bool:
        log.warning(
            "email_dropped_no_provider_configured",
            to=message.to,
            subject=message.subject,
            hint="Set EMAIL_BACKEND with RESEND_API_KEY or BREVO_API_KEY to deliver this.",
        )
        return False


class ResendEmailSender:
    """https://resend.com - free tier: 3,000/month, 100/day, verified domain."""

    ENDPOINT = "https://api.resend.com/emails"

    def __init__(self, api_key: str) -> None:
        self._api_key = api_key

    async def send(self, message: EmailMessage) -> bool:
        payload: dict[str, object] = {
            "from": f"{settings.email_from_name} <{settings.email_from}>",
            "to": [message.to],
            "subject": message.subject,
            "text": message.text_body,
        }
        if message.html_body:
            payload["html"] = message.html_body
        if message.reply_to:
            payload["reply_to"] = message.reply_to

        return await _post_json(
            self.ENDPOINT,
            payload,
            headers={"Authorization": f"Bearer {self._api_key}"},
            provider="resend",
            to=message.to,
        )


class BrevoEmailSender:
    """https://brevo.com - free tier: 300/day, no domain verification to start."""

    ENDPOINT = "https://api.brevo.com/v3/smtp/email"

    def __init__(self, api_key: str) -> None:
        self._api_key = api_key

    async def send(self, message: EmailMessage) -> bool:
        payload: dict[str, object] = {
            "sender": {"email": settings.email_from, "name": settings.email_from_name},
            "to": [{"email": message.to}],
            "subject": message.subject,
            "textContent": message.text_body,
        }
        if message.html_body:
            payload["htmlContent"] = message.html_body
        if message.reply_to:
            payload["replyTo"] = {"email": message.reply_to}

        return await _post_json(
            self.ENDPOINT,
            payload,
            headers={"api-key": self._api_key},
            provider="brevo",
            to=message.to,
        )


async def _post_json(
    url: str,
    payload: dict[str, object],
    *,
    headers: dict[str, str],
    provider: str,
    to: str,
) -> bool:
    """POST and swallow failures.

    Delivery happens in a background task, after the response has already gone
    out. Raising here would surface as an unhandled task exception and could not
    change what the client already saw, so failures are logged for operators and
    the user is offered a "resend" action in the UI instead.
    """
    try:
        async with httpx.AsyncClient(timeout=_TIMEOUT) as client:
            response = await client.post(
                url, json=payload, headers={**headers, "Content-Type": "application/json"}
            )
        if response.status_code >= 400:
            log.error(
                "email_send_failed",
                provider=provider,
                to=to,
                status_code=response.status_code,
                body=response.text[:500],
            )
            return False
        log.info("email_sent", provider=provider, to=to)
        return True
    except httpx.HTTPError as exc:
        log.error("email_send_error", provider=provider, to=to, error=str(exc))
        return False
