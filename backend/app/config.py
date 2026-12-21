"""Runtime configuration from environment variables (and an optional backend/.env)."""

from __future__ import annotations

import logging
import secrets
from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

BACKEND_DIR = Path(__file__).resolve().parents[1]
log = logging.getLogger(__name__)

PLAN_LIMITS = {"free": 10, "pro": 100, "enterprise": 1000}


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=BACKEND_DIR / ".env", env_file_encoding="utf-8", extra="ignore")

    env: Literal["dev", "test", "prod"] = "dev"
    database_url: str = f"sqlite:///{(BACKEND_DIR / 'data' / 'ambrosia.db').as_posix()}"
    jwt_secret: str = ""
    session_days: int = 7
    frontend_url: str = "http://localhost:5173"
    cache_dir: Path = BACKEND_DIR / ".cache"
    static_dir: Path | None = None  # built SPA to serve (set in the Docker image)
    job_workers: int = 2

    google_client_id: str = ""
    google_client_secret: str = ""

    razorpay_key_id: str = ""
    razorpay_key_secret: str = ""

    anthropic_api_key: str = ""
    anthropic_model: str = "claude-sonnet-5-5"

    login_max_failures: int = Field(10, ge=1)
    login_window_s: int = 15 * 60

    @model_validator(mode="after")
    def _secret(self) -> Settings:
        if not self.jwt_secret:
            if self.env == "prod":
                raise ValueError("JWT_SECRET must be set when ENV=prod")
            self.jwt_secret = secrets.token_urlsafe(48)
            log.warning("JWT_SECRET not set — using an ephemeral secret; sessions reset on restart.")
        elif self.env == "prod" and len(self.jwt_secret) < 32:
            raise ValueError("JWT_SECRET must be at least 32 characters in prod")
        return self

    @property
    def secure_cookies(self) -> bool:
        return self.env == "prod"

    @property
    def google_enabled(self) -> bool:
        return bool(self.google_client_id and self.google_client_secret)

    @property
    def billing_enabled(self) -> bool:
        return bool(self.razorpay_key_id and self.razorpay_key_secret)

    @property
    def http_cache(self) -> Path:
        return self.cache_dir / "http"


@lru_cache
def get_settings() -> Settings:
    return Settings()
