"""Base class every source adapter implements."""

from __future__ import annotations

import abc
import asyncio
import time
import aiohttp

from ..models import MediaDetail, MediaType, SearchResult
from ..utils import TTLCache, cache_key

#: Registry of every source adapter, keyed by its short identifier.
_REGISTRY: dict[str, type["BaseSource"]] = {}


def register(cls: type["BaseSource"]) -> type["BaseSource"]:
    """Register a source class in the global registry."""
    _REGISTRY[cls.key] = cls
    return cls


class BaseSource(abc.ABC):
    """A source adapter: search a site, then drill into a title."""

    #: Short identifier used in callback data and UI labels.
    key: str = "base"
    #: Human readable name shown in the UI.
    name: str = "Base"
    #: Base URL of the site.
    base_url: str = ""
    #: Whether the site hosts series as well as movies.
    supports_series: bool = True
    #: Whether the site hosts movies as well as series.
    supports_movies: bool = True
    #: The type the site returns when we cannot tell movie from series.
    default_type: MediaType = MediaType.MOVIE

    def __init__(self) -> None:
        self._session: aiohttp.ClientSession | None = None
        self._cache = TTLCache(max_entries=300, default_ttl=600)
        self._last_request = 0.0
        self._min_interval = 0.0

    # ------------------------------------------------------------------ #
    # HTTP plumbing
    # ------------------------------------------------------------------ #
    @property
    def session(self) -> aiohttp.ClientSession:
        if self._session is None or self._session.closed:
            from ..utils import make_session

            self._session = make_session(self.session_headers())
        return self._session

    def session_headers(self) -> dict[str, str]:
        return {"Referer": self.base_url + "/" if self.base_url else ""}

    async def close(self) -> None:
        if self._session and not self._session.closed:
            await self._session.close()
        self._session = None

    async def _throttle(self) -> None:
        """Be polite: never hammer a site faster than ``_min_interval``."""
        if self._min_interval <= 0:
            return
        delta = time.time() - self._last_request
        if delta < self._min_interval:
            await asyncio.sleep(self._min_interval - delta)
        self._last_request = time.time()

    # ------------------------------------------------------------------ #
    # Public API
    # ------------------------------------------------------------------ #
    async def search(self, query: str, limit: int = 10) -> list[SearchResult]:
        """Search the site and return normalised results."""
        key = cache_key(self.key, "search", query, limit)
        cached = await self._cache.get(key)
        if cached is not None:
            return cached
        results = await self._search(query, limit)
        results = [r for r in results if r.title]
        await self._cache.set(key, results, ttl=600)
        return results

    async def detail(self, result: SearchResult) -> MediaDetail:
        """Fetch the full detail (links / seasons) of a search hit."""
        key = cache_key(self.key, "detail", result.url)
        cached = await self._cache.get(key)
        if cached is not None:
            return cached
        detail = await self._detail(result)
        await self._cache.set(key, detail, ttl=900)
        return detail

    # ------------------------------------------------------------------ #
    # To be implemented by adapters
    # ------------------------------------------------------------------ #
    @abc.abstractmethod
    async def _search(self, query: str, limit: int) -> list[SearchResult]:
        ...

    @abc.abstractmethod
    async def _detail(self, result: SearchResult) -> MediaDetail:
        ...

    # ------------------------------------------------------------------ #
    # Optional helpers
    # ------------------------------------------------------------------ #
    async def _fetch(self, url: str, **kwargs) -> str:
        from ..utils import fetch_text

        await self._throttle()
        kwargs.setdefault("headers", self.session_headers())
        return await fetch_text(self.session, url, **kwargs)

    async def _fetch_json(self, url: str, **kwargs):
        from ..utils import fetch_json

        await self._throttle()
        kwargs.setdefault("headers", self.session_headers())
        return await fetch_json(self.session, url, **kwargs)

    def _abs(self, url: str) -> str:
        if not url:
            return ""
        if url.startswith("http://") or url.startswith("https://"):
            return url
        if url.startswith("//"):
            return "https:" + url
        return self.base_url.rstrip("/") + "/" + url.lstrip("/")

    def _guess_type(self, url: str, title: str = "") -> MediaType:
        low = (url + " " + title).lower()
        if any(k in low for k in ("/series", "/tvshow", "/tv-show", "/tv_show", "/shows/")):
            return MediaType.SERIES
        if any(k in low for k in ("/movie", "/film", "/movies/")):
            return MediaType.MOVIE
        return self.default_type

    @staticmethod
    def _render_title(item: dict) -> str:
        """Extract a human readable title out of a REST/HTML item."""
        title = item.get("title") or item.get("name") or ""
        if isinstance(title, dict):
            title = title.get("rendered") or title.get("name") or ""
        return str(title).strip()


def registered_sources() -> dict[str, type[BaseSource]]:
    """Return the registry of source classes."""
    return dict(_REGISTRY)


class WordPressSource(BaseSource):
    """Helpers for the many WordPress-powered sites."""

    wp_endpoint = "https://{host}/wp-json/wp/v2"

    def wp_url(self, endpoint: str) -> str:
        return self.wp_endpoint.format(host=self.base_url.split("://", 1)[-1].strip("/")) + endpoint

    @staticmethod
    def render_title(item: dict) -> str:
        title = item.get("title") or {}
        if isinstance(title, dict):
            return (title.get("rendered") or "").strip()
        return str(title).strip()
