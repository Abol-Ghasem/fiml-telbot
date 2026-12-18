"""Offline tests: every source adapter is exercised against recorded fixtures.

These tests never touch the network — they feed synthetic HTML/JSON to the
adapters and assert the parsing logic (types, seasons, links, quality labels).
"""

from __future__ import annotations

import asyncio
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from bot.models import MediaType  # noqa: E402
from bot.sources.persianhive import PersianHiveSource  # noqa: E402
from bot.utils import (  # noqa: E402
    classify_link,
    extract_media_urls,
    fa_to_en_digits,
    guess_quality,
    is_iran_only,
    normalize_title,
    shorten,
    strip_tags,
)

PASSED: list[str] = []
FAILED: list[str] = []


def check(name: str, condition: bool, detail: str = "") -> None:
    if condition:
        PASSED.append(name)
        print(f"  ✅ {name}")
    else:
        FAILED.append(f"{name} {detail}")
        print(f"  ❌ {name} {detail}")


# --------------------------------------------------------------------- #
# utils
# --------------------------------------------------------------------- #
def test_utils() -> None:
    print("\n[utils]")
    check("fa digits", fa_to_en_digits("قسمت ۱۲") == "قسمت 12")
    check("strip tags", strip_tags("<p>سلام <b>دنیا</b></p>") == "سلام دنیا")
    check(
        "extract media urls",
        extract_media_urls(r"src=\"https://a.com/x.mp4\" and https://b.com/y.m3u8")
        == ["https://a.com/x.mp4", "https://b.com/y.m3u8"],
    )
    check("guess quality", guess_quality("Movie.2026.1080p.WEB-DL.mkv") == "1080p")
    check("guess quality none", guess_quality("movie.mkv") is None)
    check("iran only", is_iran_only("https://fcdn17.salamcinama.ir/a.mp4"))
    check("not iran only", not is_iran_only("https://cdn.farsicdn.co/a.mp4"))
    check("normalize fa", normalize_title("فیلم تکرار ۲") == "فیلم تکرار 2")
    check("shorten", shorten("abcdefghij", 5) == "abcd…")


# --------------------------------------------------------------------- #
# source fixtures
# --------------------------------------------------------------------- #
FIXTURES: dict[str, dict[str, object]] = {}


def _fixture_source(monkey_pages: dict[str, str], monkey_json: dict[str, object] | None = None):
    """Build a source whose HTTP calls return canned bodies."""

    class FakeSource:
        def __init__(self, key: str) -> None:
            self.key = key

    return FakeSource


async def test_cartoonflix() -> None:
    from bot.sources.cartoonflix import CartoonFlixSource

    print("\n[cartoonflix]")
    src = CartoonFlixSource()

    posts = [
        {
            "id": 31056,
            "slug": "tt1234567",
            "title": {"rendered": "مینیون ها &#8211; دوبله سورن"},
            "type_of_post": [995],
        },
        {
            "id": 31057,
            "slug": "tt999",
            "title": {"rendered": "سریال تستی"},
            "type_of_post": [48],
        },
    ]
    src._fetch_json = lambda *a, **k: _async_value(posts)  # type: ignore[assignment]

    results = await src._search("minion", 5)
    check("search count", len(results) == 2, str(len(results)))
    check("movie type", results[0].media_type is MediaType.MOVIE)
    check("series type", results[1].media_type is MediaType.SERIES)
    check("html unescaped", "–" in results[0].title, results[0].title)

    page = """
    <div class="tab-pane" id="s1">
      <div class="download_item">
        <div class="download_info">قسمت ۱</div>
        <a href="https://gapfilm.ir/download/HEXDL/1?format=mp4&quality=5">1080p</a>
        <a href="https://gapfilm.ir/download/HEXDL/1?format=mp4&quality=4">720p</a>
      </div>
      <div class="download_item">
        <div class="download_info">قسمت ۲</div>
        <a href="https://gapfilm.ir/download/HEXDL/2?format=mp4&quality=5">1080p</a>
      </div>
    </div>
    <div class="tab-pane" id="s2">
      <div class="download_item">
        <div class="download_info">قسمت 1</div>
        <a href="https://gapfilm.ir/download/HEXDL/3?format=mp4&quality=3">480p</a>
      </div>
    </div>
    """
    seasons = src._parse_seasons(page)
    check("season count", len(seasons) == 2, str(len(seasons)))
    check("season 1 episodes", len(seasons[0].episodes) == 2, str(len(seasons[0].episodes)))
    check("season 2 episodes", len(seasons[1].episodes) == 1)
    check("episode number", seasons[0].episodes[0].number == 1)
    check(
        "episode links",
        len(seasons[0].episodes[0].links) == 2,
        str(len(seasons[0].episodes[0].links)),
    )
    check("quality mapped", seasons[0].episodes[0].links[0].quality == "1080p")

    player_html = r"""
    <script>
    var qualityFallbackLinks = JSON.parse('[{"url":"https://cdn.irdanlod.top/A/B.mkv","html":"1080p"}]');
    var src = "https:\/\/cdn.irdanlod.top\/Animation\/X.1080p.Soren.Dubbed.mkv";
    var m3u = "https:\/\/cdn.irdanlod.top\/hls\/master.m3u8";
    </script>
    """
    src._fetch = lambda *a, **k: _async_value(player_html)  # type: ignore[assignment]
    links = await src._player_links(31056, None, None)
    check("player links found", len(links) >= 2, str(len(links)))
    check("player skips gapfilm", all("gapfilm.ir/download" not in x.url for x in links))
    check("m3u8 is stream", any(x.kind == "stream" for x in links))


