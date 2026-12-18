"""CartoonFlix — cartoonflix.ir (WordPress + Gapfilm + playonline player)."""

from __future__ import annotations

import re

from ..models import Episode, MediaDetail, MediaLink, MediaType, SearchResult, Season
from ..utils import (
    classify_link,
    extract_media_urls,
    fa_to_en_digits,
    guess_quality,
    html,
    strip_tags,
    uniq,
)
from .base import BaseSource, register

BASE = "https://cartoonflix.ir"

TYPE_MOVIE = 995
TYPE_SERIES = 48

GAPFILM_QUALITY = {
    "5": "1080p",
    "4": "720p",
    "3": "480p",
    "2": "360p",
    "1": "240p",
}


@register
class CartoonFlixSource(BaseSource):
    key = "cartoonflix"
    name = "CartoonFlix"
    base_url = BASE
    default_type = MediaType.MOVIE

    async def _search(self, query: str, limit: int) -> list[SearchResult]:
        out: list[SearchResult] = []
        data = await self._fetch_json(
            f"{BASE}/wp-json/wp/v2/posts",
            params={
                "search": query,
                "per_page": min(limit, 40),
                "_fields": "id,slug,title,type_of_post,yoast_head_json",
            },
            timeout=20,
        )
        for item in data if isinstance(data, list) else []:
            types = item.get("type_of_post") or []
            types = types if isinstance(types, list) else [types]
            numeric = {int(t) for t in types if str(t).isdigit()}
            if TYPE_SERIES in numeric:
                mtype = MediaType.SERIES
            elif TYPE_MOVIE in numeric:
                mtype = MediaType.MOVIE
            else:
                mtype = self._guess_type(item.get("slug", ""), self._render_title(item))
            poster = None
            og = item.get("yoast_head_json") or {}
            images = og.get("og_image") or []
            if images and isinstance(images, list):
                poster = images[0].get("url")
            out.append(
                SearchResult(
                    source=self.key,
                    media_type=mtype,
                    title=html.unescape(self._render_title(item)).strip(),
                    url=f"{BASE}/?p={item.get('id')}",
                    poster=poster,
                    extra={"id": item.get("id"), "slug": item.get("slug")},
                )
            )
        return out

    async def _detail(self, result: SearchResult) -> MediaDetail:
        post_id = result.extra.get("id")
        page = await self._fetch(result.url, timeout=20)

        if result.media_type is MediaType.SERIES:
            seasons = self._parse_seasons(page)
            return MediaDetail(
                source=self.key,
                media_type=MediaType.SERIES,
                title=result.title,
                url=result.url,
                poster=result.poster,
                seasons=seasons,
                extra={"id": post_id},
            )

        links = self._parse_download_links(page)
        if not links:
            links = await self._player_links(post_id, season=None, ep=None)
        return MediaDetail(
            source=self.key,
            media_type=MediaType.MOVIE,
            title=result.title,
            url=result.url,
            poster=result.poster,
            links=links,
            extra={"id": post_id},
        )

    # ------------------------------------------------------------------ #
    def _parse_seasons(self, page: str) -> list[Season]:
        """Parse the ``tab-pane`` blocks of a series page."""
        seasons: dict[int, Season] = {}
        blocks = re.split(
            r"<div[^>]*class=[\"'][^\"']*tab-pane[^\"']*[\"'][^>]*id=[\"']s(\d+)[\"'][^>]*>",
            page,
            flags=re.I,
        )
        # blocks = [prefix, s1, body1, s2, body2, ...]
        for i in range(1, len(blocks) - 1, 2):
            try:
                season_no = int(blocks[i])
            except ValueError:
                continue
            body = blocks[i + 1]
            season = seasons.setdefault(season_no, Season(number=season_no, title=f"فصل {season_no}"))
            for num, links in self._parse_episode_items(body, season_no):
                season.episodes.append(
                    Episode(number=num, title=f"قسمت {num}", url="", links=links)
                )
        if not seasons:
            # Fallback: flat list of episodes without season tabs.
            season = Season(number=1, title="فصل 1")
            for num, links in self._parse_episode_items(page, 1):
                season.episodes.append(
                    Episode(number=num, title=f"قسمت {num}", url="", links=links)
                )
            if season.episodes:
                seasons[1] = season
        return list(seasons.values())

    def _parse_episode_items(self, body: str, season_no: int) -> list[tuple[int, list[MediaLink]]]:
        items = re.split(r"<div[^>]*class=[\"'][^\"']*download_item[^\"']*[\"']", body, flags=re.I)
        out: list[tuple[int, list[MediaLink]]] = []
        for idx, chunk in enumerate(items[1:], start=1):
            info = re.search(
                r"class=[\"'][^\"']*download_info[^\"']*[\"'][^>]*>([^<]*)", chunk, re.I
            )
            number = None
            if info:
                digits = fa_to_en_digits(strip_tags(info.group(1)))
                m = re.search(r"(?:قسمت|episode|ep)\s*(\d+)", digits, re.I)
                if m:
                    number = int(m.group(1))
            links = self._parse_download_links(chunk)
            if number is None or number <= 0:
                number = idx
            out.append((number, links))
        return out

    def _parse_download_links(self, page: str) -> list[MediaLink]:
        links: list[MediaLink] = []
        for m in re.finditer(
            r'href=[\"\'](https?://[^\"\']*gapfilm\.ir/download/[^\"\']*)[\"\'][^>]*>([^<]*)',
            page,
            re.I,
        ):
            url = html.unescape(m.group(1))
            label = strip_tags(m.group(2))
            quality = ""
            qm = re.search(r"[?&]quality=(\d)", url)
            if qm:
                quality = GAPFILM_QUALITY.get(qm.group(1), "")
            if not quality:
                quality = guess_quality(label) or guess_quality(url) or ""
            links.append(
                MediaLink(
                    url=url,
                    label=label or quality or "دانلود",
                    quality=quality or None,
                    kind="download",
                    note="گپ‌فیلم",
                )
            )
        # Deduplicate by URL keeping the first label.
        seen: set[str] = set()
        unique: list[MediaLink] = []
        for link in links:
            if link.url in seen:
                continue
            seen.add(link.url)
            unique.append(link)
        return unique

    async def _player_links(
        self, post_id: int | None, season: int | None, ep: int | None
    ) -> list[MediaLink]:
        if not post_id:
            return []
        if season is None:
            url = f"{BASE}/playonline/?id={post_id}&row=1"
        else:
            url = f"{BASE}/playonline/?id={post_id}&season={season}&ep={ep}"
        try:
            page = await self._fetch(url, timeout=20)
        except Exception:
            return []

        labels: dict[str, str] = {}
        m = re.search(r"qualityFallbackLinks\s*=\s*JSON\.parse\(\s*'(\[[^']*\])'", page)
        if m:
            import json

            try:
                for item in json.loads(m.group(1).replace("\\/", "/")):
                    if isinstance(item, dict) and item.get("url"):
                        labels[item["url"]] = strip_tags(item.get("html") or "")
            except Exception:
                pass

        links: list[MediaLink] = []
        for raw in uniq(extract_media_urls(page)):
            if "gapfilm.ir/download/" in raw:
                continue
            label = labels.get(raw) or ""
            quality = label or guess_quality(raw)
            dub, soft = classify_link(raw)
            links.append(
                MediaLink(
                    url=raw,
                    label=label or quality or "پخش آنلاین",
                    quality=quality,
                    kind="stream" if raw.lower().endswith(".m3u8") else "download",
                    dub=dub,
                    subtitle="سافت‌ساب" if soft else None,
                    note="HLS" if raw.lower().endswith(".m3u8") else None,
                )
            )
        return links
