"""Password hashing, JWT issuance/verification, and opaque token generation."""

from __future__ import annotations

import hashlib
import hmac
import secrets
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any, Literal

import jwt
from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError, VerifyMismatchError

from app.core.config import settings
from app.core.errors import AuthenticationError

TokenType = Literal["access"]

# Argon2id. Parameters come from settings because the safe default (64 MiB per
# hash) will thrash Render's 512 MB free instance under concurrent logins; the
# configured default is OWASP's minimum recommendation (19 MiB, t=2, p=1).
_hasher = PasswordHasher(
    time_cost=settings.argon2_time_cost,
    memory_cost=settings.argon2_memory_kib,
    parallelism=settings.argon2_parallelism,
    hash_len=32,
    salt_len=16,
)

# A precomputed hash used to burn the same CPU time when an account does not
# exist, so response timing does not disclose whether an email is registered.
_DUMMY_HASH = _hasher.hash("timing-attack-mitigation-placeholder")


def utcnow() -> datetime:
    return datetime.now(UTC)


# --------------------------------------------------------------------------
# Passwords
# --------------------------------------------------------------------------
def hash_password(password: str) -> str:
    return _hasher.hash(password)


def verify_password(password: str, password_hash: str | None) -> bool:
    """Constant-ish time verification, tolerant of a missing hash.

    A user invited but not yet activated has ``password_hash IS NULL``. We still
    run a dummy verification so the failure takes the same time as a real one.
    """
    if password_hash is None:
        _safe_verify(_DUMMY_HASH, password)
        return False
    return _safe_verify(password_hash, password)


def _safe_verify(stored: str, password: str) -> bool:
    try:
        return _hasher.verify(stored, password)
    except (VerifyMismatchError, VerificationError, InvalidHashError):
        return False


def password_needs_rehash(password_hash: str) -> bool:
    """True when the stored hash used weaker parameters than we now require."""
    try:
        return _hasher.check_needs_rehash(password_hash)
    except InvalidHashError:
        return True


# --------------------------------------------------------------------------
# Access tokens (JWT, short-lived, sent in the response body)
# --------------------------------------------------------------------------
def create_access_token(
    *,
    user_id: uuid.UUID,
    organization_id: uuid.UUID | None,
    email: str,
    role_slugs: list[str],
    session_id: uuid.UUID,
) -> tuple[str, datetime]:
    """Mint an access token.

    Role slugs are embedded for the frontend's convenience only. The backend
    never trusts them for authorization - permissions are re-resolved from the
    database on every request, so revoking a role takes effect immediately
    rather than at the next token refresh.
    """
    now = utcnow()
    expires_at = now + timedelta(minutes=settings.access_token_ttl_minutes)
    payload: dict[str, Any] = {
        "sub": str(user_id),
        "org": str(organization_id) if organization_id else None,
        "email": email,
        "roles": role_slugs,
        "sid": str(session_id),
        "typ": "access",
        "iss": settings.jwt_issuer,
        "iat": int(now.timestamp()),
        "exp": int(expires_at.timestamp()),
        "jti": uuid.uuid4().hex,
    }
    token = jwt.encode(payload, settings.secret_key, algorithm=settings.jwt_algorithm)
    return token, expires_at


def decode_access_token(token: str) -> dict[str, Any]:
    try:
        payload = jwt.decode(
            token,
            settings.secret_key,
            algorithms=[settings.jwt_algorithm],
            issuer=settings.jwt_issuer,
            options={"require": ["exp", "iat", "sub", "iss"]},
        )
    except jwt.ExpiredSignatureError as exc:
        raise AuthenticationError("Access token has expired.", code="token_expired") from exc
    except jwt.InvalidTokenError as exc:
        raise AuthenticationError("Access token is invalid.", code="token_invalid") from exc

    if payload.get("typ") != "access":
        raise AuthenticationError("Wrong token type.", code="token_invalid")
    return payload


# --------------------------------------------------------------------------
# Opaque tokens (refresh, email verification, password reset)
# --------------------------------------------------------------------------
def generate_opaque_token(n_bytes: int = 32) -> str:
    """A URL-safe random string. Returned to the client exactly once."""
    return secrets.token_urlsafe(n_bytes)


def hash_opaque_token(token: str) -> str:
    """SHA-256 of an opaque token, for storage and lookup.

    Argon2 would be wrong here: these tokens are already 256 bits of entropy, so
    there is nothing to brute-force, and a slow hash would make every refresh
    request pay a KDF cost. SHA-256 keeps the lookup indexable.
    """
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def compare_token_hash(a: str, b: str) -> bool:
    return hmac.compare_digest(a, b)
