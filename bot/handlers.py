"""Telegram handlers implementing the search → site → title → links flow."""

from __future__ import annotations

import logging

from telegram import InlineKeyboardButton, InlineKeyboardMarkup, Update
from telegram.constants import ParseMode
from telegram.error import BadRequest, TelegramError
from telegram.ext import (
    Application,
    CallbackQueryHandler,
    CommandHandler,
    ContextTypes,
    MessageHandler,
    filters,
)

from .keyboards import (
    CB_BACK,
    CB_CLOSE,
    CB_EPISODE,
    CB_HOME,
    CB_LINK,
    CB_PAGE,
    CB_RESULT,
    CB_SEARCH,
    CB_SEASON,
    CB_SITE,
    back_home_row,
    episode_keyboard,
    glass,
    home_keyboard,
    link_keyboard,
    result_keyboard,
    season_keyboard,
    site_keyboard,
)
from .models import MediaType, SearchResult
from .search import SearchService
from .sessions import SessionManager, TokenStore
from .utils import html, shorten

log = logging.getLogger(__name__)

WELCOME = (
    "🎬 <b>ربات جستجوی فیلم و سریال</b>\n\n"
    "نام فیلم یا سریال را بفرست و ربات همه‌ی سایت‌ها را همزمان جستجو می‌کند.\n"
    "اول سایت‌هایی که نتیجه داشتند را نشان می‌دهد، بعد عنوان‌ها و در آخر "
    "لینک تمام کیفیت‌ها، زیرنویس و دوبله‌ها.\n\n"
    "🔹 <b>فیلم</b> → لینک همه کیفیت‌ها\n"
    "🔹 <b>سریال</b> → انتخاب فصل، سپس قسمت، سپس لینک‌ها\n\n"
    "فقط نام را بفرست 👇"
)

HELP = (
    "<b>راهنما</b>\n\n"
    "• نام فیلم/سریال را مستقیم بفرست (فارسی یا انگلیسی).\n"
    "• دکمه‌های شیشه‌ای را بزن تا بین سایت‌ها، عنوان‌ها، فصل‌ها و قسمت‌ها جابه‌جا شوی.\n"
    "• دکمه‌ی «جستجوی دیگر» برای شروع یک جستجوی تازه است.\n"
    "• لینک‌های دانلود مستقیم‌اند؛ بعضی CDNها فقط با IP ایران پاسخ می‌دهند."
)


