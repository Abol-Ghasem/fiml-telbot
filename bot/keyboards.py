"""Inline keyboard builders.

Telegram limits ``callback_data`` to 64 bytes, so we never inline long payloads:
every button carries a short token that maps to a server-side session entry.
"""

from __future__ import annotations

from telegram import InlineKeyboardButton, InlineKeyboardMarkup

from .models import MediaDetail, MediaType, SearchResult
from .utils import shorten

# Callback prefixes.
CB_SITE = "s"          # s<token>            -> pick a source
CB_RESULT = "r"        # r<token>            -> pick a search result
CB_SEASON = "e"        # e<token>            -> pick a season
CB_EPISODE = "p"       # p<token>            -> pick an episode
CB_LINK = "l"          # l<token>            -> pick a link
CB_BACK = "b"          # b<token>            -> go back
CB_PAGE = "g"          # g<token>            -> paginate a list
CB_HOME = "home"
CB_SEARCH = "search"
CB_CLOSE = "close"


def glass(text: str, callback_data: str) -> InlineKeyboardButton:
    """A 'glass' style button: rounded look via the unicode bracket pair."""
    return InlineKeyboardButton(f"🪟 {text}", callback_data=callback_data)


def _fit(callback_data: str, limit: int = 64) -> str:
    """Trim a callback payload so it always fits Telegram's 64-byte limit."""
    data = callback_data.encode("utf-8")
    if len(data) <= limit:
        return callback_data
    return data[:limit].decode("utf-8", "ignore")


def site_keyboard(sites: list[tuple[str, str, int]], prefix: str = "s") -> InlineKeyboardMarkup:
    """Buttons for every source that returned at least one result.

    ``sites`` holds ``(short_alias, display_name, count)`` tuples.
    """
    rows: list[list[InlineKeyboardButton]] = []
    row: list[InlineKeyboardButton] = []
    for key, name, count in sites:
        row.append(glass(f"{name} ({count})", _fit(f"{prefix}:{key}")))
        if len(row) == 2:
            rows.append(row)
            row = []
    if row:
        rows.append(row)
    rows.append([glass("🔍 جستجوی دیگر", CB_SEARCH)])
    return InlineKeyboardMarkup(rows)


def result_keyboard(
    results: list[SearchResult], site_key: str, prefix: str = "r"
) -> InlineKeyboardMarkup:
    """Buttons for the titles found on one site.

    ``site_key`` must already be a *short* alias (see
    :class:`bot.handlers.BotHandlers`); the raw source key can be too long for
    Telegram's 64-byte ``callback_data`` limit.
    """
    rows: list[list[InlineKeyboardButton]] = []
    row: list[InlineKeyboardButton] = []
    for res in results:
        icon = "🎬" if res.media_type is MediaType.MOVIE else "📺"
        label = f"{icon} {shorten(res.title, 32)}"
        row.append(glass(label, _fit(f"{prefix}:{site_key}:{res.extra.get('token', '')}")))
        if len(row) == 2:
            rows.append(row)
            row = []
    if row:
        rows.append(row)
    rows.append(
        [
            glass("🔙 سایت‌ها", f"{CB_BACK}:sites"),
            glass("🔍 جستجوی دیگر", CB_SEARCH),
        ]
    )
    return InlineKeyboardMarkup(rows)


def season_keyboard(detail: MediaDetail, prefix: str = "e", site_key: str = "") -> InlineKeyboardMarkup:
    """Buttons for every season of a series."""
    key = site_key or detail.source
    rows: list[list[InlineKeyboardButton]] = []
    row: list[InlineKeyboardButton] = []
    for season in detail.seasons:
        row.append(glass(f"فصل {season.number}", _fit(f"{prefix}:{key}:{season.number}")))
        if len(row) == 3:
            rows.append(row)
            row = []
    if row:
        rows.append(row)
    rows.append([glass("🔙 نتایج", f"{CB_BACK}:{key}")])
    return InlineKeyboardMarkup(rows)


def episode_keyboard(
    detail: MediaDetail, season_number: int, prefix: str = "p", site_key: str = ""
) -> InlineKeyboardMarkup:
    """Buttons for every episode of one season."""
    key = site_key or detail.source
    season = next((s for s in detail.seasons if s.number == season_number), None)
    rows: list[list[InlineKeyboardButton]] = []
    if season:
        row: list[InlineKeyboardButton] = []
        for ep in season.episodes:
            row.append(glass(f"قسمت {ep.number}", _fit(f"{prefix}:{key}:{season_number}:{ep.number}")))
            if len(row) == 3:
                rows.append(row)
                row = []
        if row:
            rows.append(row)
    rows.append([glass("🔙 فصل‌ها", f"{CB_BACK}:{key}:seasons")])
    return InlineKeyboardMarkup(rows)


def link_keyboard(
    links, source_key: str, back_to: str = "", prefix: str = "l"
) -> InlineKeyboardMarkup:
    """Buttons for every quality / download link."""
    rows: list[list[InlineKeyboardButton]] = []
    row: list[list[InlineKeyboardButton]] = []
    for index, link in enumerate(links):
        label = _link_label(link, index)
        row.append([glass(label, _fit(f"{prefix}:{source_key}:{index}"))])
    if row:
        rows.extend(row)
    if back_to:
        rows.append([glass("🔙 بازگشت", back_to)])
    return InlineKeyboardMarkup(rows)


def _link_label(link, index: int) -> str:
    from .utils import shorten

    parts: list[str] = []
    if link.quality:
        parts.append(f"🎥 {link.quality}")
    if link.dub:
        parts.append("🗣 دوبله")
    if link.subtitle:
        parts.append(f"💬 {link.subtitle}")
    if not parts:
        # No quality/subtitle metadata: fall back to the link kind.
        if link.kind == "stream":
            parts.append("📡 پخش آنلاین")
        else:
            parts.append("🎬 دانلود")
    if link.note and link.note not in ("HLS",):
        parts.append(f"· {link.note}")
    if link.size:
        parts.append(f"({link.size})")
    return shorten(" ".join(parts), 44)


def page_keyboard(
    items: list[str], page: int, total_pages: int, prefix: str = "g"
) -> InlineKeyboardMarkup:
    """Simple pagination row."""
    row = []
    if page > 0:
        row.append(glass("◀️ قبلی", f"{prefix}:{page - 1}"))
    row.append(glass(f"{page + 1}/{max(total_pages, 1)}", "noop"))
    if page + 1 < total_pages:
        row.append(glass("بعدی ▶", f"{prefix}:{page + 1}"))
    return InlineKeyboardMarkup([row])


def home_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        [
            [glass("🔍 جستجوی فیلم یا سریال", CB_SEARCH)],
            [glass("ℹ️ راهنما", "help"), glass("🔄 به‌روزرسانی", "refresh")],
        ]
    )


def back_home_row() -> list[list[InlineKeyboardButton]]:
    return [[glass("🏠 صفحه اصلی", CB_HOME)]]