async def test_film2movie() -> None:
    from bot.sources.film2movie import Film2MovieSource

    print("\n[film2movie]")
    src = Film2MovieSource()

    posts = [
        {"id": 1, "link": "https://www.film2movie.asia/1/x/", "title": {"rendered": "دانلود فیلم Taxi 1998"}},
        {"id": 2, "link": "https://www.film2movie.asia/2/y/", "title": {"rendered": "دانلود سریال Taxi Driver"}},
    ]
    src._fetch_json = lambda *a, **k: _async_value(posts)  # type: ignore[assignment]
    results = await src._search("taxi", 5)
    check("movie detected", results[0].media_type is MediaType.MOVIE)
    check("series detected", results[1].media_type is MediaType.SERIES)

    page = """
    <a href="https://www.imdb.com/title/tt0152930">imdb</a>
    <a href="http://cdn.ftk.pw/dl18/user/sd/Film/Dubbed/1998/Taxi/Taxi.1998.480p.Web-DL.Dub.Film2movie.mp4">dl</a>
    <a href="http://cdn.ftk.pw/dl18/user/sd/Film/Dubbed/1998/Taxi/Taxi.1998.360p.Web-DL.Dub.Film2movie.mp4">dl</a>
    <a href="https://upera.tv/dl/movie.mkv">blocked</a>
    <a href="https://fcdn17.salamcinama.ir/video/1/x_o_bluray.mp4">iran</a>
    """
    src._fetch = lambda *a, **k: _async_value(page)  # type: ignore[assignment]
    detail = await src._detail(results[0])
    check("imdb parsed", detail.imdb_id == "tt0152930", str(detail.imdb_id))
    check("upera filtered", all("upera.tv" not in l.url for l in detail.links))
    check("iran-only filtered", all("salamcinama" not in l.url for l in detail.links))
    check("links kept", len(detail.links) == 2, str(len(detail.links)))
    check("ftk downgraded to http", all(l.url.startswith("http://") for l in detail.links))
    check("quality parsed", detail.links[0].quality == "480p", str(detail.links[0].quality))
    check("dub detected", detail.links[0].dub is True)


