"""Realistic dry-run: the real PersianHive source inside the real handler stack.

Everything except the network is real — this proves the complete flow works
with actual data (search → site → title → season → episode → link).
"""

from __future__ import annotations

import asyncio
import sys
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from bot.handlers import BotHandlers  # noqa: E402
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
    def __init__(self, log: list) -> None:
        self.log = log
        self.text = ""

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

    async def answer(self, *a, **k):
        return None


def make_update(log, uid, data=None, text=None):
    user = SimpleNamespace(id=uid, first_name="T")
    message = FakeMessage(log)
    if data is not None:
        return SimpleNamespace(
            effective_user=user,
            effective_message=message,
            callback_query=FakeCallbackQuery(log, data),
            message=message,
        )
    message.text = text
    return SimpleNamespace(
        effective_user=user, effective_message=message, callback_query=None, message=message
    )


def texts(log):
    return [e[1] for e in log]


def kb_of(log, index=-1):
    for entry in reversed(log):
        if entry[2] is not None:
            return entry[2]
    return None


async def main() -> int:
    print("=" * 64)
    print("اجرای خشک (dry-run) با داده‌ی واقعی PersianHive")
    print("=" * 64)

    service = SearchService()
    # Keep only the source that works without network access.
    service._sources = {"persianhive": service.sources["persianhive"]}
    handlers = BotHandlers(service)
    log: list = []

    # ------------------------------------------------------------------ #
    print("\n[گام ۱ — کاربر نام را می‌فرستد]")
    await handlers.text_message(make_update(log, 1, text="taxi"), None)
    check("پیام وضعیت", "در حال جستجو" in texts(log)[0], texts(log)[0])
    check("خلاصه نتایج", "نتیجه" in texts(log)[1], texts(log)[1])
    kb = kb_of(log)
    check("دکمه سایت", any("PersianHive" in b.text for row in kb.inline_keyboard for b in row))

    session = await handlers.sessions.get(1)
    check("نتیجه ذخیره شد", len(session.results) >= 1, str(len(session.results)))
    token = session.results[0].extra["token"]
    alias = handlers._alias("persianhive")

    # ------------------------------------------------------------------ #
    print("\n[گام ۲ — کلیک روی سایت]")
    log.clear()
    await handlers.callback(make_update(log, 1, data=f"s:{alias}"), None)
    check("فهرست عنوان‌ها", "PersianHive" in texts(log)[0], texts(log)[0])
    check("عنوان «Taxi»", any("Taxi" in t for t in texts(log)), str(texts(log)))
    kb = kb_of(log)
    check("دکمه عنوان", any("Taxi" in b.text for row in kb.inline_keyboard for b in row))

    # ------------------------------------------------------------------ #
    print("\n[گام ۳ — کلیک روی عنوان (سریال)]")
    log.clear()
    await handlers.callback(make_update(log, 1, data=f"r:{alias}:{token}"), None)
    check("در حال دریافت", "در حال دریافت" in texts(log)[0], texts(log)[0])
    header = texts(log)[-1]
    check("پیام فصل", "فصل" in header, header)
    kb = kb_of(log)
    check("دکمه فصل", any("فصل 1" in b.text for row in kb.inline_keyboard for b in row))

    # ------------------------------------------------------------------ #
    print("\n[گام ۴ — کلیک روی فصل]")
    log.clear()
    await handlers.callback(make_update(log, 1, data=f"e:{alias}:1"), None)
    header = texts(log)[-1]
    check("پیام قسمت", "قسمت" in header, header)
    kb = kb_of(log)
    episode_buttons = [b.text for row in kb.inline_keyboard for b in row if "قسمت" in b.text]
    check("دکمه‌های قسمت", len(episode_buttons) >= 5, str(episode_buttons))

    # ------------------------------------------------------------------ #
    print("\n[گام ۵ — کلیک روی قسمت]")
    log.clear()
    await handlers.callback(make_update(log, 1, data=f"p:{alias}:1:1"), None)
    header = texts(log)[-1]
    check("پیام لینک", "لینک" in header, header)
    kb = kb_of(log)
    check("دکمه کیفیت", any("1080p" in b.text or "پخش" in b.text for row in kb.inline_keyboard for b in row),
          str([b.text for row in kb.inline_keyboard for b in row]))

    # ------------------------------------------------------------------ #
    print("\n[گام ۶ — کلیک روی لینک]")
    log.clear()
    await handlers.callback(make_update(log, 1, data=f"l:{alias}:0"), None)
    urls = [t for t in texts(log) if t.startswith("http")]
    check("لینک واقعی ارسال شد", len(urls) == 1, str(urls))
    check("لینک m3u8", urls and ".m3u8" in urls[0], str(urls))
    check("دامنه persianhive", urls and "persianhive.stream" in urls[0], str(urls))
    check("اطلاعات کیفیت", any("کیفیت" in t or "Referer" in t for t in texts(log)), str(texts(log)))

    # ------------------------------------------------------------------ #
    print("\n[گام ۷ — فیلم]")
    log.clear()
    await handlers.text_message(make_update(log, 2, text="sar riz"), None)
    session2 = await handlers.sessions.get(2)
    movies = [r for r in session2.results if r.media_type.value == "movie"]
    check("فیلم پیدا شد", len(movies) >= 1, str(len(movies)))
    if movies:
        mtok = movies[0].extra["token"]
        log.clear()
        await handlers.callback(make_update(log, 2, data=f"r:{alias}:{mtok}"), None)
        header = texts(log)[-1]
        check("پیام لینک فیلم", "لینک پیدا شد" in header, header)
        kb = kb_of(log)
        check("دکمه لینک فیلم", len([b for row in kb.inline_keyboard for b in row]) >= 1)

    # ------------------------------------------------------------------ #
    print("\n[گام ۸ — جستجوی بی‌نتیجه]")
    log.clear()
    await handlers.text_message(make_update(log, 3, text="zzzzqqqxxx-not-a-real-title"), None)
    check("پیام نبود نتیجه", "نتیجه‌ای" in texts(log)[-1], texts(log)[-1])

    print("\n" + "=" * 64)
    print(f"نتیجه: {len(PASSED)} موفق، {len(FAILED)} ناموفق")
    if FAILED:
        print("\nناموفق‌ها:")
        for f in FAILED:
            print("  -", f)
        return 1
    print("جریان کامل با داده‌ی واقعی سبز ✅")
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
