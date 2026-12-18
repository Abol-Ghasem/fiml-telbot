"""Film2Media (f2mb) — www.f2mb.top (WordPress + Meilisearch quick-search)."""

from __future__ import annotations

import re

from ..models import Episode, MediaDetail, MediaLink, MediaType, SearchResult, Season
from ..utils import (
    classify_link,
    extract_media_urls,
    guess_quality,
    html,
    uniq,
)
from .base import BaseSource, register

BASE = "https://www.f2mb.top"

SE_PATTERN = re.compile(r"s(\d{1,2})[.\s_-]?e(\d{1,3})(?!\d)", re.IGNORECASE)


@register
class F2MBSource(BaseSource):
    key = "f2mb"
    name = "Film2Media"
    base_url = BASE
    default_type = MediaType.MOVIE

    async def _search(self, query: str, limit: int) -> list[SearchResult]:
        data = await self._fetch_json(
            f"{BASE}/quick-search",
            method="POST",
            data={"q": query, "sort": "modified_at:desc"},
            headers={"X-Requested-With": "XMLHttpRequest", "Referer": BASE + "/"},
            timeout=20,
        )
        items = data if isinstance(data, list) else (data.get("items") if isinstance(data, dict) else [])
        out: list[SearchResult] = []
        for item in items or []:
            if not isinstance(item, dict):
                continue
            rel = item.get("url") or ""
            if not rel:
                continue
            url = rel if rel.startswith("http") else BASE + rel
            title = item.get("title") or item.get("title_fa") or ""
            out.append(
                SearchResult(
                    source=self.key,
                    media_type=self._guess_type(url, title),
                    title=html.unescape(str(title)).strip(),
                    url=url,
                    year=str(item.get("year")) if item.get("year") else None,
                    poster=self._abs(item.get("image")) if item.get("image") else None,
                    imdb_id=item.get("imdb_id"),
                    extra={"post_id": item.get("post_id")},
                )
            )
            if len(out) >= limit:
                break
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
        for raw in uniq(extract_media_urls(page)):
            url = html.unescape(raw)
            if "abrtech.top" not in url and "f2m" not in url.lower():
                # keep only media hosts; ignore theme assets
                if not re.search(r"\.(mp4|mkv|m3u8)(\?|$)", url, re.I):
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
                    note="دوبله" if dub else None,
                )
            )
        return links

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