class BotHandlers:
    """All Telegram handlers of the bot."""

    def __init__(self, service: SearchService) -> None:
        self.service = service
        self.sessions = SessionManager()
        self.tokens = TokenStore()
        # Telegram limits callback_data to 64 bytes, so source keys are mapped
        # to short aliases and the real key is kept server-side.
        self._aliases: dict[str, str] = {}
        self._alias_map: dict[str, str] = {}

    def _alias(self, source_key: str) -> str:
        """Return (and lazily create) the short alias of a source key."""
        if source_key not in self._aliases:
            alias = f"s{len(self._aliases)}"
            self._aliases[source_key] = alias
            self._alias_map[alias] = source_key
        return self._aliases[source_key]

    def _resolve_alias(self, alias: str) -> str:
        """Map a short alias back to the real source key."""
        return self._alias_map.get(alias, alias)

    # ------------------------------------------------------------------ #
    # Registration
    # ------------------------------------------------------------------ #
    def register(self, app: Application) -> None:
        app.add_handler(CommandHandler("start", self.start))
        app.add_handler(CommandHandler("help", self.help))
        app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, self.text_message))
        app.add_handler(CallbackQueryHandler(self.callback))

    # ------------------------------------------------------------------ #
    # Commands & text
    # ------------------------------------------------------------------ #
    async def start(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        await update.effective_message.reply_text(
            WELCOME, parse_mode=ParseMode.HTML, reply_markup=home_keyboard()
        )

    async def help(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        await update.effective_message.reply_text(
            HELP, parse_mode=ParseMode.HTML, reply_markup=home_keyboard()
        )

    async def text_message(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        """A plain text message is treated as a search query."""
        query = (update.effective_message.text or "").strip()
        if not query:
            return
        if len(query) > 120:
            query = query[:120]
        await self._run_search(update, query)

    # ------------------------------------------------------------------ #
    # Search flow
    # ------------------------------------------------------------------ #
    async def _run_search(self, update: Update, query: str) -> None:
        message = update.effective_message
        session = await self.sessions.reset(update.effective_user.id)
        session.query = query
        # The query is user input: escape it before putting it in an HTML message.
        safe_query = html.escape(shorten(query, 40))

        status = await message.reply_text(
            f"🔎 در حال جستجوی «{safe_query}» در همه‌ی سایت‌ها…",
            parse_mode=ParseMode.HTML,
        )
        try:
            aggregate = await self.service.search(query, limit_per_source=8)
        except Exception as exc:  # noqa: BLE001
            log.exception("search failed")
            await status.edit_text(
                f"❌ خطا در جستجو: {html.escape(shorten(str(exc), 120))}",
                parse_mode=ParseMode.HTML,
            )
            return

        all_results: list[SearchResult] = []
        for outcome in aggregate.outcomes:
            all_results.extend(outcome.results)
        session.set_results(all_results)

        if not all_results:
            failed = aggregate.failed_sources
            extra = ""
            if failed:
                names = "، ".join(o.name for o in failed[:6])
                extra = f"\n\n⚠️ این سایت‌ها پاسخ ندادند: {names}"
            await status.edit_text(
                f"❌ نتیجه‌ای برای «{safe_query}» پیدا نشد.{extra}",
                parse_mode=ParseMode.HTML,
                reply_markup=InlineKeyboardMarkup(back_home_row()),
            )
            return

        # Give every result a short token so buttons stay small.
        for res in all_results:
            res.extra["token"] = await self.tokens.put(res)

        sites = [
            (self._alias(outcome.key), outcome.name, len(outcome.results))
            for outcome in aggregate.outcomes
            if outcome.results
        ]
        lines = [f"✅ «{safe_query}» — {len(all_results)} نتیجه در {len(sites)} سایت:", ""]
        for key, name, count in sites:
            lines.append(f"• <b>{html.escape(name)}</b> — {count} نتیجه")
        failed = aggregate.failed_sources
        if failed:
            lines.append("")
            lines.append(
                "⚠️ " + "، ".join(html.escape(o.name) for o in failed[:5]) + " پاسخ ندادند."
            )

        await status.edit_text(
            "\n".join(lines),
            parse_mode=ParseMode.HTML,
            reply_markup=site_keyboard(sites),
        )

    # ------------------------------------------------------------------ #
    # Callbacks
    # ------------------------------------------------------------------ #
    async def callback(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        query = update.callback_query
        await query.answer()
        data = query.data or ""
        if ":" in data:
            head, _, rest = data.partition(":")
        else:
            head, rest = data, ""

        try:
            if head == CB_SITE:
                await self._cb_site(update, rest)
            elif head == CB_RESULT:
                await self._cb_result(update, rest)
            elif head == CB_SEASON:
                await self._cb_season(update, rest)
            elif head == CB_EPISODE:
                await self._cb_episode(update, rest)
            elif head == CB_LINK:
                await self._cb_link(update, rest)
            elif head == CB_BACK:
                await self._cb_back(update, rest)
            elif head == CB_PAGE:
                await query.message.edit_text("ℹ️ این بخش صفحه‌بندی ندارد.")
            elif data == CB_SEARCH:
                await query.message.reply_text(
                    "🔍 نام فیلم یا سریال را بفرست.",
                    reply_markup=InlineKeyboardMarkup(back_home_row()),
                )
            elif data == CB_HOME:
                await query.message.reply_text(
                    WELCOME, parse_mode=ParseMode.HTML, reply_markup=home_keyboard()
                )
            elif data == CB_CLOSE:
                await query.message.delete()
            elif data == "help":
                await query.message.reply_text(
                    HELP, parse_mode=ParseMode.HTML, reply_markup=home_keyboard()
                )
            elif data == "refresh":
                session = await self.sessions.get(update.effective_user.id)
                if session.query:
                    await self._run_search(update, session.query)
                else:
                    await query.message.reply_text("ابتدا یک جستجو انجام بده.")
            else:
                await query.message.reply_text("⚠️ دکمه‌ی ناشناخته.")
        except BadRequest as exc:
            log.debug("bad request: %s", exc)
        except TelegramError as exc:
            log.warning("telegram error: %s", exc)

    # ------------------------------------------------------------------ #
    async def _cb_site(self, update: Update, alias: str) -> None:
        query = update.callback_query
        site_key = self._resolve_alias(alias)
        session = await self.sessions.get(update.effective_user.id)
        hits = session.site_hits.get(site_key, [])
        if not hits:
            await query.message.reply_text("نتیجه‌ای برای این سایت باقی نمانده است.")
            return
        source = self.service.sources.get(site_key)
        name = source.name if source else site_key
        lines = [f"🎬 نتایج <b>{html.escape(name)}</b> برای «{html.escape(shorten(session.query, 30))}»:", ""]
        for res in hits[:10]:
            icon = "🎬" if res.media_type is MediaType.MOVIE else "📺"
            year = f" ({res.year})" if res.year else ""
            lines.append(f"{icon} {html.escape(shorten(res.title, 40))}{year}")
        await query.message.reply_text(
            "\n".join(lines),
            parse_mode=ParseMode.HTML,
            reply_markup=result_keyboard(hits, alias),
        )

    async def _cb_result(self, update: Update, rest: str) -> None:
        query = update.callback_query
        alias, _, token = rest.partition(":")
        result = await self.tokens.get(token)
        if not isinstance(result, SearchResult):
            await query.message.reply_text("⏳ این نتیجه منقضی شده است. دوباره جستجو کنید.")
            return

        source = self.service.sources.get(result.source)
        if source is None:
            await query.message.reply_text("این سایت در دسترس نیست.")
            return

        status = await query.message.reply_text(
            f"⏳ در حال دریافت اطلاعات «{html.escape(shorten(result.title, 40))}» از {html.escape(source.name)}…"
        )
        try:
            detail = await source.detail(result)
        except Exception as exc:  # noqa: BLE001
            log.warning("detail failed for %s: %s", result.source, exc)
            await status.edit_text(
                f"❌ دریافت اطلاعات از {source.name} ممکن نشد:\n{shorten(str(exc), 150)}"
            )
            return

        session = await self.sessions.get(update.effective_user.id)
        session.detail = detail

        if detail.media_type is MediaType.SERIES and detail.seasons:
            total_eps = sum(len(s.episodes) for s in detail.seasons)
            header = (
                f"📺 <b>{html.escape(shorten(detail.title, 45))}</b>\n"
                f"{html.escape(self.service.sources[detail.source].name) if detail.source in self.service.sources else ''}"
                f" — {len(detail.seasons)} فصل، {total_eps} قسمت\n\n"
                "اول فصل را انتخاب کن:"
            )
            await status.edit_text(
                header,
                parse_mode=ParseMode.HTML,
                reply_markup=season_keyboard(detail, site_key=alias),
            )
            return

        if detail.media_type is MediaType.SERIES:
            await status.edit_text(
                f"📺 <b>{shorten(detail.title, 45)}</b>\nقسمتی برای این سریال پیدا نشد.",
                parse_mode=ParseMode.HTML,
                reply_markup=InlineKeyboardMarkup(back_home_row()),
            )
            return

        links = detail.links
        if not links:
            await status.edit_text(
                f"🎬 <b>{html.escape(shorten(detail.title, 45))}</b>\nلینکی برای این عنوان پیدا نشد.",
                parse_mode=ParseMode.HTML,
                reply_markup=InlineKeyboardMarkup(back_home_row()),
            )
            return

        header = (
            f"🎬 <b>{html.escape(shorten(detail.title, 45))}</b>\n"
            f"{len(links)} لینک پیدا شد — کیفیت/دوبله/زیرنویس را انتخاب کن:"
        )
        await status.edit_text(
            header,
            parse_mode=ParseMode.HTML,
            reply_markup=link_keyboard(links, alias, back_to=f"{CB_BACK}:{alias}"),
        )

    async def _cb_season(self, update: Update, rest: str) -> None:
        query = update.callback_query
        alias, _, season_no = rest.partition(":")
        source_key = self._resolve_alias(alias)
        session = await self.sessions.get(update.effective_user.id)
        detail = session.detail
        if detail is None or detail.source != source_key:
            await query.message.reply_text("⏳ اطلاعات منقضی شده. دوباره جستجو کنید.")
            return
        season = next((s for s in detail.seasons if s.number == int(season_no)), None)
        if season is None:
            await query.message.reply_text("این فصل پیدا نشد.")
            return
        lines = [
            f"📺 <b>{html.escape(shorten(detail.title, 40))}</b> — فصل {season.number}",
            "",
            "قسمت را انتخاب کن:",
        ]
        await query.message.reply_text(
            "\n".join(lines),
            parse_mode=ParseMode.HTML,
            reply_markup=episode_keyboard(detail, season.number, site_key=alias),
        )

    async def _cb_episode(self, update: Update, rest: str) -> None:
        query = update.callback_query
        parts = rest.split(":")
        if len(parts) < 3:
            await query.message.reply_text("⚠️ درخواست نامعتبر.")
            return
        alias = parts[0]
        source_key = self._resolve_alias(alias)
        season_no, ep_no = int(parts[1]), int(parts[2])
        session = await self.sessions.get(update.effective_user.id)
        detail = session.detail
        if detail is None or detail.source != source_key:
            await query.message.reply_text("⏳ اطلاعات منقضی شده. دوباره جستجو کنید.")
            return

        season = next((s for s in detail.seasons if s.number == season_no), None)
        episode = next((e for e in season.episodes if e.number == ep_no), None) if season else None
        if episode is None:
            await query.message.reply_text("این قسمت پیدا نشد.")
            return

        links = list(episode.links)
        status = None
        if not links:
            # Fall back to the source's own detail fetch for that episode.
            source = self.service.sources.get(source_key)
            if source is not None:
                status = await query.message.reply_text("⏳ در حال دریافت لینک قسمت…")
                try:
                    ep_result = SearchResult(
                        source=source_key,
                        media_type=MediaType.SERIES,
                        title=episode.title,
                        url=episode.url,
                    )
                    ep_detail = await source.detail(ep_result)
                    links = ep_detail.links
                except Exception as exc:  # noqa: BLE001
                    log.warning("episode detail failed: %s", exc)
                    links = []

        if not links:
            if status is not None:
                await status.edit_text(
                    "برای این قسمت لینکی پیدا نشد. سایت دیگری را امتحان کنید."
                )
            else:
                await query.message.reply_text(
                    "برای این قسمت لینکی پیدا نشد. سایت دیگری را امتحان کنید."
                )
            return

        header = (
            f"📺 <b>{html.escape(shorten(detail.title, 38))}</b>\n"
            f"فصل {season_no} • قسمت {ep_no} — {len(links)} لینک:\n"
            "کیفیت/دوبله/زیرنویس را انتخاب کن:"
        )
        if status is not None:
            await status.edit_text(
                header,
                parse_mode=ParseMode.HTML,
                reply_markup=link_keyboard(
                    links, alias, back_to=f"{CB_BACK}:{alias}:seasons"
                ),
            )
            return

        await query.message.reply_text(
            header,
            parse_mode=ParseMode.HTML,
            reply_markup=link_keyboard(
                links, alias, back_to=f"{CB_BACK}:{alias}:seasons"
            ),
        )

    async def _cb_link(self, update: Update, rest: str) -> None:
        query = update.callback_query
        parts = rest.split(":")
        if len(parts) < 2:
            await query.message.reply_text("⚠️ درخواست نامعتبر.")
            return
        alias = parts[0]
        source_key = self._resolve_alias(alias)
        try:
            index = int(parts[1])
        except ValueError:
            await query.message.reply_text("⚠️ درخواست نامعتبر.")
            return

        session = await self.sessions.get(update.effective_user.id)
        detail = session.detail
        links: list = []
        if detail is not None and detail.source == source_key:
            links = detail.links
        if not links:
            await query.message.reply_text("⏳ اطلاعات منقضی شده. دوباره جستجو کنید.")
            return
        if index < 0 or index >= len(links):
            await query.message.reply_text("این لینک پیدا نشد.")
            return

        link = links[index]
        source = self.service.sources.get(source_key)
        source_name = source.name if source else source_key
        extra = []
        if link.quality:
            extra.append(f"کیفیت: <b>{html.escape(str(link.quality))}</b>")
        if link.size:
            extra.append(f"حجم: <b>{html.escape(str(link.size))}</b>")
        if link.dub:
            extra.append("دوبله فارسی ✅")
        if link.subtitle:
            extra.append(f"زیرنویس: {html.escape(str(link.subtitle))}")
        if link.note:
            extra.append(f"سرور: {html.escape(str(link.note))}")
        if link.referer:
            extra.append(f"Referer: <code>{html.escape(str(link.referer))}</code>")

        text = (
            f"🔗 <b>لینک دانلود</b>\n"
            f"سایت: {html.escape(source_name)}\n" + ("\n".join(extra) if extra else "")
        )
        await query.message.reply_text(
            text,
            parse_mode=ParseMode.HTML,
            reply_markup=InlineKeyboardMarkup(
                [
                    [InlineKeyboardButton("📥 باز کردن لینک", url=link.url)],
                    [glass("🔙 بازگشت", f"{CB_BACK}:{alias}")],
                ]
            ),
        )
        # The actual URL is sent as a separate plain message so it stays tappable.
        await query.message.reply_text(
            link.url,
            disable_web_page_preview=True,
            reply_markup=InlineKeyboardMarkup(
                [[glass("✅ تأیید شد", "noop")]]
            ),
        )

    async def _cb_back(self, update: Update, rest: str) -> None:
        query = update.callback_query
        session = await self.sessions.get(update.effective_user.id)
        parts = rest.split(":") if rest else []

        if not parts:
            await self._back_to_sites(update, session)
            return
        if parts[-1] == "seasons":
            detail = session.detail
            if detail is None:
                await self._back_to_sites(update, session)
                return
            await query.message.reply_text(
                f"📺 <b>{html.escape(shorten(detail.title, 40))}</b>\nفصل را انتخاب کن:",
                parse_mode=ParseMode.HTML,
                reply_markup=season_keyboard(detail, site_key=parts[0] if parts else ""),
            )
            return

        # parts[0] is a source key -> back to that site's result list.
        alias = parts[0]
        site_key = self._resolve_alias(alias)
        hits = session.site_hits.get(site_key, [])
        if not hits:
            await self._back_to_sites(update, session)
            return
        source = self.service.sources.get(site_key)
        name = source.name if source else site_key
        lines = [f"🎬 نتایج <b>{html.escape(name)}</b>:", ""]
        for res in hits[:10]:
            icon = "🎬" if res.media_type is MediaType.MOVIE else "📺"
            lines.append(f"{icon} {shorten(res.title, 40)}")
        await query.message.reply_text(
            "\n".join(lines),
            parse_mode=ParseMode.HTML,
            reply_markup=result_keyboard(hits, alias),
        )

    async def _back_to_sites(self, update: Update, session) -> None:
        if not session.site_hits:
            await update.callback_query.message.reply_text(
                "ابتدا یک جستجو انجام بده.", reply_markup=home_keyboard()
            )
            return
        sites = []
        for key, hits in session.site_hits.items():
            source = self.service.sources.get(key)
            sites.append((self._alias(key), source.name if source else key, len(hits)))
        await update.callback_query.message.reply_text(
            "سایت‌هایی که نتیجه داشتند:",
            reply_markup=site_keyboard(sites),
        )
