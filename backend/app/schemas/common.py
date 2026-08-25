"""Shared schema pieces: error envelope, pagination, password policy."""

from __future__ import annotations

import re
from typing import Annotated, Any, Generic, TypeVar

from pydantic import BaseModel, Field, StringConstraints, field_validator

T = TypeVar("T")


class ErrorDetail(BaseModel):
    code: str = Field(examples=["permission_denied"])
    message: str
    details: dict[str, Any] = Field(default_factory=dict)


class ErrorResponse(BaseModel):
    """The single shape every non-2xx response takes."""

    error: ErrorDetail
    request_id: str | None = None


class Page(BaseModel, Generic[T]):
    items: list[T]
    total: int
    limit: int
    offset: int

    @property
    def has_more(self) -> bool:
        return self.offset + len(self.items) < self.total


class MessageResponse(BaseModel):
    message: str


# ---------------------------------------------------------------------------
# Password policy
# ---------------------------------------------------------------------------
MIN_PASSWORD_LENGTH = 12
MAX_PASSWORD_LENGTH = 128

# Deliberately not a composition rule ("1 upper, 1 digit, 1 symbol"). NIST 800-63B
# recommends length plus a blocklist over composition rules, which mostly produce
# "Password1!". The blocklist below is a starter; wire in a real corpus later.
COMMON_PASSWORDS = frozenset(
    {
        "password",
        "password1",
        "password123",
        "123456789012",
        "qwertyuiop12",
        "letmein12345",
        "administrator",
        "iloveyou1234",
        "welcome12345",
        "changeme1234",
    }
)

Password = Annotated[
    str, StringConstraints(min_length=MIN_PASSWORD_LENGTH, max_length=MAX_PASSWORD_LENGTH)
]


def validate_password_strength(value: str) -> str:
    lowered = value.lower()
    if lowered in COMMON_PASSWORDS:
        return _reject("That password is too common. Choose something less predictable.")
    if re.fullmatch(r"(.)\1*", value):
        return _reject("Password cannot be a single repeated character.")
    if len(set(value)) < 5:
        return _reject("Password must use at least 5 distinct characters.")
    return value


def _reject(message: str) -> str:
    raise ValueError(message)


class PasswordMixin(BaseModel):
    password: Password

    @field_validator("password")
    @classmethod
    def _strength(cls, v: str) -> str:
        return validate_password_strength(v)
