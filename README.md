# 🎬 فیلم‌تل‌بات — ربات تلگرامی جستجوی فیلم و سریال

ربات تلگرامی با پایتون که نام فیلم/سریال را از کاربر می‌گیرد، **همه‌ی سایت‌ها را همزمان جستجو می‌کند** و نتایج را در قالب **دکمه‌های شیشه‌ای (inline)** نمایش می‌دهد.

---

## جریان کار

```
کاربر نام فیلم را می‌فرست
        ↓
ربات همزمان ۱۲ سایت را جستجو می‌کند
        ↓
۱) فهرست سایت‌هایی که نتیجه داشتند  →  دکمه «🪟 HexDL (۸)»
        ↓ کلیک روی سایت
۲) فهرست عنوان‌های همان سایت         →  دکمه «🪟 🎬 Taxi 1998»
        ↓ کلیک روی عنوان
   ┌──────────────────────────────────────────────────┐
   │ فیلم  → مستقیم لینک همه‌ی کیفیت‌ها/دوبله/زیرنویس │
   │ سریال → ابتدا انتخاب فصل                          │
   │          ↓ سپس انتخاب قسمت                        │
   │          ↓ سپس لینک‌های همان قسمت                  │
   └──────────────────────────────────────────────────┘
```

هر لینک به‌صورت یک **دکمه جدا** نمایش داده می‌شود که روی برچسبش کیفیت، حجم، دوبله و زیرنویس نوشته شده
(مثلاً `🎥 1080p 🗣 دوبله 💬 سافت‌ساب (2.4 GB)`). با کلیک روی دکمه، آدرس کامل لینک به‌صورت یک پیام
قابل‌کلیک فرستاده می‌شود.

---

## سایت‌های پشتیبانی‌شده

| # | سایت | کلید | روش جستجو | روش استخراج لینک |
|---|-------|------|-----------|------------------|
| ۱ | **HexDL** | `hexdl` | `wp-json/hexdl/v1/search` | `h3x.ir` / GapFilm |
| ۲ | **DornaTV** | `dornatv` | AJAX `ajaxSearch` | لینک امضادار `parsdl.top` / `dldorna.top` |
| ۳ | **Film2Media** | `f2mb` | `POST /quick-search` (Meilisearch) | MKV روی `abrtech.top` |
| ۴ | **CartoonFlix** | `cartoonflix` | `wp-json/wp/v2/posts` | Gapfilm + `playonline` |
| ۵ | **Film2Movie** | `film2movie` | `wp-json/wp/v2/posts` | `ftk.pw` / `salamcinama.ir` |
| ۶ | **DonyayeSerial** | `donyayeserial` | AJAX `live_func` | `fardadkhodro-host.top` |
| ۷ | **FarsiLand** | `farsiland` | `/?s=` | `POST /get/` با `fileid` |
| ۸ | **FarsiPlex** | `farsiplex` | `/?s=` | REST `dooplayer/v2` → embed |
| ۹ | **FarsiHub** | `farsihub` | MasVideos `wp-json` | `stream.farsicdn.co` |
| ۱۰ | **IranianMovieBox** | `iranianmoviebox` | MasVideos `wp-json` | `stream.farsicdn.co` |
| ۱۱ | **Namakade** | `namakade` | `search?page=livesearch` | MP4 / HLS |
| ۱۲ | **PersianHive** | `persianhive` | ایندکس آفلاین داخلی | HLS با `Referer` |

> **نکته:** `filmkio` به‌دلیل اشتراکی‌شدن لینک‌ها فعال نشده است. اگر خواستید، کافی است فایل
> `bot/sources/filmkio.py` را بسازید و در `bot/sources/__init__.py` ثبتش کنید.

---

## نصب و اجرا

### ۱) پیش‌نیازها

```bash
python3 -m venv .venv
source .venv/bin/activate        # ویندوز: .venv\Scripts\activate
pip install -r requirements.txt
```

