"""Request/response schemas for the authentication endpoints."""

from __future__ import annotations

import re
from datetime import datetime
from typing import Annotated
from uuid import UUID

from pydantic import BaseModel, ConfigDict, EmailStr, Field, StringConstraints, field_validator

from app.schemas.common import Password, validate_password_strength

SLUG_RE = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")

OrgSlug = Annotated[str, StringConstraints(min_length=2, max_length=64, to_lower=True)]


class RegisterRequest(BaseModel):
    """Self-service signup: creates an organization and its first Admin."""

    model_config = ConfigDict(str_strip_whitespace=True)

    organization_name: str = Field(min_length=2, max_length=200, examples=["Acme Software"])
    organization_slug: OrgSlug | None = Field(
        default=None,
        description="URL-safe identifier. Derived from the organization name when omitted.",
        examples=["acme-software"],
    )
    full_name: str = Field(min_length=1, max_length=200, examples=["Ada Lovelace"])
    email: EmailStr = Field(examples=["ada@acme.test"])
    password: Password

    @field_validator("password")
    @classmethod
    def _strength(cls, v: str) -> str:
        return validate_password_strength(v)

    @field_validator("organization_slug")
    @classmethod
    def _slug_shape(cls, v: str | None) -> str | None:
        if v is not None and not SLUG_RE.match(v):
            raise ValueError("Slug must be lowercase alphanumeric words separated by hyphens.")
        return v


class LoginRequest(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    email: EmailStr
    password: str = Field(min_length=1, max_length=128)


class TokenResponse(BaseModel):
    """The access token lives in memory in the SPA; refresh is an httpOnly cookie."""

    access_token: str
    token_type: str = "bearer"
    expires_at: datetime
    expires_in: int = Field(description="Seconds until the access token expires.")
    user: UserContext


class RoleSummary(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    slug: str
    name: str


class UserContext(BaseModel):
    """Everything the SPA needs to render for this principal.

    ``permissions`` is a flat ``{"task:update": "assigned"}`` map, sent so the UI
    can hide controls the user cannot use. It is a convenience, never the
    enforcement point - the server re-checks every request.
    """

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    email: EmailStr
    full_name: str
    organization_id: UUID | None
    organization_name: str | None = None
    organization_slug: str | None = None
    job_title: str | None = None
    avatar_url: str | None = None
    timezone: str
    status: str
    is_email_verified: bool
    roles: list[RoleSummary] = Field(default_factory=list)
    permissions: dict[str, str] = Field(default_factory=dict)


class VerifyEmailRequest(BaseModel):
    token: str = Field(min_length=16, max_length=512)


class ResendVerificationRequest(BaseModel):
    email: EmailStr


class ForgotPasswordRequest(BaseModel):
    email: EmailStr


class ResetPasswordRequest(BaseModel):
    token: str = Field(min_length=16, max_length=512)
    password: Password

    @field_validator("password")
    @classmethod
    def _strength(cls, v: str) -> str:
        return validate_password_strength(v)


class AcceptInviteRequest(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    token: str = Field(min_length=16, max_length=512)
    full_name: str | None = Field(default=None, min_length=1, max_length=200)
    password: Password

    @field_validator("password")
    @classmethod
    def _strength(cls, v: str) -> str:
        return validate_password_strength(v)


class ChangePasswordRequest(BaseModel):
    current_password: str = Field(min_length=1, max_length=128)
    new_password: Password

    @field_validator("new_password")
    @classmethod
    def _strength(cls, v: str) -> str:
        return validate_password_strength(v)


class DemoAccount(BaseModel):
    """One published demo login."""

    email: EmailStr
    full_name: str
    job_title: str
    role_slug: str
    role_name: str
    summary: str


class DemoAccountsResponse(BaseModel):
    """What the sign-in page needs to offer one-click demo access.

    ``enabled`` is false — with an empty list — whenever the demo organization
    has not been seeded, or whenever the deployment is production. The client
    treats that as "hide the button" rather than as an error, because both are
    ordinary conditions rather than failures.
    """

    enabled: bool = False
    organization: str | None = None
    password: str | None = None
    accounts: list[DemoAccount] = Field(default_factory=list)
