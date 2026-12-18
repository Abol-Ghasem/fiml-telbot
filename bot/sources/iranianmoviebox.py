"""IranianMovieBox — MasVideos WordPress site (iranianmoviebox.com).

Same architecture as FarsiHub but a different catalogue domain.
"""

from __future__ import annotations

import re

from ..models import MediaDetail, MediaLink, MediaType, SearchResult
from ..utils import extract_media_urls
from .base import register
from .farsihub import FarsiHubSource

ENTRY_URL = "https://persiamovbox.com/persianmoviesbox-3/"


@register
class IranianMovieBoxSource(FarsiHubSource):
    key = "iranianmoviebox"
    name = "IranianMovieBox"
    base_url = "https://ispanechannel.it.com"
    default_type = MediaType.MOVIE

    async def _active_domain(self) -> str:
        cached = await self._cache.get("domain")
        if cached:
            return cached
        domain = self.base_url
        try:
            text = await self._fetch(ENTRY_URL, timeout=15)
            m = re.search(r"https?://([a-z0-9.-]+\.[a-z]{2,})/", text, re.I)
            if m and "persiamovbox" not in m.group(1) and "iranianmoviebox" not in m.group(1):
                domain = "https://" + m.group(1)
        except Exception:
            pass
        await self._cache.set("domain", domain, ttl=3600)
        return domain

    async def _detail(self, result: SearchResult) -> MediaDetail:
        detail = await super()._detail(result)
        if detail.media_type is MediaType.MOVIE and not detail.links:
            # Some pages expose the MP4 only in the episode-style markup.
            pass
        return detail

    def _links_from_page(self, html_text: str) -> list[MediaLink]:
        urls = extract_media_urls(html_text)
        links: list[MediaLink] = []
        for url in urls:
            if "farsicdn.co" not in url:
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
