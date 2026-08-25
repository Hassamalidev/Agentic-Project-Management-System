"""Append-only audit log.

Every state-changing action records actor, timestamp, target and the before /
after state. Two properties matter and shape the schema:

* **It must survive its subjects.** ``actor_user_id`` is ON DELETE SET NULL and
  the actor's email is denormalised alongside it, so deleting a user does not
  quietly erase who did what.
* **It must be append-only.** No update or delete path exists in the service
  layer, and the migration adds a Postgres rule-free convention: writes go
  through :func:`app.services.audit.record` and nothing else.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any
from uuid import UUID

from sqlalchemy import DateTime, ForeignKey, Index, String, func
from sqlalchemy.dialects.postgresql import INET, JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, UUIDPrimaryKeyMixin


class AuditLog(UUIDPrimaryKeyMixin, Base):
    __tablename__ = "audit_logs"
    __table_args__ = (
        # The three queries the UI actually runs: an org's recent activity, one
        # actor's history, and everything touching one specific record.
        Index("ix_audit_logs_org_created", "organization_id", "created_at"),
        Index("ix_audit_logs_actor_created", "actor_user_id", "created_at"),
        Index("ix_audit_logs_resource", "resource_type", "resource_id"),
    )

    # NULL for platform-level actions taken outside any tenant.
    organization_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("organizations.id", ondelete="CASCADE"), nullable=True
    )
    # NULL when the system itself acted (scheduled job, migration, seed).
    actor_user_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    actor_email: Mapped[str | None] = mapped_column(String(320), nullable=True)
    actor_label: Mapped[str] = mapped_column(String(120), nullable=False, default="system")

    # Dotted event name, e.g. "user.role_assigned", "auth.login_failed".
    action: Mapped[str] = mapped_column(String(120), nullable=False, index=True)
    resource_type: Mapped[str] = mapped_column(String(64), nullable=False)
    resource_id: Mapped[str | None] = mapped_column(String(64), nullable=True)

    # Only the fields that actually changed, with secrets already redacted by
    # the audit service - never a whole-row dump.
    before: Mapped[dict[str, Any] | None] = mapped_column(JSONB, nullable=True)
    after: Mapped[dict[str, Any] | None] = mapped_column(JSONB, nullable=True)
    context: Mapped[dict[str, Any] | None] = mapped_column(JSONB, nullable=True)

    ip_address: Mapped[str | None] = mapped_column(INET, nullable=True)
    user_agent: Mapped[str | None] = mapped_column(String(400), nullable=True)
    request_id: Mapped[str | None] = mapped_column(String(64), nullable=True)

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False, index=True
    )

    def __repr__(self) -> str:  # pragma: no cover - debugging aid
        return f"<AuditLog {self.action} {self.resource_type}:{self.resource_id}>"
