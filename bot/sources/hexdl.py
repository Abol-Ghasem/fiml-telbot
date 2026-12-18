"""HexDL — hexdl.com (WordPress + hexdl/v1 REST, media on h3x.ir / gapfilm.ir)."""

from __future__ import annotations

import re

from ..models import Episode, MediaDetail, MediaLink, MediaType, SearchResult, Season
from ..utils import (
    classify_link,
    guess_quality,
    html,
    is_iran_only,
    uniq,
)
from .base import BaseSource, register

BASE = "https://hexdl.com"

SE_PATTERN = re.compile(r"s(\d{1,2})[.\s_-]?e(\d{1,3})(?!\d)", re.IGNORECASE)


class HexDLAvailable(Exception):
    """The LiteSpeed bot-verification page was returned."""


@register
class HexDLSource(BaseSource):
    key = "hexdl"
    name = "HexDL"
    base_url = BASE
    default_type = MediaType.MOVIE

    async def _search(self, query: str, limit: int) -> list[SearchResult]:
        data = await self._fetch_json(
            f"{BASE}/wp-json/hexdl/v1/search", params={"q": query, "limit": limit}, timeout=20
        )
        items = data.get("items") if isinstance(data, dict) else data
        out: list[SearchResult] = []
        for item in items or []:
            if not isinstance(item, dict):
                continue
            url = item.get("url") or item.get("link") or ""
            if not url:
                continue
            url = url if url.startswith("http") else BASE + url
            title = item.get("title") or item.get("name") or ""
            out.append(
                SearchResult(
                    source=self.key,
                    media_type=self._guess_type(url, title),
                    title=html.unescape(str(title)).strip(),
                    url=url,
                    year=str(item.get("year")) if item.get("year") else None,
                    poster=item.get("image") or item.get("poster"),
                    imdb_id=item.get("imdb_id") or item.get("imdb"),
                )
            )
        return out

    async def _detail(self, result: SearchResult) -> MediaDetail:
        page = await self._fetch(result.url, timeout=25)
        links = self._extract_links(page)

        if result.media_type is MediaType.SERIES:
            seasons = self._group_episodes(links)
            if seasons:
                return MediaDetail(
                    source=self.key,
                    media_type=MediaType.SERIES,
                    title=result.title,
                    url=result.url,
                    year=result.year,
                    poster=result.poster,
                    imdb_id=result.imdb_id,
                    seasons=seasons,
                    links=links,
                )

        return MediaDetail(
            source=self.key,
            media_type=result.media_type,
            title=result.title,
            url=result.url,
            year=result.year,
            poster=result.poster,
            imdb_id=result.imdb_id,
            links=links,
        )

    def _extract_links(self, page: str) -> list[MediaLink]:
        links: list[MediaLink] = []
        # h3x.ir hosts both direct files and gapfilm gateway URLs.
        candidates = uniq(
            m.group(0)
            for m in re.finditer(r"https?://h3x\.ir/[^\"'\s<>\\]+", page, re.IGNORECASE)
        )
        for url in candidates:
            url = html.unescape(url).rstrip("\\\"',;")
            if "gapfilm.ir" in url:
                quality = self._quality_from_gap(url)
                links.append(
                    MediaLink(
                        url=url,
                        label=quality or "دانلود",
                        quality=quality,
                        kind="download",
                        note="GapFilm",
                    )
                )
                continue
            if not re.search(r"\.(mp4|mkv|m3u8)(\?|$)", url, re.I):
                continue
            if is_iran_only(url):
                continue
            quality = guess_quality(url)
            dub, soft = classify_link(url)
            name = url.rsplit("/", 1)[-1].split("?")[0]
            links.append(
                MediaLink(
                    url=url,
                    label=quality or name[:38],
                    quality=quality,
                    kind="download",
                    dub=dub,
                    subtitle="سافت‌ساب" if soft else None,
                )
            )
        return links

    @staticmethod
    def _quality_from_gap(url: str) -> str | None:
        m = re.search(r"[?&]quality=(\d+)", url)
        if not m:
            return None
        return {
            "1080": "1080p",
            "720": "720p",
            "480": "480p",
            "360": "360p",
            "240": "240p",
        }.get(m.group(1))

    def _group_episodes(self, links: list[MediaLink]) -> list[Season]:
        seasons: dict[int, list] = {}
        for link in links:
            m = SE_PATTERN.search(link.url)
            if not m:
                continue
            seasons.setdefault(int(m.group(1)), []).append((int(m.group(2)), link))
        out: list[Season] = []
        for season_no in sorted(seasons):
            season = Season(number=season_no, title=f"فصل {season_no}")
            for ep_no, link in sorted(seasons[season_no], key=lambda x: x[0]):
                season.episodes.append(
                    Episode(number=ep_no, title=f"قسمت {ep_no}", url=link.url, links=[link])
                )
            out.append(season)
        return out
