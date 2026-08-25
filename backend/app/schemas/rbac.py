"""Role and permission schemas.

These are what make custom roles possible without a code change: an Admin POSTs
a role with a list of ``{permission, scope}`` grants and the checker picks it up
on the next request.
"""

from __future__ import annotations

import re
from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.permissions.registry import PERMISSIONS_BY_KEY, Action, Resource, Scope

SLUG_RE = re.compile(r"^[a-z0-9]+(?:[_-][a-z0-9]+)*$")


class PermissionRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    resource: Resource
    action: Action
    key: str
    description: str | None = None


class GrantSpec(BaseModel):
    """One cell of the permission matrix, as returned by the API.

    Read-only and permissive: the built-in Super Admin role genuinely holds
    ALL-scoped grants, and reading it back must not fail validation. The write
    path uses :class:`GrantInput`, which is where the restrictions live.
    """

    permission: str = Field(
        description="A registered permission key, 'resource:action'.",
        examples=["task:update"],
    )
    scope: Scope = Field(examples=[Scope.PROJECT])


class GrantInput(GrantSpec):
    """A grant supplied by a client when creating or updating a role."""

    @field_validator("permission")
    @classmethod
    def _known(cls, v: str) -> str:
        if v not in PERMISSIONS_BY_KEY:
            raise ValueError(f"Unknown permission '{v}'. It must exist in the permission registry.")
        return v

    @model_validator(mode="after")
    def _no_platform_scope(self) -> GrantInput:
        # ALL scope crosses tenant boundaries. It is seeded onto the built-in
        # Super Admin role and can never be requested through the API, otherwise
        # an Admin could escalate straight out of their own organization.
        if self.scope == Scope.ALL:
            raise ValueError("Scope 'all' cannot be granted through the API.")
        return self


class RoleRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    organization_id: UUID | None
    slug: str
    name: str
    description: str | None
    is_system: bool
    is_platform_role: bool
    created_at: datetime
    grants: list[GrantSpec] = Field(default_factory=list)


class RoleCreateRequest(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    slug: str = Field(min_length=2, max_length=64, examples=["qa_engineer"])
    name: str = Field(min_length=2, max_length=120, examples=["QA Engineer"])
    description: str | None = Field(default=None, max_length=500)
    grants: list[GrantInput] = Field(min_length=1, max_length=200)

    @field_validator("slug")
    @classmethod
    def _slug_shape(cls, v: str) -> str:
        v = v.lower()
        if not SLUG_RE.match(v):
            raise ValueError("Slug must be lowercase alphanumeric words separated by - or _.")
        return v


class RoleUpdateRequest(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    name: str | None = Field(default=None, min_length=2, max_length=120)
    description: str | None = Field(default=None, max_length=500)
    grants: list[GrantInput] | None = Field(
        default=None,
        max_length=200,
        description="When present, replaces the role's entire grant set.",
    )


class PermissionMatrixRow(BaseModel):
    """One row of the human-readable matrix served at /roles/matrix."""

    permission: str
    resource: Resource
    action: Action
    scopes_by_role: dict[str, Scope]
