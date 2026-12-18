"""FarsiLand — farsiland.com (WordPress + DooPlay child theme, POST /get/)."""

from __future__ import annotations

import re

from ..models import Episode, MediaDetail, MediaLink, MediaType, SearchResult, Season
from ..utils import (
    extract_media_urls,
    guess_quality,
    html,
    strip_tags,
    uniq,
)
from .base import BaseSource, register

BASE = "https://farsiland.com"

FILEID_RE = re.compile(
    r"name=[\"']fileid[\"'][^>]*value=[\"']([^\"']+)[\"']"
    r"|value=[\"']([^\"']+)[\"'][^>]*name=[\"']fileid[\"']",
    re.IGNORECASE,
)


@register
class FarsiLandSource(BaseSource):
    key = "farsiland"
    name = "FarsiLand"
    base_url = BASE
    default_type = MediaType.MOVIE

    async def _search(self, query: str, limit: int) -> list[SearchResult]:
        page = await self._fetch(f"{BASE}/", params={"s": query}, timeout=20)
        out: list[SearchResult] = []
        seen: set[str] = set()

        pattern = re.compile(
            r'href=[\"\'](https?://farsiland\.com/(?:movies|tvshows)/[^\"\'?#]+/?)[\"\']'
            r"(?:[^>]*title=[\"']([^\"']*)[\"'])?",
            re.IGNORECASE,
        )
        for m in pattern.finditer(page):
            url = html.unescape(m.group(1))
            if url in seen:
                continue
            seen.add(url)
            title = html.unescape(m.group(2) or "").strip()
            if not title:
                title = self._title_from_card(page, url)
            out.append(
                SearchResult(
                    source=self.key,
                    media_type=self._guess_type(url, title),
                    title=title or url.rstrip("/").rsplit("/", 1)[-1].replace("-", " ").title(),
                    url=url,
                )
            )
            if len(out) >= limit:
                break

        if not out:
            for m in re.finditer(
                r'href=[\"\'](/(?:movies|tvshows)/[^\"\'?#]+/?)[\"\']', page, re.I
            ):
                url = self._abs(html.unescape(m.group(1)))
                if url in seen:
                    continue
                seen.add(url)
                out.append(
                    SearchResult(
                        source=self.key,
                        media_type=self._guess_type(url, ""),
                        title=url.rstrip("/").rsplit("/", 1)[-1].replace("-", " ").title(),
                        url=url,
                    )
                )
                if len(out) >= limit:
                    break
        return out

    @staticmethod
    def _title_from_card(page: str, url: str) -> str:
        """Grab the anchor text / title attribute near a result link."""
        idx = page.find(url)
        if idx < 0:
            return ""
        window = page[max(0, idx - 400): idx + 900]
        m = re.search(r"title=[\"']([^\"']+)[\"']", window, re.I)
        if m:
            return html.unescape(m.group(1)).strip()
        m = re.search(r">\s*([^<>]{2,80}?)\s*<", window)
        if m:
            text = strip_tags(m.group(1))
            if text and not text.startswith("http"):
                return text
        return ""

    async def _detail(self, result: SearchResult) -> MediaDetail:
        page = await self._fetch(result.url, timeout=25)

        if result.media_type is MediaType.SERIES:
            seasons, episode_links = await self._parse_series(page)
            return MediaDetail(
                source=self.key,
                media_type=MediaType.SERIES,
                title=result.title,
                url=result.url,
                seasons=seasons,
                links=episode_links,
            )

        links = await self._resolve_fileids(page, result.url)
        return MediaDetail(
            source=self.key,
            media_type=MediaType.MOVIE,
            title=result.title,
            url=result.url,
            links=links,
        )

    async def _parse_series(self, page: str) -> tuple[list[Season], list[MediaLink]]:
        slugs = uniq(
            m.group(1)
            for m in re.finditer(r'href=[\"\']([^\"\']*?/episodes/[a-z0-9\-]+/?)[\"\']', page, re.I)
        )
        seasons: dict[int, Season] = {}
        flat: list[MediaLink] = []
        for idx, slug in enumerate(slugs, start=1):
            url = self._abs(html.unescape(slug))
            number = self._episode_number(url, idx)
            season_no = 1
            m = re.search(r"season[-_ ]?(\d+)", url, re.I)
            if m:
                season_no = int(m.group(1))
            season = seasons.setdefault(season_no, Season(number=season_no, title=f"فصل {season_no}"))
            season.episodes.append(
                Episode(number=number, title=f"قسمت {number}", url=url)
            )
            flat.append(MediaLink(url=url, label=f"قسمت {number}", kind="episode"))
        return list(seasons.values()), flat

    @staticmethod
    def _episode_number(url: str, fallback: int) -> int:
        m = re.search(r"(?:ep|episode)[-_ ]?(\d+)", url, re.I)
        if m:
            return int(m.group(1))
        return fallback

    async def _resolve_fileids(self, page: str, referer: str) -> list[MediaLink]:
        """Each quality is a form; POST /get/ with its fileid to get the MP4."""
        ids: list[str] = []
        for m in FILEID_RE.finditer(page):
            value = m.group(1) or m.group(2)
            if value and value not in ids:
                ids.append(value)
        if not ids:
            return []

        links: list[MediaLink] = []
        for fileid in ids[:8]:
            try:
                body = await self._fetch(
                    f"{BASE}/get/",
                    method="POST",
                    data={"fileid": fileid},
                    headers={"Referer": referer},
                    timeout=20,
                )
            except Exception:
                continue
            for raw in uniq(extract_media_urls(body)):
                url = html.unescape(raw)
                if "farsiland" not in url:
                    continue
                quality = guess_quality(url)
                name = url.rsplit("/", 1)[-1].split("?")[0]
                links.append(
                    MediaLink(
                        url=url,
                        label=quality or name[:38],
                        quality=quality,
                        kind="download",
                        note="MP4",
                    )
                )
        return links
