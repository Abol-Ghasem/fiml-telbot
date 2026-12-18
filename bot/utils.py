"""Small helpers shared across the bot: HTML scraping, text normalisation, caching."""

from __future__ import annotations

import asyncio
import hashlib
import html
import re
import time
from typing import Any, Callable, Iterable

import aiohttp

USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)

# Hosts that only answer from inside Iran; links to them are useless elsewhere.
IRAN_ONLY_HOSTS = (
    "salamcinama.ir",
    "upera.tv",
)

MEDIA_URL_RE = re.compile(
    r"https?://[^\"'\s<>\\]+?\.(?:mp4|mkv|m3u8)(?:\?[^\"'\s<>\\]*)?",
    re.IGNORECASE,
)

QUALITY_RE = re.compile(r"(2160|1440|1080|720|576|480|360|240)\s*[pP]?")
QUALITY_LABEL = {
    "2160": "4K",
    "1440": "2K",
    "1080": "1080p",
    "720": "720p",
    "576": "576p",
    "480": "480p",
    "360": "360p",
    "240": "240p",
}

DUB_RE = re.compile(
    r"(farsi[.\-_ ]?dub|dubbed|dub\.|\.dub\.|doubl|dubbed\.|زیرنویس\s*چسبیده|"
    r"دوبله)",
    re.IGNORECASE,
)
SUB_RE = re.compile(r"(soft\s*sub|subbed|subtitle|softsub|zirnobis)", re.IGNORECASE)
HARDSUB_RE = re.compile(r"(hard\s*sub|hardsub|hard-sub)", re.IGNORECASE)

FA_DIGITS = str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩", "01234567890123456789")


def fa_to_en_digits(text: str) -> str:
    """Convert Persian/Arabic digits to ASCII digits."""
    return text.translate(FA_DIGITS)


def strip_tags(text: str) -> str:
    """Remove HTML tags and collapse whitespace."""
    text = re.sub(r"<[^>]+>", " ", text or "")
    return re.sub(r"\s+", " ", html.unescape(text)).strip()


def uniq(items: Iterable[str]) -> list[str]:
    """De-duplicate while preserving order."""
    seen: set[str] = set()
    out: list[str] = []
    for item in items:
        if item and item not in seen:
            seen.add(item)
            out.append(item)
    return out


def normalize_title(text: str) -> str:
    """Lower-case, strip diacritics and non-alphanumerics for fuzzy matching.

    Persian/Arabic digits are converted to ASCII and Arabic letters (``ي``, ``ك``)
    are unified with their Persian counterparts so ``کیان`` and ``کيان`` match.
    """
    text = html.unescape(text or "").lower()
    text = fa_to_en_digits(text)
    text = re.sub(r"[ً-ٰٟـ]", "", text)
    text = text.replace("ي", "ی").replace("ك", "ک")
    text = re.sub(r"[^a-z0-9؀-ۿ]+", " ", text)
    return re.sub(r"\s+", " ", text).strip()


def host_of(url: str) -> str:
    """Return the lowercase hostname of a URL."""
    from urllib.parse import urlparse

    try:
        return (urlparse(url).hostname or "").lower()
    except ValueError:
        return ""


def is_iran_only(url: str) -> bool:
    """True when the URL points at a CDN that only answers from inside Iran."""
    host = host_of(url)
    return any(host == h or host.endswith("." + h) for h in IRAN_ONLY_HOSTS)


def guess_quality(url: str, fallback: str | None = None) -> str | None:
    """Guess the video quality out of a URL/file name."""
    m = QUALITY_RE.search(url)
    if m:
        return QUALITY_LABEL.get(m.group(1), m.group(1) + "p")
    return fallback


def classify_link(url: str) -> tuple[bool, bool]:
    """Return ``(is_dubbed, is_softsub)`` for a media URL."""
    decoded = html.unescape(url)
    is_dub = bool(DUB_RE.search(decoded)) and not re.search(r"trailer", decoded, re.IGNORECASE)
    is_soft = bool(SUB_RE.search(decoded)) and not HARDSUB_RE.search(decoded)
    return is_dub, is_soft


