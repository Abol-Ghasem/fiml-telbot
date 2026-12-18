"""End-to-end simulation of the Telegram conversation flow.

A fake Bot records every message/edit so the whole flow
(search → site → title → links, and search → site → title → season → episode → links)
can be verified without touching the Telegram API.
"""

from __future__ import annotations

import asyncio
import sys
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from bot.handlers import BotHandlers  # noqa: E402
from bot.models import Episode, MediaDetail, MediaLink, MediaType, SearchResult, Season  # noqa: E402
from bot.search import SearchService  # noqa: E402

PASSED: list[str] = []
FAILED: list[str] = []


def check(name: str, condition: bool, detail: str = "") -> None:
    if condition:
        PASSED.append(name)
        print(f"  ✅ {name}")
    else:
        FAILED.append(f"{name} {detail}")
        print(f"  ❌ {name} {detail}")


class FakeMessage:
    """Records the text and keyboard of every message."""

    def __init__(self, log: list) -> None:
        self.log = log
        self.text = ""
        self.reply_markup = None

    async def reply_text(self, text, **kwargs):
        self.log.append(("reply", text, kwargs.get("reply_markup")))
        return FakeMessage(self.log)

    async def edit_text(self, text, **kwargs):
        self.log.append(("edit", text, kwargs.get("reply_markup")))
        return FakeMessage(self.log)

    async def delete(self):
        self.log.append(("delete", "", None))


class FakeCallbackQuery:
    def __init__(self, log: list, data: str) -> None:
        self.log = log
        self.data = data
        self.message = FakeMessage(log)
        self.answered = False

    async def answer(self, *args, **kwargs):
        self.answered = True


def make_update(log: list, user_id: int, data: str | None = None, text: str | None = None):
    user = SimpleNamespace(id=user_id, first_name="Tester")
    message = FakeMessage(log)
    if data is not None:
        cq = FakeCallbackQuery(log, data)
        return SimpleNamespace(
            effective_user=user,
            effective_message=message,
            callback_query=cq,
            message=message,
        )
    message.text = text
    return SimpleNamespace(
        effective_user=user,
        effective_message=message,
        callback_query=None,
        message=message,
    )


def keyboard_texts(markup) -> list[str]:
    if markup is None:
        return []
    return [b.text for row in markup.inline_keyboard for b in row]


def texts_of(log) -> list[str]:
    return [entry[1] for entry in log]


def keyboard_data(markup) -> list[str]:
    if markup is None:
        return []
    return [b.callback_data for row in markup.inline_keyboard for b in row]


class StubSource:
    """A source with canned search/detail responses."""

    def __init__(self, key: str, name: str) -> None:
        self.key = key
        self.name = name

    async def search(self, query, limit=8):
        return [
            SearchResult(
                source=self.key,
                media_type=MediaType.MOVIE,
                title=f"{query} Movie",
                url="https://example.com/movie",
                extra={},
            )
        ]

    async def detail(self, result):
        return MediaDetail(
            source=self.key,
            media_type=MediaType.MOVIE,
            title=result.title,
            url=result.url,
            links=[
                MediaLink(url="https://cdn.example/a.mp4", quality="1080p", dub=True, size="2 GB"),
                MediaLink(url="https://cdn.example/b.mkv", quality="720p", subtitle="سافت‌ساب"),
            ],
        )


class StubSeriesSource(StubSource):
    async def search(self, query, limit=8):
        return [
            SearchResult(
                source=self.key,
                media_type=MediaType.SERIES,
                title=f"{query} Series",
                url="https://example.com/series",
                extra={},
            )
        ]

    async def detail(self, result):
        season = Season(
            number=1,
            title="فصل ۱",
            episodes=[
                Episode(
                    number=i,
                    title=f"قسمت {i}",
                    url=f"https://example.com/ep{i}",
                    links=[MediaLink(url=f"https://cdn.example/ep{i}.mkv", quality="1080p")],
                )
                for i in range(1, 4)
            ],
        )
        return MediaDetail(
            source=self.key,
            media_type=MediaType.SERIES,
            title=result.title,
            url=result.url,
            seasons=[season],
            links=[],
        )


