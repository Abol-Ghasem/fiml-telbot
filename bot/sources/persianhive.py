"""PersianHive — local index (the live site blocks server-side fetches).

Search and episode listing are performed offline against a bundled index file
(``bot/data/persianhive-index.js``); only the media URLs come from there too.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from ..models import Episode, MediaDetail, MediaLink, MediaType, SearchResult, Season
from ..utils import guess_quality, normalize_title
from .base import BaseSource, register

REFERER = "https://persianhive.com/"

INDEX_PATH = Path(__file__).resolve().parent.parent / "data" / "persianhive-index.js"


def _strip_comments(text: str) -> str:
    """Remove ``//`` and ``/* */`` comments while keeping ``https://`` intact."""
    out: list[str] = []
    i = 0
    n = len(text)
    while i < n:
        ch = text[i]
        if ch == "/" and i + 1 < n:
            nxt = text[i + 1]
            if nxt == "/":
                # Keep the scheme separator of URLs like https://host
                if i >= 2 and text[i - 2] == ":" and text[i - 3] == "p" and text[i - 4] == "t":
                    out.append("//")
                    i += 2
                    continue
                j = text.find("\n", i)
                if j < 0:
                    break
                out.append("\n")
                i = j + 1
                continue
            if nxt == "*":
                j = text.find("*/", i + 2)
                if j < 0:
                    break
                out.append(" ")
                i = j + 2
                continue
        out.append(ch)
        i += 1
    return "".join(out)


def _extract_object(text: str) -> str:
    """Return the first top-level ``{...}`` block of a JS file."""
    cleaned = _strip_comments(text)
    start = cleaned.find("{")
    if start < 0:
        raise ValueError("no object literal found in index file")
    depth = 0
    quote: str | None = None
    i = start
    while i < len(cleaned):
        ch = cleaned[i]
        if quote:
            if ch == "\\":
                i += 1
            elif ch == quote:
                quote = None
        elif ch in "\"'`":
            quote = ch
        elif ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                return cleaned[start : i + 1]
        i += 1
    raise ValueError("unterminated object literal in index file")


def _js_to_json(raw: str) -> str:
    """Convert a loose JS object literal into strict JSON."""
    # Strip line comments but keep URLs intact (only strip "//" when not part of a scheme).
    raw = re.sub(r"(?<!:)//[^\n]*", "", raw)
    raw = re.sub(r"/\*.*?\*/", "", raw, flags=re.DOTALL)
    # Quote unquoted keys.
    raw = re.sub(r"([{,]\s*)([A-Za-z_$][A-Za-z0-9_$]*)\s*:", r'\1"\2":', raw)
    # Single-quoted strings -> double quoted.
    raw = re.sub(r"'([^'\\]*(?:\\.[^'\\]*)*)'", lambda m: json.dumps(m.group(1)), raw)
    # Trailing commas.
    raw = re.sub(r",(\s*[}\]])", r"\1", raw)
    return raw


def _to_int(value: Any, fallback: int) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return fallback


@register
class PersianHiveSource(BaseSource):
    key = "persianhive"
    name = "PersianHive"
    base_url = "https://persianhive.com"
    default_type = MediaType.MOVIE

    def __init__(self) -> None:
        super().__init__()
        self._index: dict[str, list[dict]] | None = None

    # ------------------------------------------------------------------ #
    def _load_index(self) -> dict[str, list[dict]]:
        if self._index is not None:
            return self._index
        try:
            text = INDEX_PATH.read_text(encoding="utf-8")
        except OSError:
            self._index = {"movies": [], "series": []}
            return self._index
        try:
            data = json.loads(_extract_object(text))
        except ValueError:
            try:
                data = json.loads(_js_to_json(_extract_object(text)))
            except ValueError:
                data = {}
        self._index = {
            "movies": list(data.get("movies") or []),
            "series": list(data.get("series") or []),
        }
        return self._index

    @staticmethod
    def _match(item: dict, query: str) -> bool:
        words = normalize_title(query).split()
        haystack = f"{normalize_title(item.get('n'))} {normalize_title(item.get('s'))}"
        if not words:
            return False
        if all(word in haystack for word in words):
            return True
        compact_query = "".join(words)
        return compact_query in haystack.replace(" ", "")

    async def _search(self, query: str, limit: int) -> list[SearchResult]:
        index = self._load_index()
        out: list[SearchResult] = []
        for item in index["series"]:
            if self._match(item, query):
                out.append(
                    SearchResult(
                        source=self.key,
                        media_type=MediaType.SERIES,
                        title=item.get("n") or item.get("s") or "",
                        url=f"{self.base_url}/series/{item.get('s')}",
                        poster=self._abs(item.get("p")) if item.get("p") else None,
                        extra={"slug": item.get("s")},
                    )
                )
        for item in index["movies"]:
            if self._match(item, query):
                out.append(
                    SearchResult(
                        source=self.key,
                        media_type=MediaType.MOVIE,
                        title=item.get("n") or item.get("s") or "",
                        url=f"{self.base_url}/movie/{item.get('s')}",
                        poster=self._abs(item.get("p")) if item.get("p") else None,
                        extra={"slug": item.get("s")},
                    )
                )
        return out[: limit * 2]

    async def _detail(self, result: SearchResult) -> MediaDetail:
        index = self._load_index()
        slug = result.extra.get("slug")
        bucket = "series" if result.media_type is MediaType.SERIES else "movies"
        item = next((i for i in index[bucket] if i.get("s") == slug), None)
        if item is None:
            return MediaDetail(
                source=self.key,
                media_type=result.media_type,
                title=result.title,
                url=result.url,
                note="این عنوان در ایندکس موجود نیست.",
            )

        if result.media_type is MediaType.SERIES:
            episodes_raw = item.get("e") or []
            parsed: list[tuple[int, str]] = []
            for entry in episodes_raw:
                if isinstance(entry, (list, tuple)) and len(entry) >= 2:
                    parsed.append((_to_int(entry[0], len(parsed) + 1), str(entry[1])))
            parsed.sort(key=lambda x: x[0])

            season = Season(number=1, title="فصل 1")
            links: list[MediaLink] = []
            for number, raw_url in parsed:
                url = self._full_url(raw_url)
                link = MediaLink(
                    url=url,
                    label=f"قسمت {number}",
                    kind="stream",
                    referer=REFERER,
                    note="HLS (کیفیت تطبیقی)" if ".m3u8" in url.lower() else None,
                )
                season.episodes.append(
                    Episode(number=number, title=f"قسمت {number}", url=url, links=[link])
                )
                links.append(link)
            return MediaDetail(
                source=self.key,
                media_type=MediaType.SERIES,
                title=result.title,
                url=result.url,
                poster=result.poster,
                seasons=[season] if season.episodes else [],
                links=links,
            )

        raw = str(item.get("u") or "")
        url = self._full_url(raw)
        links = []
        if url:
            links.append(
                MediaLink(
                    url=url,
                    label=guess_quality(url) or "پخش آنلاین",
                    quality=guess_quality(url),
                    kind="stream" if ".m3u8" in url.lower() else "download",
                    referer=REFERER if "persianhive" in url.lower() else None,
                )
            )
        return MediaDetail(
            source=self.key,
            media_type=MediaType.MOVIE,
            title=result.title,
            url=result.url,
            poster=result.poster,
            links=links,
        )

    @staticmethod
    def _full_url(raw: str) -> str:
        if not raw:
            return ""
        if raw.startswith("http://") or raw.startswith("https://"):
            return raw
        return "https://" + raw.lstrip("/")
