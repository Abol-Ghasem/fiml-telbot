"""Namakade — namakade.com (custom HTML theme, live search)."""

from __future__ import annotations

import re
from urllib.parse import urljoin, urlparse

from ..models import Episode, MediaDetail, MediaLink, MediaType, SearchResult, Season
from ..utils import (
    extract_media_urls,
    guess_quality,
    html,
    strip_tags,
    uniq,
)
from .base import BaseSource, register

BASE = "https://namakade.com"


@register
class NamakadeSource(BaseSource):
    key = "namakade"
    name = "Namakade"
    base_url = BASE
    default_type = MediaType.MOVIE

    async def _search(self, query: str, limit: int) -> list[SearchResult]:
        page = await self._fetch(
            f"{BASE}/search",
            params={"page": "livesearch", "searchField": query},
            timeout=20,
        )
        out: list[SearchResult] = []
        seen: set[str] = set()

        blocks = re.split(
            r"class=[\"'][^\"']*searchResultHold[^\"']*[\"']", page, flags=re.IGNORECASE
        )
        for block in blocks[1:]:
            href = re.search(r"<a\s[^>]*href=[\"']([^\"']+)[\"']", block, re.IGNORECASE)
            if not href:
                continue
            path = urlparse(urljoin(BASE + "/", html.unescape(href.group(1)))).path
            if not path or path == "/" or path in seen:
                continue
            seen.add(path)
            name_match = re.search(
                r"class=[\"'][^\"']*searchTxtHold[^\"']*[\"'][^>]*>([\s\S]*?)</div>",
                block,
                re.IGNORECASE,
            )
            name = strip_tags(name_match.group(1)) if name_match else ""
            mtype = MediaType.SERIES if re.match(r"^/(series|shows?)/", path, re.I) else MediaType.MOVIE
            out.append(
                SearchResult(
                    source=self.key,
                    media_type=mtype,
                    title=name or path.rstrip("/").rsplit("/", 1)[-1].replace("-", " ").title(),
                    url=BASE + path,
                    extra={"path": path},
                )
            )
            if len(out) >= limit:
                break
        return out

    async def _detail(self, result: SearchResult) -> MediaDetail:
        page = await self._fetch(result.url, timeout=25)

        if result.media_type is MediaType.SERIES:
            seasons, episodes = self._parse_series(page, result)
            return MediaDetail(
                source=self.key,
                media_type=MediaType.SERIES,
                title=result.title,
                url=result.url,
                seasons=seasons,
                links=episodes,
            )

        links = self._links_from(page)
        return MediaDetail(
            source=self.key,
            media_type=MediaType.MOVIE,
            title=result.title,
            url=result.url,
            links=links,
        )

    def _parse_series(self, page: str, result: SearchResult) -> tuple[list[Season], list[MediaLink]]:
        slugs = uniq(
            m.group(1)
            for m in re.finditer(
                r'href=[\"\']([^\"\']*?/episodes/[a-z0-9\-]+/?)[\"\']', page, re.IGNORECASE
            )
        )
        season = Season(number=1, title="فصل 1")
        flat: list[MediaLink] = []
        for idx, slug in enumerate(slugs, start=1):
            url = self._abs(html.unescape(slug))
            number = self._episode_number(slug, idx)
            season.episodes.append(
                Episode(number=number, title=f"قسمت {number}", url=url)
            )
            flat.append(MediaLink(url=url, label=f"قسمت {number}", kind="episode"))
        return ([season] if season.episodes else []), flat

    @staticmethod
    def _episode_number(slug: str, fallback: int) -> int:
        m = re.search(r"(\d+)$", slug)
        if m:
            return int(m.group(1))
        return fallback

    def _links_from(self, page: str) -> list[MediaLink]:
        links: list[MediaLink] = []
        for raw in uniq(extract_media_urls(page)):
            url = html.unescape(raw)
            quality = guess_quality(url)
            name = url.rsplit("/", 1)[-1].split("?")[0]
            links.append(
                MediaLink(
                    url=url,
                    label=quality or name[:38],
                    quality=quality,
                    kind="stream" if ".m3u8" in url.lower() else "download",
                )
            )
        return links