async def test_dornatv() -> None:
    from bot.sources.dornatv import DornaTVSource

    print("\n[dornatv]")
    src = DornaTVSource()
    ajax = """
    <a class="searchResultItem" href="https://dornatv1.top/rocky-1976/" title="من در نقش راکی">
      <figure><img src="x.jpg"/></figure>
    </a>
    <a class="searchResultItem" href="https://dornatv1.top/series/breaking-bad/" title="Breaking Bad"></a>
    """
    src._fetch = lambda *a, **k: _async_value(ajax)  # type: ignore[assignment]
    results = await src._search("rocky", 5)
    check("search hits", len(results) == 2, str(len(results)))
    check("title from attribute", results[0].title == "من در نقش راکی", results[0].title)
    check("series detected", results[1].media_type is MediaType.SERIES)

    post = """
    <a href="https://s14.parsdl.top/movies/2026/12/I.Play.Rocky.2026/I.Play.Rocky.2026.1080p.WEB-DL.HardSub.mp4?md5=x&expires=1">1080p</a>
    <a href="https://s1.dldorna.top/series/2023/08/Breaking%20Bad/s1/dubbed/Breaking.Bad.S01e01.1080P.Bluray.Duble.mkv?md5=y">ep</a>
    """
    src._fetch = lambda *a, **k: _async_value(post)  # type: ignore[assignment]
    links = src._extract_links(post)
    check("links extracted", len(links) == 2, str(len(links)))
    check("quality from url", links[0].quality == "1080p", str(links[0].quality))
    check("signed link kept", "md5=" in links[0].url)

    seasons = src._group_episodes(links)
    check("season grouping", len(seasons) == 1, str(len(seasons)))
    check("episode number", seasons[0].episodes[0].number == 1)


async def test_f2mb() -> None:
    from bot.sources.f2mb import F2MBSource

    print("\n[f2mb]")
    src = F2MBSource()
    data = [
        {
            "id": "post_1",
            "post_id": 89383,
            "title": "I Play Rocky 2026",
            "url": "/89383/i-play-rocky-2026/",
            "imdb_id": "tt11995650",
            "year": 2026,
            "type": "post",
        },
        {
            "id": "post_2",
            "post_id": 637,
            "title": "Breaking Bad",
            "url": "/series/breaking-bad/",
            "year": 0,
            "type": "post",
        },
    ]
    src._fetch_json = lambda *a, **k: _async_value(data)  # type: ignore[assignment]
    results = await src._search("rocky", 5)
    check("results", len(results) == 2, str(len(results)))
    check("imdb captured", results[0].imdb_id == "tt11995650")
    check("series detected", results[1].media_type is MediaType.SERIES)
    check("url absolute", results[0].url.startswith("https://"))

    post = """
    <a href="https://bnrhd3fvb374s4bkwzxm54xf.abrtech.top/pnot/Movie/2026/X/I.Play.Rocky.2026.1080p.WEB-DL.Farsi.Dubbed.Film2Media.mkv?v=1">m</a>
    <a href="https://bnrhd3fvb374s4bkwzxm54xf.abrtech.top/pnot/Series/Breaking.Bad/S01/Breaking.Bad.S01E01.1080p.6CH.Farsi.Sub.Film2Media.mkv?v=2">s</a>
    """
    links = src._extract_links(post)
    check("links", len(links) == 2, str(len(links)))
    check("quality", links[0].quality == "1080p")
    seasons = src._group_episodes(links)
    check("episode grouped", len(seasons) == 1 and seasons[0].episodes[0].number == 1)


async def test_donyayeserial() -> None:
    from bot.sources.donyayeserial import DonyayeSerialSource

    print("\n[donyayeserial]")
    src = DonyayeSerialSource()

    ajax = """
    <a href="https://donyayeserial-new1.top/rocky-1976/" class="itemFetched" title="Rocky 1976">x</a>
    """
    src._fetch = lambda *a, **k: _async_value(ajax)  # type: ignore[assignment]
    results = await src._search("rocky", 5)
    check("search hit", len(results) == 1, str(len(results)))
    check("title", results[0].title == "Rocky 1976", results[0].title)

    post = """
    <div class="download_box">
    <a href="https://dls4.varzeshha3-uploader.top/DonyayeSerial/movies/1976/tt0075148/Dubbed/Rocky.1976.1080p.BluRay.Dubbed.Unknown.DonyayeSerial.mkv">x</a>
    </div>
    """
    links = src._extract_links(post)
    check("link extracted", len(links) == 1, str(len(links)))
    check(
        "cdn rewritten",
        "fardadkhodro-host.top" in links[0].url,
        links[0].url,
    )
    check("old domain gone", "varzeshha3-uploader.top" not in links[0].url)


