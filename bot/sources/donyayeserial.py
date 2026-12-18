"""DonyayeSerial — donyayeserial.com (WordPress + FlexMoviez theme, live search)."""

from __future__ import annotations

import json
import re

from ..models import Episode, MediaDetail, MediaLink, MediaType, SearchResult, Season
from ..utils import (
    classify_link,
    extract_media_urls,
    guess_quality,
    html,
    strip_tags,
    uniq,
)
from .base import BaseSource, register

ENTRY_URL = "https://donyayeserial.com/"
BASE = "https://donyayeserial-new1.top"

# Domains the site's own footer script rewrites at runtime.
CDN_REWRITES = (
    "iran-onemovies-dcenter.com",
    "varzeshha3-uploader.top",
    "irankala-dlhost-th.top",
    "digi-kala-center-vip.top",
)
CDN_TARGET = "fardadkhodro-host.top"

SE_PATTERN = re.compile(r"s(\d{1,2})[.\s_-]?e(\d{1,3})(?!\d)", re.IGNORECASE)


@register
class DonyayeSerialSource(BaseSource):
    key = "donyayeserial"
    name = "DonyayeSerial"
    base_url = BASE
    default_type = MediaType.MOVIE

    async def _init_session(self) -> str:
        """Load the home page, solve the anti-bot cookie and grab the nonce."""
        cached = await self._cache.get("nonce")
        if cached:
            return cached

        page = await self._fetch(ENTRY_URL, timeout=20)
        if "418" in page[:200] or "_dgjsc" in page:
            m = re.search(r"_dgjsc=([^;\"'\s]+)", page)
            if m:
                self.session.cookie_jar.update_cookies(
                    {"_dgjsc": m.group(1)}, response_url=self._abs(ENTRY_URL)
                )
                page = await self._fetch(ENTRY_URL, timeout=20)

        # Follow the redirect to the active domain.
        m = re.search(r'location\.href\s*=\s*["\'](https?://[^"\']+)', page)
        if m:
            page = await self._fetch(m.group(1), timeout=20)

        nonce = ""
        m = re.search(r"ajax_public_OBJ\s*=\s*(\{.*?\})", page, re.DOTALL)
        if m:
            try:
                nonce = json.loads(m.group(1)).get("nonce", "")
            except Exception:
                nonce = ""
        await self._cache.set("nonce", nonce, ttl=900)
        return nonce

    async def _search(self, query: str, limit: int) -> list[SearchResult]:
        nonce = await self._init_session()
        page = await self._fetch(
            f"{self.base_url}/wp-admin/admin-ajax.php",
            params={"action": "live_func", "nonce": nonce, "keyword": query},
            headers={"X-Requested-With": "XMLHttpRequest", "Referer": self.base_url + "/"},
            timeout=20,
        )
        out: list[SearchResult] = []
        seen: set[str] = set()
        pattern = re.compile(
            r"<a[^>]*href=[\"'](https?://[^\"']+)[\"'][^>]*class=[\"'][^\"']*itemFetched[^\"']*[\"']"
            r"[^>]*>(.*?)</a>",
            re.IGNORECASE | re.DOTALL,
        )
        for m in pattern.finditer(page):
            url = m.group(1)
            if url in seen:
                continue
            seen.add(url)
            title = self._title_from(m.group(0)) or url.rstrip("/").rsplit("/", 1)[-1]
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

        if not out:
            for m in re.finditer(
                r'href=[\"\'](https?://[^\"\']+/(?:series|movies?)/[^\"\']+)[\"\']', page, re.I
            ):
                url = m.group(1)
                if url in seen:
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
    def _title_from(fragment: str) -> str:
        m = re.search(r"title=[\"']([^\"']+)[\"']", fragment, re.I)
        if m:
            return html.unescape(m.group(1)).strip()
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
            url = self.rewrite_cdn(url)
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
                    note=url.split("/")[2] if "://" in url else None,
                )
            )
        return links

    @staticmethod
    def rewrite_cdn(url: str) -> str:
        """Apply the domain replacements the site's own footer script performs."""
        for old in CDN_REWRITES:
            url = url.replace(old, CDN_TARGET)
        url = url.replace("http://serialblog.net", "https://serialblog.net")
        url = url.replace("https://serialblog.net", "https://serialblog1.top")
        return url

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
