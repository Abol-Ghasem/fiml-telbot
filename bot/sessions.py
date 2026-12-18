"""In-memory session store mapping short tokens to rich objects.

Telegram's ``callback_data`` is limited to 64 bytes, so instead of embedding
titles/URLs we keep them server side and hand out short opaque tokens.
"""

from __future__ import annotations

import asyncio
import secrets
import time
from typing import Any

from .models import MediaDetail, SearchResult


class TokenStore:
    """A small TTL store of opaque tokens -> arbitrary objects."""

    def __init__(self, ttl: int = 3600, max_entries: int = 2000) -> None:
        self._data: dict[str, tuple[float, Any]] = {}
        self._ttl = ttl
        self._max_entries = max_entries
        self._lock = asyncio.Lock()

    async def put(self, obj: Any, ttl: int | None = None) -> str:
        token = secrets.token_urlsafe(8)
        async with self._lock:
            if len(self._data) >= self._max_entries:
                oldest = min(self._data, key=lambda k: self._data[k][0])
                self._data.pop(oldest, None)
            self._data[token] = (time.time() + (ttl or self._ttl), obj)
        return token

    async def get(self, token: str) -> Any | None:
        async with self._lock:
            item = self._data.get(token)
            if not item:
                return None
            expires, value = item
            if expires < time.time():
                self._data.pop(token, None)
                return None
            return value

    async def pop(self, token: str) -> Any | None:
        async with self._lock:
            item = self._data.pop(token, None)
        if not item:
            return None
        expires, value = item
        if expires < time.time():
            return None
        return value

    async def clear(self) -> None:
        async with self._lock:
            self._data.clear()


class UserSession:
    """Per-user flow state: current query, per-site results, current detail."""

    def __init__(self, user_id: int) -> None:
        self.user_id = user_id
        self.query: str = ""
        self.results: list[SearchResult] = []
        self.site_hits: dict[str, list[SearchResult]] = {}
        self.detail: MediaDetail | None = None
        self.created = time.time()

    def set_results(self, results: list[SearchResult]) -> None:
        self.results = results
        by_site: dict[str, list[SearchResult]] = {}
        for res in results:
            by_site.setdefault(res.source, []).append(res)
        self.site_hits = by_site


class SessionManager:
    """Keeps one :class:`UserSession` per user."""

    def __init__(self, ttl: int = 7200) -> None:
        self._sessions: dict[int, tuple[float, UserSession]] = {}
        self._ttl = ttl
        self._lock = asyncio.Lock()

    async def get(self, user_id: int) -> UserSession:
        async with self._lock:
            item = self._sessions.get(user_id)
            if item and item[0] > time.time():
                return item[1]
            session = UserSession(user_id)
            self._sessions[user_id] = (time.time() + self._ttl, session)
            return session

    async def reset(self, user_id: int) -> UserSession:
        async with self._lock:
            session = UserSession(user_id)
            self._sessions[user_id] = (time.time() + self._ttl, session)
            return session
