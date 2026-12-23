# AI Code Dash

<img src="docs/logo.png" width="180" alt="AI Code Dash">

داشبورد سبک، فارسی و راست‌چین برای دیدن لیمیت و مصرف ابزارهای کدنویسی هوش مصنوعی روی همین سیستم: **Claude Code**، و اگر نصب باشند **OpenAI Codex** و **Google Antigravity**.

- لیمیت هر سه ابزار کنار هم، با زمان ریست و اینکه الان کدام سهمیه خالی بیشتری دارد.
- هزینه تخمینی، توکن، پروژه‌ها، نشست‌ها، متن گفت‌وگوها و آنالیز؛ برای هر ابزار جدا یا همه با هم.
- ربات تلگرام (اختیاری): هشدار لیمیت هر سه ابزار، و شروع، ادامه و تأیید کارهای آن‌ها از گوشی.

AI Code Dash ابزاری مستقل است و وابسته به Anthropic، OpenAI، Google یا Telegram یا مورد تأیید آن‌ها نیست. نام‌ها و نشان‌های Claude، Codex، Antigravity و Telegram از آنِ صاحبانشان است. (نام پیشین این برنامه ClaudeDash بود.)

![نمای کلی AI Code Dash با داده ساختگی](docs/screenshot.png)

(تصویر با داده ساختگی است. [English summary](#english) در پایان صفحه.)

- فقط ویندوز. داده‌ها را از فایل‌های محلی `~/.claude` و `~/.claude.json` می‌خواند (و فقط‌خواندنی از `~/.codex` و `~/.gemini/antigravity*`).
- سرور فقط روی `127.0.0.1` گوش می‌دهد. داشبورد در تلگرام (اختیاری، خاموش به‌طور پیش‌فرض) با تونل frp از راه سرور خودتان باز می‌شود؛ پایین‌تر.

ارتباط‌های بیرونی:

| مقصد | کی | چه چیزی |
|---|---|---|
| `api.anthropic.com/api/oauth/usage` | برای کارت محدودیت‌ها و گزارش ربات، فقط وقتی داده تازه از نوار وضعیت Claude Code نیست؛ حداکثر هر ۵ دقیقه و فقط اگر از آخرین خواندن پیام تازه‌ای آمده یا پنجره‌ای ریست شده (بی‌کاری: هر ۳۰ دقیقه؛ پس از خطای 429 فاصله تا ۱ ساعت بیشتر می‌شود) | توکن ورود Claude Code (`~/.claude/.credentials.json`)؛ توکن به صفحه داده نمی‌شود. این نشانی مستند رسمی ندارد |
| سرورهای OpenAI و Google، از راه CLI خودشان | وقتی «نمای کلی» یا آنالیز باز است یا گزارش ربات روشن است؛ برای هر کدام حداکثر هر ۵ دقیقه، و اگر فایل‌های محلی مصرف تازه‌ای نشان ندهند هر ۳۰ دقیقه | AI Code Dash دستور `codex app-server` و `agy -p /usage` را در پس‌زمینه اجرا می‌کند تا لیمیت را بگیرد. این دو با ورود خودشان می‌پرسند؛ AI Code Dash توکن آن‌ها را نمی‌خواند، مدلی صدا زده نمی‌شود و سهمیه‌ای مصرف نمی‌شود |
| `fonts.googleapis.com` و `fonts.gstatic.com` | باز شدن داشبورد در مرورگر | دانلود فونت وزیرمتن |
| `api.telegram.org` | فقط وقتی `bot.json` توکن دارد | گزارش‌ها، دستورها، پرسش‌های اجازه (با متن دستور یا بخشی از فایل) و پاسخ‌های Claude |
| `claude.ai` | فقط با کلیک روی افزونه کروم | خواندن تاریخ تمدید پلن |
| `api.github.com` | باز شدن داشبورد؛ حداکثر روزی یک بار | پرسیدن شماره آخرین نسخه AI Code Dash؛ داده‌ای از شما فرستاده نمی‌شود |
| سرور frps خودتان | فقط وقتی `bot.json` بخش `tunnel` دارد | داده‌های فقط‌خواندنی داشبورد که مینی‌اپ تلگرام می‌خواهد |
| `telegram.org` | فقط در مینی‌اپ تلگرام | اسکریپت مینی‌اپ تلگرام |

اجراهایی که از داشبورد یا ربات شروع می‌کنید خود Claude Code (در ربات، به انتخاب شما Codex یا Antigravity) هستند و مثل همیشه با سرور سازنده خودشان کار می‌کنند.

## نصب

پیش‌نیاز: ویندوز ۱۰ یا ۱۱، و Claude Code (برنامه دسکتاپ Claude یا CLI) که روی همین سیستم نصب شده و واردشده باشد.

**راه ۱: برنامه آماده (بدون Python)**

1. `AICodeDash.zip` را از [Releases](https://github.com/akmfad1/AICodeDash/releases) دانلود و در پوشه‌ای که اجازه نوشتن دارید باز کنید (نه `Program Files`)؛ خود zip پوشه `AICodeDash` را می‌سازد.
2. `AICodeDash.exe` را اجرا کنید. راهنمای کامل در `START-HERE.html` کنار آن است.

**راه ۲: از کد**

1. Python را از [python.org](https://www.python.org/downloads/windows/) نصب کنید و گزینه **Add python.exe to PATH** را بزنید. روی Python 3.12 آزموده شده؛ نسخه‌های دیگر آزموده نشده‌اند.
2. کد را بگیرید (یا در گیت‌هاب **Code ← Download ZIP**):
   ```
   git clone https://github.com/akmfad1/AICodeDash.git
   cd AICodeDash
   ```
3. بسته‌های آیکون کنار ساعت را نصب کنید (`server.py` و `bot.py` به تنهایی بسته‌ای نمی‌خواهند):
   ```
   python -m pip install -r requirements.txt
   ```
4. `start.bat` را اجرا کنید. داشبورد در `http://127.0.0.1:4848` باز می‌شود.

**به‌روزرسانی:** اگر نسخه تازه‌ای منتشر شده باشد، پایین داشبورد پیوند «نسخه تازه» می‌آید (چیزی خودکار دانلود یا نصب نمی‌شود).
برنامه آماده: از منوی کنار ساعت **خروج** را بزنید و zip تازه را در پوشه‌ای که `AICodeDash` داخل آن است باز کنید و جایگزینی فایل‌ها را بپذیرید؛ `bot.json` و `local.json` می‌مانند، ولی
`pricing.json` جایگزین می‌شود. از کد: `git pull` و اجرای دوباره.
از ClaudeDash (نسخه 0.2.2 و پیش‌تر): پوشه تازه `AICodeDash` است. در برنامه قدیمی «شروع با ویندوز» را خاموش و «خروج» را بزنید، `bot.json`،
`local.json` و اگر هست `frpc.exe` را به پوشه تازه کپی کنید، و نشانی `statusline.py` را در `~/.claude/settings.json` درست کنید.

**اگر Claude Code پیدا نشد:** برای شروع اجرا از داشبورد و ربات، AI Code Dash تازه‌ترین `claude.exe` را از نصب رسمی CLI
(`%USERPROFILE%\.local\bin`) و برنامه دسکتاپ برمی‌دارد و اگر نبود، `claude` را در `PATH` می‌جوید. مسیر دیگر را در
`bot.json` (کنار برنامه) بنویسید؛ این کلید برای داشبورد هم است و توکن ربات لازم ندارد:

```json
{"claude": "C:\\path\\to\\claude.exe"}
```

## اجرا

```
start.bat                        # داشبورد + ربات + آیکون کنار ساعت، در یک برنامه (pythonw app.py --open)
python server.py --open          # فقط داشبورد
python server.py --port 5000     # درگاه دیگر (پیش‌فرض 4848)
```

`app.py` داشبورد و ربات (اگر `bot.json` توکن داشته باشد) را در یک برنامه اجرا می‌کند. هر دو یک حافظه موقت محدودیت‌ها دارند، پس از
سرور Anthropic دو بار خوانده نمی‌شود. منوی آیکون کنار ساعت:

- **باز کردن داشبورد** (دوبار کلیک روی آیکون هم همین است)
- **گزارش در ربات**: وقتی از پشت سیستم می‌روید روشن کنید و وقتی برگشتید خاموش. روشن بودن آن با نقطه سبز روی آیکون دیده می‌شود. همان دکمه 🔔 گزارش ربات است.
- **شروع با ویندوز**: برنامه در `HKCU\...\Run` ثبت می‌شود و با ورود به ویندوز بی پنجره اجرا می‌شود.
- **خروج**: اجرای باز ربات را هم می‌بندد.

اگر برنامه از قبل باز باشد، اجرای دوباره فقط داشبورد را باز می‌کند. گزارش کار در `aicodedash.log` است. آخرین خواندن سالم محدودیت‌ها و
وضعیت گزارش ربات و هشدارهای فرستاده‌شده محدودیت‌ها در `local.json` می‌ماند و نمونه‌های
لیمیت Codex و Antigravity در `limits.jsonl`. هیچ‌کدام در git نمی‌رود.

برای نمایش کارت «تمدید پلن» (نوع حساب، چندمین هفته دوره ماهانه و تمدید بعدی)، تاریخ یک تمدید ماهانه را دستی در `local.json` بنویسید، مثلاً
`"renewal": "2026-12-03T09:30:39Z"`؛ داشبورد خودش ماه به ماه جلو می‌برد. مقدار دقیق (`next_charge_at`) فقط در صفحه
Billing سایت claude.ai است؛ پس از تغییر یا لغو پلن آن را اصلاح یا پاک کنید.

به جای نوشتن دستی، افزونه کروم پوشه `extension/` همین کار را با یک کلیک می‌کند. نصب: `chrome://extensions` ← روشن کردن
Developer mode ← Load unpacked ← انتخاب پوشه `extension`. با همان ورود شما در claude.ai فقط تاریخ تمدید را می‌خواند و به
داشبورد (پورت 4848) می‌فرستد؛ `✓` یعنی ثبت شد و `!` یعنی خطا (متنش با نگه داشتن موشواره روی آیکون). نشانی‌ای که از
claude.ai می‌خواند مستند رسمی ندارد و ممکن است روزی عوض شود.

## ساخت Exe برای سیستم دیگر

```
pip install pyinstaller pystray pillow
build.bat
```

خروجی `dist\AICodeDash.zip` است: `AICodeDash.exe` (داشبورد + ربات + آیکون، بی نیاز به Python)، `index.html`، `icon.ico`، `pricing.json`،
`bot.example.json`، پوشه `extension/` و راهنمای `START-HERE.html`. `bot.json` و `local.json` عمداً در بسته نیستند.
در نسخه Exe، دوبار کلیک داشبورد را هم باز می‌کند و ورودی «شروع با ویندوز» با `--tray` بی‌صدا اجرا می‌شود.

### انتشار نسخه تازه

```
release.bat 1.2.3
```

پیش از آن `VERSION` در `server.py` باید همان شماره باشد (و کامیت شده باشد).
روی `master` و بدون تغییر کامیت‌نشده: بسته را می‌سازد، `master` را push می‌کند و `AICodeDash.zip` را با برچسب
`v1.2.3` در Releases گیت‌هاب می‌گذارد (شرح نسخه = عنوان کامیت‌ها از برچسب قبلی). به `gh` واردشده نیاز دارد.
از داخل Claude Code: `/release 1.2.3`.

## بخش‌ها

| تب | محتوا |
|---|---|
| نمای کلی | درصد محدودیت ۵ ساعته و هفتگی با زمان ریست و پیشنهادهای مصرف؛ هزینه، توکن، نشست و پروژه؛ هزینه و توکن روزانه؛ نقشه فعالیت هفته × ساعت؛ ابزارهای پرکاربرد؛ سهم مدل‌ها (فراخوانی‌های مشاور جدا)؛ وضعیت مشاور کنار فیلتر بازه (توضیح با نگه داشتن موشواره)؛ ترکیب توکن و کش؛ امروز / ۷ / ۳۰ روز؛ شاخص‌های کار |
| آنالیز | سهم پروژه‌ها و مدل‌ها، پرمصرف‌ترین نشست‌ها، ساعت و روز مصرف، کش و هزینه هر پیام؛ برای Claude Code روند هفته‌ها و پنجره‌های ۵ ساعته هم |
| پروژه‌ها | مصرف هر پروژه، آخرین فعالیت، ابزارها و مهارت‌های پرکاربرد؛ مرتب‌سازی با کلیک روی عنوان ستون‌ها (کلیک روی ردیف → نشست‌های همان پروژه) |
| نشست‌ها | جست‌وجو، فیلتر و مرتب‌سازی با کلیک روی عنوان ستون‌ها؛ جزئیات هر نشست: گفت‌وگو، ابزارها، MCP، زیرعامل‌ها، ترکیب توکن و کش، توکن فکر کردن، هزینه هر مدل، بزرگ‌ترین زمینه، سطح تلاش، خطاهای API، فشرده‌سازی، و ثبت خود Claude Code (خطوط کد، زمان پاسخ و ابزارها، هزینه) |
| مهارت‌ها و MCP | تعداد اجرای هر مهارت، سرور MCP و زیرعامل؛ مهارت‌های نصب‌شده و استفاده‌نشده |
| پیکربندی | تغییر مدل پیش‌فرض، مشاور، effort هر مدل، حالت مجوز، تغییر مدل هنگام پرچم ایمنی، Remote Control هنگام شروع، کانال به‌روزرسانی و روشن/خاموش افزونه‌ها (در `~/.claude/settings.json` نوشته می‌شود؛ حالت‌های `bypassPermissions` و `dontAsk` عمداً نیستند)، settings.json، افزونه‌ها، hookها، حافظه‌ها، CLAUDE.md سراسری (env و header سرورهای MCP نمایش داده نمی‌شود) |
| زنده | نشست‌های فعال و رویدادهای ۳۰ دقیقه اخیر، هر ۴ ثانیه |

اگر Codex یا Antigravity هم نصب باشد، کلید بالای فهرست ابزار را عوض می‌کند: «همه» جمع مصرف هر سه و اینکه الان کدام سهمیه خالی دارد، یا هر ابزار جدا
(با نمودار تاریخچه لیمیت خودش). انتخاب «همه» فقط وقتی می‌آید که بیش از یک ابزار داده داشته باشد. «مهارت‌ها و MCP» و «پیکربندی» فقط برای Claude Code است.

## نکته‌ها

- هزینه‌ها **معادل قیمت API** است، نه مبلغ اشتراک. قیمت‌ها در `pricing.json` (دلار برای هر میلیون توکن: ورودی، خروجی، خواندن کش؛ نوشتن کش = ورودی × ۱٫۲۵ یا × ۲). مدل تازه را آن‌جا اضافه کنید.
- `pricing.json` و فهرست مدل‌ها و مقدارهای تب «پیکربندی» (`CHOICES` در `server.py`) دستی‌اند و با آمدن مدل یا نسخه تازه کهنه می‌شوند.
- هر پاسخ مدل در فایل‌های JSONL چند بار تکرار می‌شود؛ شمارش با `message.id` یکتا می‌شود.
- بازه زمانی: امروز، ۷ / ۳۰ / ۹۰ روز، همه، «دوره پلن» (از آخرین تمدید تا اکنون؛ به `renewal` در `local.json` نیاز دارد)، یا «دلخواه» با تاریخ شمسی (مثل `۱۴۰۵/۰۹/۰۱`، رقم فارسی یا لاتین).
- «+ فرصت» در نمای کلی: ریست هدیه، تخفیف، اعتبار یا دوره مصرف بیشتر را با مهلتش دستی ثبت کنید؛ زمان مانده بالای صفحه می‌آید و برای ریست گفته می‌شود الان وقت استفاده است یا نه. در `local.json` می‌ماند.
- پیشنهادها از درصد سهمیه و سرعت مصرف، و از داده‌های محلی هفته جاری (زمینه بزرگ، سهم Opus، زیرعامل‌ها، نشست پرمصرف) ساخته می‌شوند.
- نوار وضعیت Claude Code (ترمینال) درصد ۵ ساعته و هفتگی را پس از هر پاسخ خودش دارد. با `statusline.py` همین عدد در `statusline.json` کنار برنامه ذخیره می‌شود و داشبورد تا ۵ دقیقه از آن استفاده می‌کند، بی درخواست به سرور. نصب در `~/.claude/settings.json`:
  `"statusLine": {"type": "command", "command": "python \"<پوشه AI Code Dash>/statusline.py\""}`. اپ دسکتاپ نوار وضعیت را اجرا نمی‌کند، ولی خودش حدود هر ۱۵ دقیقه همین دو درصد را در `%APPDATA%\Claude\plan-usage-history.json` می‌نویسد؛ داشبورد اگر این عدد از آخرین خواندن تازه‌تر باشد آن را به کار می‌برد. اگر توکن ورود فایل `.credentials.json` منقضی شده باشد، داشبورد خودش آن را تازه می‌کند. منبع و زمان داده بالای صفحه نوشته می‌شود.
- اگر خواندن محدودیت‌ها ممکن نشود، آخرین داده می‌ماند و بالای صفحه زمان آن و تلاش دوباره می‌آید (دلیل با نگه داشتن موشواره). اگر توکن ورود منقضی باشد، دلیل همین است (بی داده پیشین در کارت محدودیت)؛ با باز کردن Claude Code تازه می‌شود. درگاه را می‌توان با متغیر `PORT` هم داد.
- Codex و Antigravity: خواننده‌ها در `providers.py` هستند. قالب فایل‌های Antigravity مستند نیست و ممکن است با نسخه تازه خوانده نشود؛ ابزارها و خطاهای آن فقط در متن گفت‌وگو دیده می‌شود، نه در آمار. لیمیت Antigravity به `agy` نسخه 1.1.11 یا تازه‌تر نیاز دارد. ربات ۸۰٪، ۹۵٪ و ریست لیمیت این دو را هم خبر می‌دهد (وقتی گزارش روشن است).
- قالب فایل‌های Claude Code ممکن است با نسخه‌های تازه عوض شود؛ خواننده در `server.py` (`parse_file`) است.

## ربات تلگرام (`bot.py`)

گزارش داشبورد در تلگرام، شروع و ادامه کار Claude Code، Codex و Antigravity از گوشی، و تأیید ابزارها با دکمه.

راه‌اندازی:

1. `bot.example.json` را به `bot.json` کپی کنید و `token` ربات (از BotFather) را در آن بگذارید. `bot.json` در git نمی‌رود.
2. `start.bat` (یا `python bot.py` برای ربات تنها) را اجرا کنید و یک پیام به ربات بفرستید. ربات شناسه گفت‌وگوی شما را می‌گوید.
3. آن عدد را در `chat_id` بگذارید و ربات را دوباره اجرا کنید. از این به بعد فقط به همین گفت‌وگو جواب می‌دهد.
   ربات **فقط گفت‌وگوی خصوصی** را می‌پذیرد: در گروه جواب نمی‌دهد و شناسه گروه (عدد منفی) در `chat_id` نادیده گرفته می‌شود.
4. `model` اختیاری است (مثلاً `sonnet`) و مدل اجراهای Claude Code را که از تلگرام شروع می‌شوند تعیین می‌کند؛ برای Codex هم می‌توان کلیدهای اختیاری `codex_model` و `codex_effort` را گذاشت وگرنه با تنظیمات خودشان اجرا می‌شوند.
5. `away_minutes` (پیش‌فرض ۳): پس از این چند دقیقه بی کار با موس و کیبورد، «دور از سیستم» حساب می‌شوید و هوک‌ها از تلگرام کمک می‌گیرند.

دکمه‌های پایین صفحه: «وضعیت»، «نشست‌ها»، «پروژه‌ها»، «توقف»، «مصرف»، «گزارش»، «راهنما». دستورها: `/status`، `/sessions`، `/projects`،
`/usage` (محدودیت و ریست)، `/today`، `/new <شماره پروژه یا مسیر> [codex یا antigravity] <دستور>`، `/continue <شماره یا شناسه نشست> <پیام>`، `/stop`، `/alerts`.

- اجراها با `claude -p` (پروتکل stream-json)، `codex app-server` و `agy acp` (نسخه 1.5 یا تازه‌تر) انجام می‌شوند؛ `codex` و `agy` باید در PATH باشند.
  هر ابزار یک اجرای جدا دارد و هم‌زمان کار می‌کنند. وقتی چند اجرا باز است، هر پیام نام ابزار و پروژه را دارد؛ برای پیام دادن به هر کدام به پیام خودش پاسخ دهید.
- نشستی که در برنامه Codex یا VS Code باز است تا بسته نشدن آن از ربات ادامه نمی‌یابد (قفل خود Codex). برای نشست‌های برنامه و IDE‏ Antigravity ربات اول می‌پرسد،
  چون اگر هم‌زمان در برنامه باز باشند دو برنامه در یک نشست می‌نویسند.
- هر درخواست اجازه با دکمه‌های «اجازه»، «همیشه در این نشست» (اگر ابزار آن را پیشنهاد کند) و «رد» می‌آید و اگر ۱۵ دقیقه بی‌پاسخ بماند، رد می‌شود.
- کار تازه: دستور را بنویسید و پروژه و ابزار را از دکمه‌ها انتخاب کنید (یا اول پروژه، بعد دستور). ادامه: در «نشست‌ها» یک نشست را بزنید و پیام بدهید، یا به هر پیامِ آن نشست پاسخ دهید (`--resume`).
- پیام ساده به آخرین اجرای باز می‌رود؛ اگر بسته شده باشد، آخرین نشست ربات را ادامه می‌دهد. اجرای بی‌کار پس از ۳۰ دقیقه بسته می‌شود.
- «وضعیت» (`/status`) نشان می‌دهد اجرای ربات در حال کار است (با زمان، تعداد و آخرین ابزار)، منتظر اجازه است یا منتظر پیام، پیام بعدی به کجا می‌رود و کدام نشست‌ها در برنامه Claude باز هستند. زدن هر نشست، آخرین ابزار و آخرین پاسخ Claude را نشان می‌دهد. هنگام کار Claude، تلگرام «در حال نوشتن…» نشان می‌دهد.
- وضعیت نشست‌های باز (🟢 در کار، ⚪ بی‌کار، 🔐 منتظر اجازه، ⏸ منتظر پیام تلگرام، ⚫ بسته) و نامشان از فایلی است که Claude Code برای هر نشست
  باز در `~/.claude/sessions/<pid>.json` می‌نویسد؛ زنده بودن پردازش هم با شماره و زمان شروع آن سنجیده می‌شود.
- گزارش‌ها (🔔 گزارش، `/alerts` یا منوی آیکون کنار ساعت روشن و خاموش می‌کند و پس از اجرای دوباره هم می‌ماند): رسیدن محدودیت ۵ ساعته یا هفتگی به ۸۰٪ و ۹۵٪ و ریست آن‌ها.
  ۳ روز و ۲۴ ساعت مانده به پایان هر «فرصت» استفاده‌نشده هم یادآوری می‌آید.
  هر هشدار یک بار فرستاده می‌شود، حتی پس از اجرای دوباره؛ اگر ارسالش نشود، دوباره تلاش می‌شود.
  وقتی گزارش روشن است و `away_minutes` دقیقه با موس و کیبورد کار نکرده‌اید (دور از سیستم)، این‌ها هم می‌آیند: پایان کار هر نشست برنامه Claude،
  و اجازه‌ها، پرسش‌ها و انتظار پایان نوبت (پایین). پشت سیستم که هستید، هوک‌ها فوراً کنار می‌روند حتی اگر گزارش روشن مانده باشد. جواب کارهایی که از خود ربات شروع می‌کنید همیشه می‌آید.
- پرسش‌های Claude (AskUserQuestion) با دکمه گزینه‌ها می‌آیند؛ می‌شود جواب دلخواه را هم نوشت.
- اجازه‌ها و پرسش‌های نشست‌های دیگر (برنامه Claude، ترمینال) هم با هوک `PermissionRequest` به ربات می‌آیند، **فقط وقتی دور از سیستم هستید**
  (بالا). هوک درخواست را به `POST /api/hook/permission` داشبورد می‌فرستد و تا جواب تلگرام صبر می‌کند؛ اگر دور نباشید،
  `app.py` اجرا نشده باشد یا ۱۵ دقیقه جوابی نیاید، تصمیمی برنمی‌گرداند و برنامه Claude مثل همیشه می‌پرسد. «همیشه در این نشست»
  قاعده را فقط برای همان نشست اضافه می‌کند. در `~/.claude/settings.json`:
  ```json
  "PermissionRequest": [{"matcher": "*", "hooks": [{"type": "command", "timeout": 960,
    "command": "curl.exe -s --noproxy 127.0.0.1 --max-time 950 -X POST http://127.0.0.1:4848/api/hook/permission -H \"Content-Type: application/json\" --data-binary \"@-\" || true"}]}]
  ```
- پیام به نشستی که در برنامه Claude باز است، با هوک `Stop` به **همان نشست** می‌رود (نه اجرای جدا با `--resume`) و کار جلوی چشم شما
  در برنامه ادامه می‌یابد. اگر نشست در کار است، پیام در صف می‌ماند و در پایان همان نوبت داده می‌شود. وقتی دور از سیستم هستید، هر نشست
  پس از پایان نوبتش تا ۱۵ دقیقه منتظر پیام تلگرام می‌ماند (ربات «⏸ منتظر شماست» می‌فرستد؛ به آن پاسخ دهید) و در این مدت برنامه آن را
  در حال کار نشان می‌دهد. برگشتن پشت سیستم (موس یا کیبورد)، نوشتن پیام یا توقف نوبت در برنامه، یا خاموش کردن گزارش‌ها این انتظار را
  فوراً تمام می‌کند. پاسخ Claude به پیام تلگرام هم با «✅» به ربات می‌آید. پیام به نشستی که در برنامه باز و بی‌کار است (منتظر تلگرام نیست)
  نمی‌رسد؛ ربات می‌پرسد در یک اجرای جدا (`--resume`) ادامه دهد یا نه. اجرایی که گفت‌وگویش ذخیره نمی‌شود
  (`claude -p --no-session-persistence` در اسکریپت‌ها) نادیده گرفته می‌شود.
  ```json
  "Stop": [{"hooks": [{"type": "command", "timeout": 960,
    "command": "curl.exe -sf --noproxy 127.0.0.1 --max-time 950 -X POST http://127.0.0.1:4848/api/hook/stop -H \"Content-Type: application/json\" --data-binary \"@-\" || true"}]}]
  ```
- همین دو هوک برای نشست‌های باز در Codex و Antigravity هم هست (اجازه‌ها، پایان کار و ادامه از تلگرام، فقط وقتی دور از سیستم هستید):
  - Codex، در `~/.codex/hooks.json`. Codex هوک تازه را تا تأیید شما اجرا نمی‌کند: یک بار `codex` را در ترمینال باز کنید، `/hooks` را بزنید و هر دو را با `t` تأیید کنید.
    ```json
    {"hooks": {
      "PermissionRequest": [{"matcher": "*", "hooks": [{"type": "command", "timeout": 960,
        "command": "curl.exe -sf --noproxy 127.0.0.1 --max-time 950 -X POST http://127.0.0.1:4848/api/hook/codex/permission -H \"Content-Type: application/json\" --data-binary \"@-\"; exit 0"}]}],
      "Stop": [{"hooks": [{"type": "command", "timeout": 960,
        "command": "curl.exe -sf --noproxy 127.0.0.1 --max-time 950 -X POST http://127.0.0.1:4848/api/hook/codex/stop -H \"Content-Type: application/json\" --data-binary \"@-\"; exit 0"}]}]}}
    ```
  - Antigravity، در `~/.gemini/config/hooks.json` (برنامه، IDE و CLI). هوکی برای «اجازه لازم است» ندارد، پس اجازه‌های نشست‌های برنامه‌اش به تلگرام نمی‌آید.
    ```json
    {"aicodedash": {"Stop": [{"type": "command", "timeout": 960,
      "command": "curl.exe -sf --noproxy 127.0.0.1 --max-time 950 -X POST http://127.0.0.1:4848/api/hook/antigravity/stop -H \"Content-Type: application/json\" --data-binary \"@-\" || exit 0"}]}}
    ```
- ربات باید روی همین سیستم اجرا شود و به api.telegram.org دسترسی داشته باشد. پراکسی را با متغیرهای `HTTPS_PROXY` بدهید. هیچ درگاهی باز نمی‌شود.
- هر کس به حساب تلگرام شما دسترسی داشته باشد، می‌تواند روی این سیستم کار اجرا کند. تأیید دومرحله‌ای تلگرام را روشن نگه دارید.

### داشبورد در تلگرام (مینی‌اپ، اختیاری)

`/dash` یا دکمه «داشبورد» کنار جای پیام، داشبورد را داخل تلگرام باز می‌کند؛ فقط برای دیدن (اجرا و تغییر تنظیمات ندارد) و
تا وقتی AI Code Dash روی این سیستم روشن است. مسیر: تلگرام ← `https://<name>.<domain>` روی سرور شما ← frps ← frpc روی این
سیستم ← `127.0.0.1:4848`. اتصال را frpc از این سیستم باز می‌کند؛ روی مودم یا ویندوز درگاهی باز نمی‌شود.

لازم است:
1. سرور با [frps](https://github.com/fatedier/frp) (`vhostHTTPPort`، `subDomainHost = "<domain>"`) و یک پروکسی HTTPS
   که `*.<domain>` را به درگاه vhost آن بدهد (گواهی wildcard) و مسیر `/~!frp` را با websocket به `bindPort` آن (frpc با
   `wss` روی ۴۴۳ وصل می‌شود، پس درگاه دیگری لازم نیست)؛ رکورد DNS `*.<domain>` به سرور. frpc با `user = <name>` و
   `metadatas.token` وصل می‌شود: یک [server plugin](https://github.com/fatedier/frp/blob/dev/doc/server_plugin.md) روی
   frps توکن هر کاربر را بسنجد و فقط زیردامنه `<name>` را به او بدهد (یا `auth.token` مشترک بدون افزونه).
2. `frpc.exe` (از [انتشارهای frp](https://github.com/fatedier/frp/releases)، `frp_*_windows_amd64.zip`) کنار AI Code Dash، یا
   مسیرش در کلید `frpc`.
3. در `bot.json`:
   ```json
   "tunnel": {"domain": "hub.example.com", "name": "aicodedash", "token": "توکن کاربر aicodedash"}
   ```
   نشانی کنترل پیش‌فرض `tun.<domain>:443` است؛ برای نشانی دیگر کلید `"server": "host:port"`. AI Code Dash فایل
   `frpc.toml` را می‌سازد (توکن در آن نیست) و لاگ در `frpc.log` است.

امنیت: صفحه برای همه باز می‌شود ولی داده‌ای ندارد. هر درخواست داده باید `initData` امضاشده تلگرام برای همین ربات را
داشته باشد، از همان `chat_id`، و کمتر از ۲۴ ساعت از باز شدن گذشته باشد. اجرای Claude، تغییر تنظیمات و هوک‌ها از راه تونل
بسته‌اند. توکن را نگه دارید: کسی که آن را دارد می‌تواند زیردامنه شما را بگیرد.

## محدودیت‌ها

- **فقط ویندوز.** شروع با ویندوز به رجیستری (`winreg`)، تشخیص زنده بودن نشست و دوری از سیستم به توابع ویندوز، باز کردن
  اجرا به پنجره کنسول ویندوز، هوک‌ها به `curl.exe`، اجرا به `start.bat` و نمایش نام پروژه به مسیرهای ویندوزی وابسته است.
- درگاه 4848 در `extension/` ثابت و در دستور هوک‌ها نوشته شده است. با درگاه دیگر، افزونه کار نمی‌کند و هوک‌ها را باید اصلاح کنید.
- افزونه کروم **آزمایشی و اختیاری** است.
- روی رایانه‌ای که چند کاربر ویندوز دارد استفاده نکنید: `127.0.0.1` میان همه مشترک است و داشبورد ورود ندارد، پس کاربر
  دیگر می‌تواند نشست‌های شما را بخواند و به نام شما Claude Code اجرا کند.
- رابط فقط فارسی است.
- نصب Claude Code با npm آزموده نشده است. با `claude.cmd`، دستورِ اجرا از داشبورد نمی‌تواند خط تازه یا
  نویسه‌های `" & | < > ^ % !` داشته باشد.

## English

<div dir="ltr">

AI Code Dash is a small local dashboard for AI coding tools: [Claude Code](https://code.claude.com) and, if installed,
OpenAI Codex and Google Antigravity. It shows the plan limits of all three side by side, and cost and token estimates,
projects, sessions, conversations, skills, MCP usage, configuration and analysis for each tool or all together. An optional
Telegram bot warns about the limits of all three, and can follow, start and approve Claude Code, Codex and Antigravity runs
from your phone.
**The interface is in Persian (right-to-left).** Windows only.

AI Code Dash is an independent project, formerly named ClaudeDash, not affiliated with or endorsed by
Anthropic, OpenAI, Google or Telegram. Product names and logos belong to their owners.

**Install:** have Claude Code installed and signed in, then either download `AICodeDash.zip` from
[Releases](https://github.com/akmfad1/AICodeDash/releases) and run `AICodeDash.exe`, or, with Python (tested on 3.12):

```
git clone https://github.com/akmfad1/AICodeDash.git
cd AICodeDash
python -m pip install -r requirements.txt
start.bat
```

The dashboard is served on `http://127.0.0.1:4848` only. Optionally (`tunnel` in `bot.json`), `/dash` in the bot opens a
view-only copy as a Telegram mini app through an frp tunnel to your own frps server; every data request must carry
Telegram-signed `initData` for your bot and chat, less than a day old, and nothing can be started or changed that way.

**What leaves your machine:** plan limits are read from an undocumented `api.anthropic.com` endpoint with Claude Code's
local login token (at most every 5 minutes); the page loads a font from Google Fonts; the Telegram bot, only if you
configure it, sends reports, permission prompts and replies through Telegram; the experimental Chrome extension reads the
plan renewal date from claude.ai when clicked; while the overview or analysis is open or bot reports are on, the `codex` and `agy` CLIs are run
at most every 5 minutes (every 30 when the local logs show no new use) to ask for their own limits (AI Code Dash does not read their tokens); once a day the dashboard asks api.github.com for the latest release number
(nothing is downloaded or installed automatically).

**Shared PCs:** the dashboard has no login and `127.0.0.1` is shared by all Windows accounts, so another user on the
same PC could read your sessions and start Claude Code as you. Do not run it on a shared PC.

**Telegram bot:** it serves one private chat only. Anyone with access to your Telegram account can run Claude Code on
your PC, so turn on two-step verification.

</div>