async def test_farsiland() -> None:
    from bot.sources.farsiland import FarsiLandSource

    print("\n[farsiland]")
    src = FarsiLandSource()

    page = """
    <a href="https://farsiland.com/movies/taxidermy/" title="Taxidermy">t</a>
    <a href="https://farsiland.com/tvshows/zarrafeh/" title="Zarrafeh">t</a>
    """
    src._fetch = lambda *a, **k: _async_value(page)  # type: ignore[assignment]
    results = await src._search("taxi", 5)
    check("results", len(results) == 2, str(len(results)))
    check("movie detected", results[0].media_type is MediaType.MOVIE)
    check("series detected", results[1].media_type is MediaType.SERIES)
    check("title from attr", results[0].title == "Taxidermy")

    movie_page = """
    <form method="POST" action="https://farsiland.com/get/">
      <input type="hidden" name="fileid" value="dtyu7lgnoj" />
    </form>
    <form method="POST" action="https://farsiland.com/get/">
      <input type="hidden" name="fileid" value="cp15vfondm" />
    </form>
    """
    resolved = 'https://dl.farsiland.buzz/movies/1405/taxidarmi-1080.new.mp4'

    async def fake_fetch(url, **kwargs):
        if url.endswith("/get/"):
            return resolved
        return movie_page

    src._fetch = fake_fetch  # type: ignore[assignment]
    links = await src._resolve_fileids(movie_page, "https://farsiland.com/movies/taxidermy/")
    check("fileids resolved", len(links) == 2, str(len(links)))
    check("mp4 url", links[0].url == resolved)
    check("quality", links[0].quality == "1080p", str(links[0].quality))

    series_page = """
    <a href="/episodes/zarrafeh-ep01/">e1</a>
    <a href="/episodes/zarrafeh-ep02/">e2</a>
    """
    seasons, flat = await src._parse_series(series_page)
    check("series seasons", len(seasons) == 1)
    check("series episodes", len(seasons[0].episodes) == 2)
    check("episode number", seasons[0].episodes[0].number == 1)


async def test_farsiplex() -> None:
    from bot.sources.farsiplex import FarsiPlexSource

    print("\n[farsiplex]")
    src = FarsiPlexSource()

    page = """
    <a href="https://farsiplex.com/movie/taxi-1998/">t</a>
    <a href="https://farsiplex.com/tvshow/zarrafeh/">t</a>
    """
    src._fetch = lambda *a, **k: _async_value(page)  # type: ignore[assignment]
    results = await src._search("taxi", 5)
    check("results", len(results) == 2, str(len(results)))
    check("movie", results[0].media_type is MediaType.MOVIE)
    check("series", results[1].media_type is MediaType.SERIES)

    series_page = """
    <li><div class="numerando">1 - 5</div>
        <a href="https://farsiplex.com/episode/some-slug/">قسمت اول</a></li>
    <li><div class="numerando">1 - 6</div>
        <a href="https://farsiplex.com/episode/other-slug/">قسمت دوم</a></li>
    """
    seasons = src._parse_episodes(series_page)
    check("season parsed", len(seasons) == 1, str(len(seasons)))
    check("episodes parsed", len(seasons[0].episodes) == 2)
    check("episode title", seasons[0].episodes[0].title == "قسمت اول")

    player_page = '<body class="postid-12345"></body>'
    post_id = src._post_id(player_page)
    check("post id extracted", post_id == "12345", post_id)

    embed_page = r"""<script>var cfg = {"file":"https:\/\/cdn.example\/video.mp4"};</script>"""
    files = src._files_from_embed(embed_page, "https://farsiplex.com/embed/x")
    check("embed file decoded", files and files[0] == "https://cdn.example/video.mp4", str(files))


async def test_hexdl() -> None:
    from bot.sources.hexdl import HexDLSource

    print("\n[hexdl]")
    src = HexDLSource()

    data = {
        "items": [
            {"title": "Spider-Man", "url": "https://hexdl.com/movie/spider-man/"},
            {"title": "The Office", "url": "https://hexdl.com/series/the-office/"},
        ]
    }
    src._fetch_json = lambda *a, **k: _async_value(data)  # type: ignore[assignment]
    results = await src._search("spider", 5)
    check("results", len(results) == 2, str(len(results)))
    check("series detected", results[1].media_type is MediaType.SERIES)

    page = """
    <a href="https://h3x.ir/s7/movie/Spider.Man.2026/Spider.Man.2026.1080p.Farsi.Subbed.mkv">f</a>
    <a href="https://h3x.ir/g/d/123/1080.mp4?src=GF_AG">g</a>
    """
    links = src._extract_links(page)
    check("links", len(links) == 2, str(len(links)))
    check("quality", links[0].quality == "1080p", str(links[0].quality))


