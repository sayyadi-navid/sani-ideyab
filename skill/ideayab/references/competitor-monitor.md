# پایش خودکار رقبا با Scheduled Tasks میزبان — ۱٫۲
این گردش‌کار در هر دو حالت ایده مشخص و کشف آزاد منتخب، وقتی تشخیص رشد رقبا به داده آینده وابسته است فعال می‌شود. نصب Skill خود به خود زمان‌بند نیست؛ از قابلیت native Codex Scheduled Tasks یا زمان‌بند مجاز ChatGPT/میزبان استفاده کن. کد پایتون API داخلی یا غیرمستند Codex را صدا نمی‌زند. قابلیت، محیط، دسترسی فایل و مجوز اجرای آینده را بررسی کن. اگر محیط زمان‌بندی ندارد، صریحاً unavailable بنویس؛ جایگزین دستی فقط با درخواست کاربر. 
   
## ۱. تشخیص و پیشنهاد
- `competitor-scan` بعد از نمونه‌خوانی، اگر شمارنده عددی معتبر دارد، snapshot-baseline.json و monitor-proposal.json را به طور خودکار می‌سازد. اگر داده مقایسه‌ای نیست، پیشنهاد زمان‌بندی نساز؛ کمبود خط پایه را توضیح بده. اگر کاربر رشد نمی‌خواهد یا ارزش تصمیم ندارد، job ایجاد نکن. در brief، track_growth=false پیشنهاد را غیرفعال می‌کند.
- برای فایل خط پایه موجود، دستور:
  `ideayab monitor-plan snapshot-baseline.json --title "پایش رشد رقبا" --min-days 7 --timezone Asia/Tehran --output monitor-proposal.json`
  در صورت تاریخ صریح، --due-at با ISO timestamp و offset. پیش‌فرض یک بار، هفت روز پس از آخرین snapshot، نه recurring نامحدود. اگر تاریخ گذشته، ابتدا درباره اجرای اکنون تصمیم بگیر؛ زمان سررسید گذشته را رجیستر نکن.
- برای کاربر: «برای شناسایی رشد به یک مشاهده دیگر نیاز داریم. می‌خواهی در [تاریخ و ساعت محلی] همین [تعداد] رقیب را از همان فروشگاه دوباره بررسی کنم و اختلاف را گزارش بدهم؟» وقتی درخواست به روشنی همین پیگیریِ زمان‌دار را از قبل مجاز کرده، دوباره سؤال نکن. تایید را به scope، تاریخ، مقصد و اجرای یک‌باره محدود کن.

## ۲. ثبت native
- پیش از ایجاد، در وضعیت پایداری پروژه و فهرست مجاز زمان‌بند میزبان بررسی کن که همان plan_id/هدف قبلاً ثبت نشده باشد. baseline، plan، مسیر بسته قابل نصب و دستور اجرا را پایدار نگه دار؛ در محیطی که در موعد به آن‌ها و شبکه مجاز دسترسی دارد. اگر فایل‌ها فقط روی دیسک بسته/خاموش‌اند یا Scheduled Tasks در حساب/محیط در دسترس نیستند، صادقانه اعلام کن و ثبت را تأییدشده ننام.
- بعد از اجازه، با رابط/ابزار پشتیبانی‌شده **خود میزبان** ثبت کن (نه cron، نه API غیررسمی). اجرا یک‌بار در موعد. prompt آینده باید فایل خط پایه و proposal با hash، مسیر workspace ثابت، source و scope و مقصد گزارش را داشته باشد. دستور monitor-run در مرحله ۳. متن نمونه پرامپت را متناسب با پروژه و تاریخ بنویس، نه با مسیرهای فرضی. مجوز جدید خرید/تماس/انتشار نده.
- به جای ادعای انجام از متن «قرار است اجرا شود»، از همان میزبان read-back بگیر و شناسه، زمان دقیق و فعال بودن را تأیید کن. اگر ثبت مبهم است، موجود بودن job را بررسی کن، دوباره ایجاد نکن. تنها بعد از read-back واقعی به user بگو ثبت شده و در صورت امکان لینک native را بده.
- قرارداد ثبت محلی: host-receipt.json شامل schema_version=1، plan_id، status=registered، provider=codex_scheduled_tasks/chatgpt_scheduled_tasks/dot_automation/host_scheduler، job_id واقعی، scheduled_for ISO، verified_at ISO، approval=explicit|preauthorized، readback_verified=true، destination (گفت‌وگوی درخواست‌کننده). این فایل را از پاسخ واقعی ابزار میزبان بساز؛ هرگز از خودت تایید یا شناسه اختراع نکن.
- برای عدم ثبت: status=declined|unavailable|failed، approval=declined|not_granted|explicit|preauthorized، reason؛ job_id/readback_verified/scheduled_for جعلی ممنوع. manual فقط وقتی کاربر اجرای دستی را مجاز کرده؛ reason.
- `ideayab monitor-receipt snapshot-baseline.json monitor-proposal.json host-receipt.json --output scheduler-receipt.json`
  status=registered از JSON صرفاً binding ساختاری است؛ اعتبار read-back بر عهده میزبان. تغییر job_id پس از ثبت رد می‌شود، همین plan و receipt تکراری idempotent است.

## ۳. در موعد
- `ideayab monitor-run snapshot-baseline.json monitor-proposal.json scheduler-receipt.json --workspace monitor-run --public-access-confirmed`
  اگر محیط و مجوز public access فراهم‌اند. پیش از موعد، بدون تایید یا baseline تغییرکرده رد می‌شود. فقط package و storefront عین خط پایه؛ درخواست محدود، ۲ ثانیه مکث؛ در 401/403/429 و CAPTCHA مسیر آن فروشگاه توقف، دیگر منابع مجاز ادامه. موفقیت‌های cached دوباره گرفته نشوند. برای retry موقت و نه محدودیت، در همان اجرای مجاز با --retry-unavailable، حداقل ۳۰ ثانیه و سقف ۳ تلاش؛ بدون تغییر برنامه مجاز.
- در monitor-report.json همه پوشش‌ها، شمارنده‌های exact rating/review، تغییر مطلق، نرخ روزانه/نسبی، پایه کوچک، شمارنده کاهش‌یافته، نامعلوم‌ها و install/download label به‌صورت غیرعددی. مقایسه label نه نرخ نصب. صفحه ناموفق شمارنده صفر نیست. خروجی partial را همان طور بگو؛ دادهٔ ناقص ≠ نبود رشد.
- گزارش فارسی در همان گفت‌وگو، حتی اگر تغییر معتبر نبود. فقط یک بار؛ برای recurring یا توسعه دامنه اجازه تازه بگیر. اگر job ثبت شده ولی اجرا نشده، status را از میزبان بخوان؛ ETA یا نتیجه جعلی ممنوع. حد ۷ روز حداقل مشاهدهٔ تغییر عمومی است، نه آمار فروش یا کاربران فعال.
   
## آزمون و امنیت
تست‌های synthetic شامل برنامه، تایید/رفض، receipt تاییدنشده، عدم تکرار job، زمان قبل از موعد، خطای موقت، عدم دورزدن محدودیت، تفکیک storefront، counter reset/missing و بازپخش. اجرای زمان‌بندی در حساب Codex کاربر مستقل از تست Python است. نمونه واقعی فعال محیط Dot به تاریخ ۲۰۲۷-۰۱-۰۱، فقط receipt تاییدشده است؛ نتیجه رشد بعد از موعد ممکن است. داده خام، credential، private job ID و مسیر میزبان در ZIP منتشر نشود.