async def main() -> int:
    print("=" * 60)
    print("تست جریان کامل ربات")
    print("=" * 60)

    service = SearchService()
    service._sources = {"stub": StubSource("stub", "StubSite"), "stubser": StubSeriesSource("stubser", "StubSeries")}
    handlers = BotHandlers(service)
    log: list = []

    # ------------------------------------------------------------------ #
    print("\n[جریان فیلم]")
    update = make_update(log, 1, text="Taxi")
    await handlers.text_message(update, None)

    check("search replied", len(log) == 2, str(len(log)))
    status_text = log[0][1]
    check("status mentions query", "Taxi" in status_text, status_text)
    final_text = log[1][1]
    check("summary lists sites", "StubSite" in final_text and "StubSeries" in final_text, final_text)
    kb = log[1][2]
    check("site buttons present", len(keyboard_data(kb)) >= 3, str(keyboard_data(kb)))

    # The result token was stored during the search.
    session = await handlers.sessions.get(1)
    results = session.results
    check("results stored", len(results) == 2, str(len(results)))
    token = results[0].extra.get("token")
    check("token assigned", bool(token))

    # Click on the site button.
    log.clear()
    update = make_update(log, 1, data="s:" + handlers._alias("stub"))
    await handlers.callback(update, None)
    check("site callback answered", update.callback_query.answered)
    check("site list shown", "StubSite" in log[0][1], log[0][1])
    kb = log[0][2]
    check("result buttons", len(keyboard_data(kb)) >= 2, str(keyboard_data(kb)))

    # Click on the title.
    log.clear()
    update = make_update(log, 1, data=f"r:{handlers._alias('stub')}:{token}")
    await handlers.callback(update, None)
    check("detail requested", "در حال دریافت" in log[0][1], log[0][1])
    final = log[-1]
    check("links header", "لینک پیدا شد" in final[1], final[1])
    kb = final[2]
    labels = keyboard_texts(kb)
    check("quality on button", any("1080p" in x for x in labels), str(labels))
    check("dub on button", any("دوبله" in x for x in labels), str(labels))
    check("size on button", any("2 GB" in x for x in labels), str(labels))
    check("subtitle on button", any("سافت‌ساب" in x for x in labels), str(labels))

    # Click on the link -> the raw URL must be sent as a tappable message.
    log.clear()
    update = make_update(log, 1, data="l:" + handlers._alias("stub") + ":0")
    await handlers.callback(update, None)
    urls = [entry[1] for entry in log if entry[0] == "reply"]
    check("raw url sent", any(u.startswith("https://cdn.example/") for u in urls), str(urls))
    check("meta shown", any("کیفیت" in u for u in urls), str(urls))

    # ------------------------------------------------------------------ #
    print("\n[جریان سریال]")
    log.clear()
    update = make_update(log, 2, text="Shahrzad")
    await handlers.text_message(update, None)
    session = await handlers.sessions.get(2)
    series_result = [r for r in session.results if r.media_type is MediaType.SERIES][0]
    token = series_result.extra["token"]

    log.clear()
    update = make_update(log, 2, data="s:" + handlers._alias("stubser"))
    await handlers.callback(update, None)
    check("series site shown", "StubSeries" in log[0][1], log[0][1])

    log.clear()
    update = make_update(log, 2, data=f"r:{handlers._alias('stubser')}:{token}")
    await handlers.callback(update, None)
    final = log[-1]
    check("season prompt", "فصل" in final[1], final[1])
    kb = final[2]
    check("season buttons", any("فصل 1" in t for t in keyboard_texts(kb)), str(keyboard_texts(kb)))

    log.clear()
    update = make_update(log, 2, data="e:" + handlers._alias("stubser") + ":1")
    await handlers.callback(update, None)
    final = log[-1]
    check("episode prompt", "قسمت" in final[1], final[1])
    kb = final[2]
    labels = keyboard_texts(kb)
    check("episode buttons", any("قسمت 1" in t for t in labels), str(labels))
    check("three episodes", sum(1 for t in labels if "قسمت" in t) == 3, str(labels))

    log.clear()
    update = make_update(log, 2, data="p:" + handlers._alias("stubser") + ":1:2")
    await handlers.callback(update, None)
    final = log[-1]
    check("episode links shown", "قسمت 2" in final[1], final[1])
    kb = final[2]
    check("episode link button", any("1080p" in t for t in keyboard_texts(kb)), str(keyboard_texts(kb)))

    # ------------------------------------------------------------------ #
    print("\n[امنیت — escape ورودی کاربر]")
    log.clear()
    update = make_update(log, 4, text="<b>hack</b> & <script>")
    await handlers.text_message(update, None)
    for _, text, _kb in log:
        check("no raw html tag in message", "<b>hack</b>" not in text, text[:60])
        check("script escaped", "<script>" not in text, text[:60])
    check("still searched", any("در حال جستجو" in t for _, t, _ in log), str(texts_of(log)))

    # ------------------------------------------------------------------ #
    print("\n[مدیریت خطا]")
    log.clear()
    update = make_update(log, 3, data="r:" + handlers._alias("stub") + ":does-not-exist")
    await handlers.callback(update, None)
    check("expired token handled", "منقضی" in log[0][1], log[0][1])

    log.clear()
    update = make_update(log, 3, data="zzz")
    await handlers.callback(update, None)
    check("unknown callback handled", len(log) == 1, str(log))

    log.clear()
    update = make_update(log, 3, data="search")
    await handlers.callback(update, None)
    check("search prompt", "نام فیلم" in log[0][1], log[0][1])

    # ------------------------------------------------------------------ #
    print("\n[محدودیت طول callback_data]")
    from bot.keyboards import result_keyboard, site_keyboard

    long_results = [
        SearchResult(
            source="x" * 30,
            media_type=MediaType.MOVIE,
            title="A" * 200,
            url="https://" + "b" * 200,
            extra={"token": "c" * 40},
        )
    ]
    # The real flow always passes a short alias, not the raw source key.
    kb = result_keyboard(long_results, handlers._alias("x" * 30))
    too_long = [d for d in keyboard_data(kb) if len(d) > 64]
    check("callback_data <= 64 bytes", not too_long, str([(d, len(d)) for d in too_long]))

    kb = site_keyboard([("k" * 50, "N" * 50, 1)])
    too_long = [d for d in keyboard_data(kb) if len(d) > 64]
    check("site callback_data <= 64 bytes", not too_long, str(too_long))

    print("\n" + "=" * 60)
    print(f"نتیجه: {len(PASSED)} موفق، {len(FAILED)} ناموفق")
    if FAILED:
        print("\nناموفق‌ها:")
        for f in FAILED:
            print("  -", f)
        return 1
    print("همه‌ی تست‌های جریان سبز ✅")
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