### ۲) تنظیم توکن

```bash
cp .env.example .env
# سپس داخل .env مقدار BOT_TOKEN را بگذارید
```

توکن را از [@BotFather](https://t.me/BotFather) بگیرید.

### ۳) اجرا

```bash
python run.py
# یا
python -m bot
```

---

## ساختار پروژه

```
.
├── run.py                     # اسکریپت اجرا
├── requirements.txt
├── .env                       # توکن (در گیت نیست)
├── bot/
│   ├── __main__.py            # نقطه‌ی شروع
│   ├── config.py              # خواندن تنظیمات از .env
│   ├── handlers.py            # هندلرهای تلگرام و جریان گفتگو
│   ├── keyboards.py           # ساخت دکمه‌های شیشه‌ای
│   ├── models.py              # مدل‌های داده (SearchResult, MediaDetail, ...)
│   ├── search.py              # جستجوی همزمان و ایزوله‌کردن خطای هر سایت
│   ├── sessions.py            # نشست‌ها و توکن‌های کوتاه callback
│   ├── utils.py               # ابزارهای scraping و نرمال‌سازی متن
│   ├── data/
│   │   └── persianhive-index.js   # ایندکس آفلاین PersianHive
│   └── sources/
│       ├── __init__.py        # رجیستری سایت‌ها
│       ├── base.py            # کلاس پایه‌ی همه‌ی سایت‌ها
│       ├── hexdl.py  donyayeserial.py  dornatv.py  f2mb.py
│       ├── cartoonflix.py  film2movie.py  farsiland.py  farsiplex.py
│       ├── farsihub.py  iranianmoviebox.py  namakade.py  persianhive.py
└── tests/
    ├── test_parsing.py        # تست آفلاین پارس هر سایت
    └── test_flow.py           # تست شبیه‌سازی‌شده‌ی کل جریان ربات
```

---

## تست

```bash
.venv/bin/python tests/test_parsing.py    # ۱۰۹ تست پارس
.venv/bin/python tests/test_flow.py       # ۳۰ تست جریان گفتگو
```

هر دو تست کاملاً **آفلاین** هستند و هیچ درخواست شبکه‌ای نمی‌فرستند.

---

## نکات فنی

- **محدودیت ۶۴ بایتی `callback_data`:** عنوان‌ها و آدرس‌ها داخل دکمه‌ها جا نمی‌شوند؛ به‌جایشان یک
  **توکن کوتاه** سمت سرور نگه‌داری می‌شود و کلید سایت‌ها با یک **نام مستعار کوتاه** (`s0`, `s1`, …)
  جایگزین می‌گردد.
- **ایزوله‌شدن خطا:** اگر یک سایت خطا بدهد یا چالش ضدربات نشان دهد، بقیه‌ی سایت‌ها نتیجه‌ی خود را
  نشان می‌دهند و نام سایت‌های خراب در انتهای پیام گزارش می‌شود.
- **کش:** نتایج جستجو ۱۰ دقیقه و جزئیات ۱۵ دقیقه کش می‌شوند (کش درون‌حافظه‌ای).
- **دامنه‌های فقط-ایران:** لینک‌های `salamcinama.ir` و `upera.tv` حذف می‌شوند چون از خارج ایران
  پاسخ نمی‌دهند. `fardadkhodro-host.top` و `abrtech.top` هم محدودیت IP ایران دارند.
- **دامنه‌های چرخشی:** `farsihub`، `iranianmoviebox` و `donyayeserial` دامنه‌ی فعال‌شان را از صفحه‌ی
  ورود کشف می‌کنند و یک ساعت نگه می‌دارند.

---

## ⚠️ مسئولیت

این ربات فقط لینک‌هایی را که سایت‌ها به‌صورت عمومی منتشر کرده‌اند نمایش می‌دهد.
مسئولیت استفاده از محتوا بر عهده‌ی کاربر است؛ فقط محتوایی را ببینید که حق تماشای آن را دارید.