def human_size(text: str | None) -> str | None:
    """Normalise a size string coming from a source."""
    if not text:
        return None
    return re.sub(r"\s+", " ", text).strip() or None


def shorten(text: str, limit: int = 45) -> str:
    """Trim a label so it fits nicely inside a Telegram button."""
    text = re.sub(r"\s+", " ", text or "").strip()
    if len(text) <= limit:
        return text
    return text[: limit - 1].rstrip() + "…"


class TTLCache:
    """A tiny async-safe in-memory TTL cache."""

    def __init__(self, max_entries: int = 400, default_ttl: int = 600) -> None:
        self._store: dict[str, tuple[float, Any]] = {}
        self._max_entries = max_entries
        self._default_ttl = default_ttl
        self._lock = asyncio.Lock()

    async def get(self, key: str) -> Any | None:
        async with self._lock:
            item = self._store.get(key)
            if not item:
                return None
            expires, value = item
            if expires < time.time():
                self._store.pop(key, None)
                return None
            return value

    async def set(self, key: str, value: Any, ttl: int | None = None) -> None:
        ttl = self._default_ttl if ttl is None else ttl
        async with self._lock:
            if len(self._store) >= self._max_entries:
                oldest = min(self._store, key=lambda k: self._store[k][0])
                self._store.pop(oldest, None)
            self._store[key] = (time.time() + ttl, value)

    async def get_or_set(self, key: str, factory: Callable[[], Any], ttl: int | None = None) -> Any:
        cached = await self.get(key)
        if cached is not None:
            return cached
        value = await factory()
        await self.set(key, value, ttl)
        return value


def cache_key(*parts: Any) -> str:
    """Build a stable cache key out of arbitrary parts."""
    raw = "|".join(str(p) for p in parts)
    return hashlib.sha1(raw.encode("utf-8", "ignore")).hexdigest()


def make_session(headers: dict[str, str] | None = None) -> aiohttp.ClientSession:
    """Create an aiohttp session with sane defaults for scraping."""
    base = {
        "User-Agent": USER_AGENT,
        "Accept-Language": "fa,en-US;q=0.8,en;q=0.6",
    }
    if headers:
        base.update(headers)
    return aiohttp.ClientSession(
        headers=base,
        timeout=aiohttp.ClientTimeout(total=25, connect=12, sock_read=20),
        raise_for_status=False,
        trust_env=True,
    )


async def fetch_text(
    session: aiohttp.ClientSession,
    url: str,
    *,
    method: str = "GET",
    params: dict | None = None,
    data: dict | None = None,
    headers: dict | None = None,
    json_body: dict | None = None,
    timeout: int | None = None,
) -> str:
    """Fetch a URL and return the decoded body, raising on transport errors."""
    kwargs: dict[str, Any] = {}
    if params:
        kwargs["params"] = params
    if data:
        kwargs["data"] = data
    if json_body is not None:
        kwargs["json"] = json_body
    if headers:
        kwargs["headers"] = headers
    if timeout:
        kwargs["timeout"] = aiohttp.ClientTimeout(total=timeout, connect=10, sock_read=timeout)

    async with session.request(method, url, **kwargs) as resp:
        body = await resp.text(errors="replace")
        if resp.status >= 400:
            raise aiohttp.ClientResponseError(
                resp.request_info, resp.history, status=resp.status, message=body[:200]
            )
        return body


async def fetch_json(
    session: aiohttp.ClientSession,
    url: str,
    *,
    method: str = "GET",
    params: dict | None = None,
    data: dict | None = None,
    headers: dict | None = None,
    timeout: int | None = None,
) -> Any:
    """Fetch a URL and parse the JSON body."""
    text = await fetch_text(
        session, url, method=method, params=params, data=data, headers=headers, timeout=timeout
    )
    try:
        import json

        return json.loads(text)
    except ValueError as exc:  # pragma: no cover - depends on remote payload
        raise ValueError(f"invalid json from {url}: {text[:120]}") from exc


def extract_media_urls(text: str) -> list[str]:
    """Pull every direct video URL out of an HTML/JS blob."""
    cleaned = text.replace("\\/", "/")
    return uniq(html.unescape(m.group(0)) for m in MEDIA_URL_RE.finditer(cleaned))
