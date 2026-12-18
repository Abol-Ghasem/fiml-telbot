"""Configuration loaded from the environment / .env file."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

try:
    from dotenv import load_dotenv
except ImportError:  # pragma: no cover - dotenv is optional
    def load_dotenv(*_args, **_kwargs) -> bool:  # type: ignore[misc]
        return False


ROOT = Path(__file__).resolve().parent.parent
load_dotenv(ROOT / ".env")


@dataclass
class Config:
    """Runtime configuration."""

    bot_token: str = field(default_factory=lambda: os.getenv("BOT_TOKEN", "").strip())
    log_level: str = field(default_factory=lambda: os.getenv("LOG_LEVEL", "INFO").upper())
    request_timeout: int = field(default_factory=lambda: int(os.getenv("REQUEST_TIMEOUT", "25")))
    search_limit: int = field(default_factory=lambda: int(os.getenv("SEARCH_LIMIT", "8")))
    admin_ids: set[int] = field(
        default_factory=lambda: {
            int(x) for x in os.getenv("ADMIN_IDS", "").split(",") if x.strip().isdigit()
        }
    )

    def validate(self) -> None:
        if not self.bot_token:
            raise RuntimeError(
                "BOT_TOKEN تنظیم نشده است. یک فایل .env بسازید یا متغیر محیطی BOT_TOKEN را export کنید."
            )


def get_config() -> Config:
    return Config()
