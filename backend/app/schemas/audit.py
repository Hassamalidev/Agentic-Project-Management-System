"""Audit log read schemas. The log is append-only; there is no write schema."""

from __future__ import annotations

from datetime import datetime
from typing import Any
from uuid import UUID

from pydantic import BaseModel, ConfigDict, field_validator


class AuditLogRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    organization_id: UUID | None
    actor_user_id: UUID | None
    actor_email: str | None
    actor_label: str
    action: str
    resource_type: str
    resource_id: str | None
    before: dict[str, Any] | None
    after: dict[str, Any] | None
    context: dict[str, Any] | None
    ip_address: str | None
    request_id: str | None
    created_at: datetime

    @field_validator("ip_address", mode="before")
    @classmethod
    def _stringify_inet(cls, v: object) -> object:
        # psycopg maps Postgres INET to an ipaddress.IPv4Address/IPv6Address
        # object, which is not a str. The column stays INET so that subnet
        # queries remain possible; only the wire format is normalised here.
        return None if v is None else str(v)
