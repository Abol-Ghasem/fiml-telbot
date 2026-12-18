"""DornaTV — dornatv1.top (WordPress + BartarTheme, signed parsdl/dldorna links)."""

from __future__ import annotations

import json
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

BASE = "https://dornatv1.top"

SE_PATTERN = re.compile(r"s(\d{1,2})[.\s_-]?e(\d{1,3})(?!\d)", re.IGNORECASE)


@register
class DornaTVSource(BaseSource):
    key = "dornatv"
    name = "DornaTV"
    base_url = BASE
    default_type = MediaType.MOVIE

    async def _nonce(self) -> str:
        cached = await self._cache.get("nonce")
        if cached:
            return cached
        page = await self._fetch(f"{BASE}/", timeout=20)
        m = re.search(r"ajax_var\s*=\s*(\{[^}]+\})", page)
        nonce = ""
        if m:
            try:
                nonce = json.loads(m.group(1)).get("nonce", "")
            except Exception:
                nonce = ""
        await self._cache.set("nonce", nonce, ttl=900)
        return nonce

    async def _search(self, query: str, limit: int) -> list[SearchResult]:
        nonce = await self._nonce()
        page = await self._fetch(
            f"{BASE}/wp-admin/admin-ajax.php",
            method="POST",
            data={"action": "ajaxSearch", "s": query, "nonce": nonce},
            headers={
                "X-Requested-With": "XMLHttpRequest",
                "Referer": BASE + "/",
            },
            timeout=20,
        )
        pattern = re.compile(
            r"<a[^>]*class=[\"'][^\"']*searchResultItem[^\"']*[\"'][^>]*"
            r"href=[\"']([^\"']+)[\"'][^>]*>(.*?)</a>",
            re.IGNORECASE | re.DOTALL,
        )
        out: list[SearchResult] = []
        seen: set[str] = set()
        for m in pattern.finditer(page):
            url = m.group(1).strip()
            if not url or url in seen:
                continue
            seen.add(url)
            title = ""
            tm = re.search(r"title=[\"']([^\"']+)[\"']", m.group(0), re.I)
            if tm:
                title = html.unescape(tm.group(1))
            if not title:
                title = self._title_from_html(m.group(2))
            out.append(
                SearchResult(
                    source=self.key,
                    media_type=self._guess_type(url, title),
                    title=title or url.rstrip("/").rsplit("/", 1)[-1],
                    url=url,
                )
            )
            if len(out) >= limit:
                break

        if not out:
            out = await self._search_fallback(query, limit)
        return out

    async def _search_fallback(self, query: str, limit: int) -> list[SearchResult]:
        """Older/alternate markup: scrape the standard search page."""
        try:
            page = await self._fetch(f"{BASE}/", params={"s": query}, timeout=20)
        except Exception:
            return []
        out: list[SearchResult] = []
        seen: set[str] = set()
        for m in re.finditer(r'href=[\"\'](https?://dornatv1\.top/[^\"\']+)[\"\']', page, re.I):
            url = m.group(1)
            if url in seen or "/wp-" in url or "/page/" in url:
                continue
            seen.add(url)
            title = url.rstrip("/").rsplit("/", 1)[-1].replace("-", " ").title()
            out.append(
                SearchResult(
                    source=self.key,
                    media_type=self._guess_type(url, title),
                    title=title,
                    url=url,
                )
            )
            if len(out) >= limit:
                break
        return out

    @staticmethod
    def _title_from_html(fragment: str) -> str:
        from ..utils import strip_tags

        m = re.search(r"<h[1-6][^>]*>(.*?)</h[1-6]>", fragment, re.I | re.DOTALL)
        if m:
            return strip_tags(m.group(1))
        return ""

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
                    seasons=seasons,
                    links=links,
                )

        return MediaDetail(
            source=self.key,
            media_type=result.media_type,
            title=result.title,
            url=result.url,
            links=links,
        )

    def _extract_links(self, page: str) -> list[MediaLink]:
        links: list[MediaLink] = []
        for raw in uniq(extract_media_urls(page)):
            url = html.unescape(raw)
            quality = guess_quality(url)
            dub, soft = classify_link(url)
            name = url.rsplit("/", 1)[-1].split("?")[0]
            label = quality or name[:38]
            note = None
            if "HardSub" in url or "hardsub" in url.lower():
                note = "چسبیده"
            elif "SoftSub" in url or "softsub" in url.lower():
                note = "سافت‌ساب"
            links.append(
                MediaLink(
                    url=url,
                    label=label,
                    quality=quality,
                    kind="download",
                    dub=dub,
                    subtitle="سافت‌ساب" if soft else ("چسبیده" if note == "چسبیده" else None),
                    note=note,
                )
            )
        return links

    def _group_episodes(self, links: list[MediaLink]) -> list[Season]:
        seasons: dict[int, list] = {}
        for link in links:
            m = SE_PATTERN.search(link.url)
            if not m:
                continue
            season_no = int(m.group(1))
            ep_no = int(m.group(2))
            seasons.setdefault(season_no, []).append((ep_no, link))
        result: list[Season] = []
        for season_no in sorted(seasons):
            season = Season(number=season_no, title=f"فصل {season_no}")
            for ep_no, link in sorted(seasons[season_no], key=lambda x: x[0]):
                season.episodes.append(
                    Episode(number=ep_no, title=f"قسمت {ep_no}", url=link.url, links=[link])
                )
            result.append(season)
        return result
