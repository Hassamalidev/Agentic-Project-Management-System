"""Transport-agnostic email interface.

Swapping providers is an env var (``EMAIL_BACKEND``), never a code change in the
callers. Callers build an :class:`EmailMessage` and hand it to whatever
:class:`EmailSender` the factory returned.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol, runtime_checkable


@dataclass(frozen=True, slots=True)
class EmailMessage:
    to: str
    subject: str
    text_body: str
    html_body: str | None = None
    reply_to: str | None = None


@runtime_checkable
class EmailSender(Protocol):
    """Anything that can deliver an :class:`EmailMessage`.

    Implementations must not raise on transient provider failures: email is sent
    from a background task after the HTTP response has been returned, so raising
    only produces an unhandled task error. Log and move on instead.
    """

    async def send(self, message: EmailMessage) -> bool:
        """Return True when the provider accepted the message."""
        ...
