"""Entry point: ``python -m bot``."""

from __future__ import annotations

import logging
import sys

from telegram.ext import ApplicationBuilder

from .config import get_config
from .handlers import BotHandlers
from .search import SearchService


def _setup_logging(level: str) -> None:
    logging.basicConfig(
        format="%(asctime)s | %(levelname)-8s | %(name)s | %(message)s",
        level=getattr(logging, level, logging.INFO),
    )
    logging.getLogger("httpx").setLevel(logging.WARNING)
    logging.getLogger("telegram").setLevel(logging.WARNING)


def main() -> int:
    config = get_config()
    _setup_logging(config.log_level)
    log = logging.getLogger("bot")

    try:
        config.validate()
    except RuntimeError as exc:
        log.error("%s", exc)
        return 2

    service = SearchService()
    handlers = BotHandlers(service)

    app = ApplicationBuilder().token(config.bot_token).build()
    app.bot_data["service"] = service
    handlers.register(app)

    log.info(
        "ربات راه‌اندازی شد. منابع: %s",
        ", ".join(service.sources.keys()),
    )

    try:
        # run_polling() manages its own event loop, so it must not be called
        # from inside an already running loop.
        app.run_polling(
            drop_pending_updates=True,
            allowed_updates=["message", "callback_query"],
        )
    except KeyboardInterrupt:
        log.info("ربات متوقف شد.")
    finally:
        app.shutdown()
    return 0


if __name__ == "__main__":
    sys.exit(main())
