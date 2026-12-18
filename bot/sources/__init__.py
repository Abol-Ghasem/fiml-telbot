"""Source registry: every adapter that the bot can search."""

from __future__ import annotations

from .base import BaseSource, WordPressSource, register, registered_sources


def _load_all() -> None:
    from . import (  # noqa: F401  (import side effect = registration)
        cartoonflix,
        donyayeserial,
        dornatv,
        f2mb,
        farsihub,
        farsiland,
        farsiplex,
        film2movie,
        hexdl,
        iranianmoviebox,
        namakade,
        persianhive,
    )


def all_sources() -> list[BaseSource]:
    """Instantiate every registered source."""
    _load_all()
    return [cls() for cls in registered_sources().values()]


def source_map() -> dict[str, BaseSource]:
    """Instantiate every registered source, keyed by its short name."""
    return {src.key: src for src in all_sources()}


__all__ = [
    "BaseSource",
    "WordPressSource",
    "all_sources",
    "source_map",
    "register",
    "registered_sources",
]
