"""Application settings, loaded from environment / .env file."""

from functools import lru_cache
from typing import Annotated, Literal

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env", env_file_encoding="utf-8", extra="ignore", case_sensitive=False
    )

    # ---- Application ----
    environment: Literal["development", "staging", "production"] = "development"
    debug: bool = False
    log_level: str = "INFO"
    log_json: bool = False
    api_v1_prefix: str = "/api/v1"

    # ---- Database ----
    # Runtime connection. Must be a role WITHOUT superuser and WITHOUT
    # BYPASSRLS, or the row-level security policies are silently inert.
    database_url: str = "postgresql+psycopg://pm_app:pm_app@localhost:5433/pm_dev"
    # Alembic connection. Needs DDL rights, so it is the schema owner. Falls
    # back to database_url when unset (correct on Neon, where the app role is
    # the owner and RLS is enforced through FORCE ROW LEVEL SECURITY).
    migration_database_url: str | None = None
    db_pool_size: int = 5
    db_max_overflow: int = 5
    db_pool_recycle: int = 280
    # Seconds to wait for a TCP connection to the database before giving up.
    db_connect_timeout: int = 10
    enable_rls: bool = True

    # ---- Security ----
    secret_key: str = Field(min_length=16)
    access_token_ttl_minutes: int = 15
    refresh_token_ttl_days: int = 7
    email_verify_ttl_hours: int = 24
    password_reset_ttl_minutes: int = 30
    jwt_algorithm: str = "HS256"
    jwt_issuer: str = "pm-backend"

    argon2_memory_kib: int = 19456
    argon2_time_cost: int = 2
    argon2_parallelism: int = 1

    # ---- Cookies ----
    cookie_secure: bool = False
    cookie_samesite: Literal["lax", "strict", "none"] = "lax"
    cookie_domain: str | None = None
    refresh_cookie_name: str = "pm_refresh"
    refresh_cookie_path: str = "/api/v1/auth"

    # ---- CORS ----
    # NoDecode suppresses pydantic-settings' default JSON decoding for complex
    # types, which would otherwise reject the comma-separated form before the
    # validator below ever runs. Both "a,b" and '["a","b"]' are accepted.
    cors_origins: Annotated[list[str], NoDecode] = ["http://localhost:5173"]
    # A pattern for origins that cannot be listed literally. Its reason for
    # existing is preview deployments: Vercel gives every branch its own
    # hostname, so the list form cannot enumerate them, e.g.
    #     ^https://pm-[a-z0-9-]+\.vercel\.app$
    #
    # Starlette applies it with `re.fullmatch`, so the whole Origin header has to
    # match and a suffix attack like https://pm-x.vercel.app.evil.example is
    # refused with or without the anchors. Write them anyway: they cost nothing
    # and they keep the intent obvious if the pattern is ever reused somewhere
    # that searches rather than full-matches.
    #
    # The real risk is a pattern that is simply too broad. `.*\.vercel\.app`
    # admits every project on Vercel, not just yours. Bound the project name.
    cors_regex: str | None = None

    # ---- Frontend ----
    # Only used to build the links inside verification, reset and invite emails.
    # Left unset it follows the first CORS origin, which is the same host in
    # every deployment this app has: the SPA calls the API from the origin the
    # API is told to trust. One fewer value to keep in step.
    frontend_base_url: str | None = None

    # ---- Email ----
    email_backend: Literal["console", "resend", "brevo"] = "console"
    email_from: str = "no-reply@example.com"
    email_from_name: str = "Project Manager"
    resend_api_key: str | None = None
    brevo_api_key: str | None = None

    @field_validator("cors_origins", mode="before")
    @classmethod
    def _split_origins(cls, v: object) -> object:
        if isinstance(v, str):
            v = v.strip()
            if v.startswith("["):
                import json

                return json.loads(v)
            return [o.strip() for o in v.split(",") if o.strip()]
        return v

    @field_validator(
        "cookie_domain",
        "cors_regex",
        "frontend_base_url",
        "resend_api_key",
        "brevo_api_key",
        "migration_database_url",
        mode="before",
    )
    @classmethod
    def _empty_to_none(cls, v: object) -> object:
        """Treat blank as unset, and tolerate a stray trailing comment.

        python-dotenv leaves an inline "# ..." in place when the value itself is
        empty, which once produced a literal comment as the cookie Domain.
        """
        if isinstance(v, str):
            v = v.split("#", 1)[0].strip()
        return None if v == "" else v

    @property
    def is_production(self) -> bool:
        return self.environment == "production"

    @property
    def frontend_url(self) -> str:
        """Where the SPA lives. Explicit value first, else the first CORS origin."""
        if self.frontend_base_url:
            return self.frontend_base_url.rstrip("/")
        if self.cors_origins:
            return self.cors_origins[0].rstrip("/")
        return "http://localhost:5173"

    @property
    def email_configured(self) -> bool:
        """Whether this deployment can actually deliver a message.

        Console counts in development, where the link is printed and reachable.
        It does not count in production, where nothing would reach anyone.
        """
        if self.email_backend == "resend":
            return bool(self.resend_api_key)
        if self.email_backend == "brevo":
            return bool(self.brevo_api_key)
        return not self.is_production

    @property
    def alembic_url(self) -> str:
        return self.migration_database_url or self.database_url


@lru_cache
def get_settings() -> Settings:
    return Settings()  # type: ignore[call-arg]


settings = get_settings()
