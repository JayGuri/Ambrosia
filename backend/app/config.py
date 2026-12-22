"""Runtime configuration from environment variables (and an optional backend/.env)."""

from __future__ import annotations

import logging
import os
import secrets
from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

BACKEND_DIR = Path(__file__).resolve().parents[1]
log = logging.getLogger(__name__)

PLAN_LIMITS = {"free": 10, "pro": 100, "enterprise": 1000}


def memory_limit_mb() -> int:
    """Memory this process may use: the container's cgroup limit when there is one, else physical RAM."""
    for path in ("/sys/fs/cgroup/memory.max", "/sys/fs/cgroup/memory/memory.limit_in_bytes"):
        try:
            raw = Path(path).read_text().strip()
        except OSError:
            continue
        if raw.isdigit() and int(raw) < 1 << 50:  # cgroup v1 reports "no limit" as a huge number, v2 as "max"
            return int(raw) // 2**20
    try:
        return os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES") // 2**20
    except (AttributeError, ValueError, OSError):  # Windows: dev machines, plenty of memory
        return 8192


# GDAL sizes its block cache from the machine's RAM, which inside a container is the host's, not ours.
os.environ.setdefault("GDAL_CACHEMAX", str(max(32, memory_limit_mb() // 8)))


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
    memory_mb: int = 0  # 0 = detect; small hosts run heavy analyses more frugally
    # Behind a proxy chain, the client is this many entries from the right of X-Forwarded-For (each proxy appends the
    # address it saw; anything a client sends sits further left). 0 = use the socket peer, as uvicorn reports it.
    proxy_hops: int = Field(0, ge=0, le=5)

    google_client_id: str = ""
    google_client_secret: str = ""

    razorpay_key_id: str = ""
    razorpay_key_secret: str = ""

    # Optional: password-reset email. Any SMTP relay works (free tiers: Brevo, Resend, Mailjet). Off when unset.
    smtp_host: str = ""
    smtp_port: int = 587
    smtp_user: str = ""
    smtp_password: str = ""
    mail_from: str = ""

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
    def memory_budget_mb(self) -> int:
        return self.memory_mb or memory_limit_mb()

    @property
    def secure_cookies(self) -> bool:
        return self.env == "prod"

    @property
    def google_enabled(self) -> bool:
        return bool(self.google_client_id and self.google_client_secret)

    @property
    def mail_enabled(self) -> bool:
        return bool(self.smtp_host and self.mail_from)

    @property
    def billing_enabled(self) -> bool:
        return bool(self.razorpay_key_id and self.razorpay_key_secret)

    @property
    def http_cache(self) -> Path:
        return self.cache_dir / "http"


@lru_cache
def get_settings() -> Settings:
    return Settings()