async def test_namakade() -> None:
    from bot.sources.namakade import NamakadeSource

    print("\n[namakade]")
    src = NamakadeSource()

    page = """
    <div class="searchResultHold">
      <a href="/series/taxi"><img/></a>
      <div class="searchTxtHold">Taxi</div>
    </div>
    <div class="searchResultHold">
      <a href="/movie/taxi-police"><img/></a>
      <div class="searchTxtHold">Taxi Police</div>
    </div>
    """
    src._fetch = lambda *a, **k: _async_value(page)  # type: ignore[assignment]
    results = await src._search("taxi", 5)
    check("results", len(results) == 2, str(len(results)))
    check("series detected", results[0].media_type is MediaType.SERIES)
    check("title", results[0].title == "Taxi", results[0].title)

    ep_page = """
    <a href="/series/taxi/episodes/taxi">e1</a>
    <a href="/series/taxi/episodes/taxi2">e2</a>
    <a href="https://media.negahestan.com/ipnx/media/series/episodes/Taxi_E01.mp4">v</a>
    """
    src._fetch = lambda *a, **k: _async_value(ep_page)  # type: ignore[assignment]
    seasons, flat = src._parse_series(ep_page, results[0])
    check("episodes", len(seasons[0].episodes) == 2, str(len(seasons[0].episodes)))
    check("episode number", seasons[0].episodes[1].number == 2)


async def test_persianhive() -> None:
    print("\n[persianhive]")
    src = PersianHiveSource()
    index = src._load_index()
    check("movies loaded", len(index["movies"]) > 300, str(len(index["movies"])))
    check("series loaded", len(index["series"]) > 100, str(len(index["series"])))

    results = await src._search("taxi", 8)
    check("taxi found", len(results) >= 1, str(len(results)))
    check("taxi is series", results and results[0].media_type is MediaType.SERIES)

    if results:
        detail = await src.detail(results[0])
        check("episodes", len(detail.seasons[0].episodes) >= 5, str(len(detail.seasons)))
        link = detail.seasons[0].episodes[0].links[0]
        check("hls url", ".m3u8" in link.url, link.url)
        check("scheme added", link.url.startswith("https://"))
        check("referer set", link.referer == "https://persianhive.com/")

    movie_hits = await src._search("sar riz", 8)
    check("movie search works", len(movie_hits) >= 1, str(len(movie_hits)))


async def test_farsihub_family() -> None:
    from bot.sources.farsihub import FarsiHubSource
    from bot.sources.iranianmoviebox import IranianMovieBoxSource

    print("\n[farsihub / iranianmoviebox]")
    src = FarsiHubSource()

    async def fake_domain():
        return "https://monclerjakkejacket.com"

    src._active_domain = fake_domain  # type: ignore[assignment]

    search_data = [
        {"id": 1, "title": "Taxi series", "url": "https://monclerjakkejacket.com/tv-show/taxi-series/", "subtype": "tv_show"},
        {"id": 2, "title": "Taxidermy", "url": "https://monclerjakkejacket.com/movie/taxidermy/", "subtype": "movie"},
    ]
    src._fetch_json = lambda *a, **k: _async_value(search_data)  # type: ignore[assignment]
    results = await src._search("taxi", 5)
    check("results", len(results) == 2, str(len(results)))
    check("series subtype", results[0].media_type is MediaType.SERIES)
    check("movie subtype", results[1].media_type is MediaType.MOVIE)

    series_html = """
    <a href="https://monclerjakkejacket.com/episode/taxi-series-part-1/">e1</a>
    <a href="https://monclerjakkejacket.com/episode/taxi-series-part-2/">e2</a>
    """
    seasons, flat = await src._parse_series(series_html, "https://monclerjakkejacket.com")
    check("episodes", len(seasons[0].episodes) == 2)
    check("episode number", seasons[0].episodes[1].number == 2, str(seasons[0].episodes[1].number))

    movie_html = """
    <video><source src="https://stream.farsicdn.co/movies2/Taxidremi.mp4" type="video/mp4" /></video>
    """
    links = src._links_from_page(movie_html)
    check("mp4 extracted", len(links) == 1, str(len(links)))
    check("cdn url", "stream.farsicdn.co" in links[0].url)

    imb = IranianMovieBoxSource()

    async def fake_imb_domain():
        return "https://ispanechannel.it.com"

    imb._active_domain = fake_imb_domain  # type: ignore[assignment]
    check("family shares logic", issubclass(IranianMovieBoxSource, FarsiHubSource))


