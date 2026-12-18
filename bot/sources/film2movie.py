"""Film2Movie — film2movie.asia (WordPress + ftk.pw / salamcinama CDN)."""

from __future__ import annotations

import re

from ..models import MediaDetail, MediaLink, MediaType, SearchResult
from ..utils import (
    classify_link,
    extract_media_urls,
    guess_quality,
    html,
    is_iran_only,
    strip_tags,
)
from .base import BaseSource, register

BASE = "https://www.film2movie.asia"

# The site's TLS certificate for ftk.pw is expired; links are rewritten to http.
MEDIA_HOST_REWRITE = {
    "cdn.ftk.pw": "cdn.ftk.pw",
    "dl1.ftk.pw": "dl1.ftk.pw",
}

SE_PATTERN = re.compile(r"s(\d{1,2})[._ -]?e(\d{1,3})(?!\d)", re.IGNORECASE)


@register
class Film2MovieSource(BaseSource):
    key = "film2movie"
    name = "Film2Movie"
    base_url = BASE
    default_type = MediaType.MOVIE

    async def _search(self, query: str, limit: int) -> list[SearchResult]:
        data = await self._fetch_json(
            f"{BASE}/wp-json/wp/v2/posts",
            params={"search": query, "per_page": min(limit, 20), "_fields": "id,link,title"},
            timeout=20,
        )
        out: list[SearchResult] = []
        for item in data if isinstance(data, list) else []:
            title = html.unescape(self._render_title(item)).strip()
            is_series = "دانلود سریال" in title
            is_movie = "دانلود فیلم" in title
            if is_series:
                mtype = MediaType.SERIES
            elif is_movie:
                mtype = MediaType.MOVIE
            else:
                mtype = self._guess_type(item.get("link", ""), title)
            out.append(
                SearchResult(
                    source=self.key,
                    media_type=mtype,
                    title=title,
                    url=item.get("link") or "",
                    extra={"id": item.get("id")},
                )
            )
        return out

    async def _detail(self, result: SearchResult) -> MediaDetail:
        page = await self._fetch(result.url, timeout=25)
        imdb = None
        m = re.search(r"imdb\.com/title/(tt\d+)", page, re.I)
        if m:
            imdb = m.group(1)

        links = self._extract_links(page)

        # Series pages list all episodes in one page; group them by season.
        if result.media_type is MediaType.SERIES:
            seasons: dict[int, list] = {}
            for link in links:
                sm = SE_PATTERN.search(link.url)
                if not sm:
                    continue
                season_no = int(sm.group(1))
                ep_no = int(sm.group(2))
                seasons.setdefault(season_no, []).append((ep_no, link))
            from ..models import Episode, Season

            season_list = []
            for season_no in sorted(seasons):
                season = Season(number=season_no, title=f"فصل {season_no}")
                for ep_no, link in sorted(seasons[season_no], key=lambda x: x[0]):
                    season.episodes.append(
                        Episode(
                            number=ep_no,
                            title=f"قسمت {ep_no}",
                            url=link.url,
                            links=[link],
                        )
                    )
                season_list.append(season)
            if season_list:
                return MediaDetail(
                    source=self.key,
                    media_type=MediaType.SERIES,
                    title=result.title,
                    url=result.url,
                    imdb_id=imdb,
                    seasons=season_list,
                    links=links,
                )

        return MediaDetail(
            source=self.key,
            media_type=result.media_type,
            title=result.title,
            url=result.url,
            imdb_id=imdb,
            links=links,
        )

    def _extract_links(self, page: str) -> list[MediaLink]:
        urls = extract_media_urls(page)
        links: list[MediaLink] = []
        for raw in urls:
            url = html.unescape(raw)
            host = re.sub(r"^https?://([^/]+).*$", r"\1", url)
            if "upera.tv" in host:
                continue
            if is_iran_only(url):
                continue
            # ftk.pw has an expired certificate -> serve over http.
            if host.endswith("ftk.pw"):
                url = re.sub(r"^https://", "http://", url)
            quality = guess_quality(url)
            dub, soft = classify_link(url)
            label = quality or (strip_tags(url.rsplit("/", 1)[-1])[:40])
            links.append(
                MediaLink(
                    url=url,
                    label=label,
                    quality=quality,
                    kind="download",
                    dub=dub,
                    subtitle="سافت‌ساب" if soft else None,
                    note=host,
                )
            )
        return links
