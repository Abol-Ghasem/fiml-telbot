"""FarsiHub — MasVideos WordPress site (farsihub.com -> active catalogue domain).

The public domain rotates to an active catalogue domain; we discover it from the
entry page and cache it for a while.
"""

from __future__ import annotations

import re

from ..models import Episode, MediaDetail, MediaLink, MediaType, SearchResult, Season
from ..utils import extract_media_urls, html, uniq
from .base import BaseSource, register

ENTRY_URL = "https://farsihubby.com/farshubs/"


@register
class FarsiHubSource(BaseSource):
    key = "farsihub"
    name = "FarsiHub"
    base_url = "https://monclerjakkejacket.com"
    default_type = MediaType.MOVIE

    async def _active_domain(self) -> str:
        """Resolve the currently active catalogue domain."""
        cached = await self._cache.get("domain")
        if cached:
            return cached
        domain = self.base_url
        try:
            text = await self._fetch(ENTRY_URL, timeout=15)
            m = re.search(r"https?://([a-z0-9.-]+\.[a-z]{2,})/f?arshubs?/?", text, re.I)
            if not m:
                m = re.search(r'https?://([a-z0-9.-]+\.[a-z]{2,})[^"\'\s<>]*', text, re.I)
            if m and m.group(1) not in ("farsihub.com", "farsihubby.com"):
                domain = "https://" + m.group(1)
        except Exception:
            pass
        await self._cache.set("domain", domain, ttl=3600)
        return domain

    async def _wp(self, endpoint: str, params: dict) -> list[dict]:
        domain = await self._active_domain()
        url = f"{domain}/wp-json/wp/v2/{endpoint}"
        try:
            data = await self._fetch_json(url, params=params, timeout=20)
        except Exception:
            # Fall back to the configured domain when discovery failed.
            url = f"{self.base_url}/wp-json/wp/v2/{endpoint}"
            data = await self._fetch_json(url, params=params, timeout=20)
        return data if isinstance(data, list) else []

    async def _search(self, query: str, limit: int) -> list[SearchResult]:
        out: list[SearchResult] = []
        seen: set[str] = set()

        # Unified search endpoint gives both movies and shows.
        try:
            items = await self._wp("search", {"search": query, "per_page": limit})
            for item in items:
                url = item.get("url") or ""
                if not url or url in seen:
                    continue
                seen.add(url)
                subtype = (item.get("subtype") or "").lower()
                mtype = (
                    MediaType.SERIES
                    if subtype in ("tv_show", "tvshow", "series")
                    else MediaType.MOVIE
                )
                out.append(
                    SearchResult(
                        source=self.key,
                        media_type=mtype,
                        title=html.unescape(item.get("title") or "").strip(),
                        url=url,
                        extra={"id": item.get("id")},
                    )
                )
        except Exception:
            pass

        # Also query the dedicated post types in case the unified search missed.
        for endpoint, mtype in (("movie", MediaType.MOVIE), ("tv_show", MediaType.SERIES)):
            if len(out) >= limit:
                break
            try:
                items = await self._wp(
                    endpoint, {"search": query, "per_page": limit, "_fields": "id,title,link"}
                )
            except Exception:
                continue
            for item in items:
                url = item.get("link") or ""
                if not url or url in seen:
                    continue
                seen.add(url)
                out.append(
                    SearchResult(
                        source=self.key,
                        media_type=mtype,
                        title=html.unescape(self._render_title(item)).strip(),
                        url=url,
                        extra={"id": item.get("id")},
                    )
                )
        return out[: limit * 2]

    async def _detail(self, result: SearchResult) -> MediaDetail:
        domain = await self._active_domain()
        html_text = await self._fetch(result.url, timeout=20)

        if result.media_type is MediaType.SERIES:
            seasons, episodes = await self._parse_series(html_text, domain)
            return MediaDetail(
                source=self.key,
                media_type=MediaType.SERIES,
                title=result.title,
                url=result.url,
                poster=result.poster,
                imdb_id=result.imdb_id,
                seasons=seasons,
                links=episodes,
            )

        links = self._links_from_page(html_text)
        return MediaDetail(
            source=self.key,
            media_type=MediaType.MOVIE,
            title=result.title,
            url=result.url,
            poster=result.poster,
            imdb_id=result.imdb_id,
            links=links,
        )

    async def _parse_series(self, html_text: str, domain: str) -> tuple[list[Season], list[MediaLink]]:
        """Collect episode links; group them into seasons when possible."""
        pattern = re.compile(
            r"https?://" + re.escape(domain) + r"/episode/([a-z0-9\-]+)/?", re.I
        )
        slugs = uniq(m.group(1) for m in pattern.finditer(html_text))

        # Fallback: relative /episode/ links.
        if not slugs:
            slugs = uniq(
                m.group(1) for m in re.finditer(r"/episode/([a-z0-9\-]+)/?", html_text, re.I)
            )

        seasons: dict[int, Season] = {}
        flat: list[MediaLink] = []
        for idx, slug in enumerate(slugs, start=1):
            num = self._episode_number(slug, idx)
            season_no = self._season_number(slug)
            season = seasons.setdefault(season_no, Season(number=season_no, title=f"فصل {season_no}"))
            ep = Episode(number=num, title=f"قسمت {num}", url=f"{domain}/episode/{slug}/")
            season.episodes.append(ep)
            flat.append(MediaLink(url=ep.url, label=f"قسمت {num}", kind="episode"))
        return list(seasons.values()), flat

    @staticmethod
    def _episode_number(slug: str, fallback: int) -> int:
        m = re.search(r"(?:part|episode|ep)[-._ ]?(\d+)", slug, re.I)
        if m:
            return int(m.group(1))
        m = re.search(r"-(\d+)$", slug)
        if m:
            return int(m.group(1))
        return fallback

    @staticmethod
    def _season_number(slug: str) -> int:
        m = re.search(r"(?:season|s)[-._ ]?(\d+)", slug, re.I)
        if m:
            return int(m.group(1))
        return 1

    def _links_from_page(self, html_text: str) -> list[MediaLink]:
        urls = extract_media_urls(html_text)
        links: list[MediaLink] = []
        for url in urls:
            if "stream.farsicdn.co" not in url:
                continue
            links.append(
                MediaLink(
                    url=url,
                    label="لینک ویدیو",
                    quality="720p",
                    kind="stream",
                    note="MP4 مستقیم",
                )
            )
        return links
