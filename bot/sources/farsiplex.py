"""FarsiPlex — farsiplex.com (WordPress + DooPlay, dooplayer/v2 REST)."""

from __future__ import annotations

import json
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

BASE = "https://farsiplex.com"

EPISODE_RE = re.compile(
    r"class=[\"']numerando[\"'][^>]*>\s*(\d+)\s*[-–]\s*(\d+)\s*<[\s\S]{0,400}?"
    r"href=[\"']([^\"']*/episode/([a-z0-9\-]+)/?)[\"'][^>]*>([^<]*)<",
    re.IGNORECASE,
)


@register
class FarsiPlexSource(BaseSource):
    key = "farsiplex"
    name = "FarsiPlex"
    base_url = BASE
    default_type = MediaType.MOVIE

    async def _search(self, query: str, limit: int) -> list[SearchResult]:
        page = await self._fetch(f"{BASE}/", params={"s": query}, timeout=20)
        out: list[SearchResult] = []
        seen: set[str] = set()

        pattern = re.compile(
            r'href=[\"\'](?:https?://[^\"\'/]+)?/(movie|tvshow)/([a-z0-9][a-z0-9\-]*)/?[\"\']',
            re.IGNORECASE,
        )
        for m in pattern.finditer(page):
            kind, slug = m.group(1), m.group(2)
            if slug in ("page", "feed"):
                continue
            url = f"{BASE}/{kind}/{slug}/"
            if url in seen:
                continue
            seen.add(url)
            title = self._title_for(page, url, slug)
            mtype = MediaType.SERIES if kind == "tvshow" else MediaType.MOVIE
            out.append(
                SearchResult(
                    source=self.key,
                    media_type=mtype,
                    title=title,
                    url=url,
                    extra={"slug": slug, "kind": kind},
                )
            )
            if len(out) >= limit:
                break
        return out

    @staticmethod
    def _title_for(page: str, url: str, slug: str) -> str:
        idx = page.find(url)
        if idx >= 0:
            window = page[max(0, idx - 500): idx + 700]
            m = re.search(r'alt=[\"\']([^\"\']+)[\"\']', window, re.I)
            if m and m.group(1).strip():
                return html.unescape(m.group(1)).strip()
            m = re.search(r"title=[\"']([^\"']+)[\"']", window, re.I)
            if m and m.group(1).strip():
                return html.unescape(m.group(1)).strip()
        clean = re.sub(r"-\d{4}$", "", slug)
        return clean.replace("-", " ").title()

    async def _detail(self, result: SearchResult) -> MediaDetail:
        page = await self._fetch(result.url, timeout=25)

        if result.media_type is MediaType.SERIES:
            seasons = self._parse_episodes(page)
            return MediaDetail(
                source=self.key,
                media_type=MediaType.SERIES,
                title=result.title,
                url=result.url,
                seasons=seasons,
            )

        links = await self._player_files(page, "movie")
        return MediaDetail(
            source=self.key,
            media_type=MediaType.MOVIE,
            title=result.title,
            url=result.url,
            links=links,
        )

    def _parse_episodes(self, page: str) -> list[Season]:
        seasons: dict[int, Season] = {}
        seen: set[str] = set()
        for m in EPISODE_RE.finditer(page):
            season_no, ep_no, url, slug, title = int(m.group(1)), int(m.group(2)), m.group(3), m.group(4), m.group(5)
            if slug in seen:
                continue
            seen.add(slug)
            season = seasons.setdefault(season_no, Season(number=season_no, title=f"فصل {season_no}"))
            season.episodes.append(
                Episode(
                    number=ep_no,
                    title=strip_tags(title) or f"قسمت {ep_no}",
                    url=url if url.startswith("http") else urljoin(BASE + "/", url),
                )
            )
        return [seasons[k] for k in sorted(seasons)]

    async def _player_files(self, page: str, kind: str) -> list[MediaLink]:
        """Walk dooplayer/v2 servers and collect the direct media URLs."""
        post_id = self._post_id(page)
        if not post_id:
            return []
        links: list[MediaLink] = []
        for n in range(1, 6):
            try:
                data = await self._fetch_json(
                    f"{BASE}/wp-json/dooplayer/v2/{post_id}/{kind}/{n}", timeout=15
                )
            except Exception:
                break
            if not isinstance(data, dict):
                break
            embed = data.get("embed_url") or ""
            if not embed:
                break
            embed = urljoin(BASE + "/", embed)
            host = (urlparse(embed).hostname or "").lower()
            base_host = (urlparse(BASE).hostname or "").lower()
            if host != base_host:
                continue
            try:
                embed_page = await self._fetch(embed, timeout=15)
            except Exception:
                continue
            for url in self._files_from_embed(embed_page, embed):
                if url in (lk.url for lk in links):
                    continue
                quality = guess_quality(url)
                links.append(
                    MediaLink(
                        url=url,
                        label=quality or "پخش آنلاین",
                        quality=quality,
                        kind="stream" if ".m3u8" in url.lower() else "download",
                    )
                )
        return links

    @staticmethod
    def _post_id(page: str) -> str:
        for pattern in (r"postid-(\d+)", r"data-post=[\"'](\d+)[\"']", r"data-id=[\"'](\d+)[\"']"):
            m = re.search(pattern, page, re.I)
            if m:
                return m.group(1)
        return ""

    @staticmethod
    def _files_from_embed(embed_page: str, embed_url: str) -> list[str]:
        found: list[str] = []
        m = re.search(r'"file2?"\s*:\s*"((?:[^"\\]|\\.)+)"', embed_page)
        if m:
            try:
                value = json.loads(f'"{m.group(1)}"')
            except Exception:
                value = ""
            if value.startswith("http"):
                found.append(value)
        if not found:
            m = re.search(r"[?&]source=([^&\"]+)", embed_url)
            if m:
                from urllib.parse import unquote

                value = unquote(m.group(1))
                if value.startswith("http"):
                    found.append(value)
        if not found:
            found.extend(extract_media_urls(embed_page))
        return uniq(found)