async def test_search_service() -> None:
    from bot.search import SearchService

    print("\n[search service]")
    service = SearchService()
    check("12 sources loaded", len(service.sources) == 12, str(len(service.sources)))

    # A source that always fails must not break the aggregate.
    class Boom:
        key = "boom"
        name = "Boom"

        async def search(self, q, limit=10):
            raise RuntimeError("boom")

    class Ok:
        key = "ok"
        name = "Ok"

        async def search(self, q, limit=10):
            from bot.models import SearchResult

            return [SearchResult(source="ok", media_type=MediaType.MOVIE, title="T", url="u")]

    service._sources = {"boom": Boom(), "ok": Ok()}
    agg = await service.search("x")
    check("failure isolated", len(agg.failed_sources) == 1, str(agg.failed_sources))
    check("success kept", len(agg.sources_with_results) == 1)
    check("total counted", agg.total_results == 1)


async def test_keyboards() -> None:
    from bot.keyboards import (
        episode_keyboard,
        link_keyboard,
        result_keyboard,
        season_keyboard,
        site_keyboard,
    )
    from bot.models import Episode, MediaLink, Season

    print("\n[keyboards]")
    kb = site_keyboard([("a", "Site A", 3), ("b", "Site B", 1)])
    check("site buttons", len(kb.inline_keyboard) >= 2)
    check("callback short", all(len(b.callback_data) <= 64 for row in kb.inline_keyboard for b in row))

    from bot.models import SearchResult

    results = [
        SearchResult(source="a", media_type=MediaType.MOVIE, title="A very long movie title here", url="u", extra={"token": "tok"}),
    ]
    kb = result_keyboard(results, "a")
    check("result button", kb.inline_keyboard[0][0].callback_data == "r:a:tok")
    check("result callback short", all(len(b.callback_data) <= 64 for row in kb.inline_keyboard for b in row))

    detail = type(
        "D",
        (),
        {
            "source": "a",
            "title": "T",
            "seasons": [
                Season(
                    number=1,
                    title="f1",
                    episodes=[Episode(number=i, title=f"e{i}", url="u") for i in range(1, 4)],
                )
            ],
        },
    )()
    kb = season_keyboard(detail)
    check("season button", kb.inline_keyboard[0][0].callback_data == "e:a:1")
    kb = episode_keyboard(detail, 1)
    check("episode button", kb.inline_keyboard[0][0].callback_data == "p:a:1:1")
    check("episode callback short", all(len(b.callback_data) <= 64 for row in kb.inline_keyboard for b in row))

    links = [MediaLink(url=f"https://x/{i}.mkv", quality="1080p", dub=True, size="2 GB") for i in range(3)]
    kb = link_keyboard(links, "a")
    check("link buttons", len(kb.inline_keyboard) == 3, str(len(kb.inline_keyboard)))
    check("link callback", kb.inline_keyboard[0][0].callback_data == "l:a:0")
    kb = link_keyboard(links, "a", back_to="b:a")
    check("link buttons with back", len(kb.inline_keyboard) == 4, str(len(kb.inline_keyboard)))


def _async_value(value):
    async def _coro():
        return value

    return _coro()


async def main() -> int:
    print("=" * 60)
    print("فیلم‌تل‌بات — تست‌های آفلاین")
    print("=" * 60)
    test_utils()
    await test_cartoonflix()
    await test_film2movie()
    await test_dornatv()
    await test_f2mb()
    await test_donyayeserial()
    await test_farsiland()
    await test_farsiplex()
    await test_hexdl()
    await test_namakade()
    await test_persianhive()
    await test_farsihub_family()
    await test_search_service()
    await test_keyboards()

    print("\n" + "=" * 60)
    print(f"نتیجه: {len(PASSED)} موفق، {len(FAILED)} ناموفق")
    if FAILED:
        print("\nناموفق‌ها:")
        for f in FAILED:
            print("  -", f)
        return 1
    print("همه‌ی تست‌ها سبز ✅")
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
