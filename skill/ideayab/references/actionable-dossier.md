# پرونده تصمیم و تحویل محصول — v1.1
هر تحقیق، چه ایده مشخص و چه کشف آزاد، باید به تصمیم روشن منتهی شود. برای کشف آزاد، خلاصه و رتبه با شواهد ارائه کن؛ برای فرصت منتخب و بررسی عمیق، پرونده اجرایی بساز. اسکیل میزبان محتوای تحلیلی را تولید می‌کند؛ موتور فقط داده، پیوندها، انسجام قرارداد، گیت و رندر را کنترل می‌کند. خروجی ساخت نیست.

## ورودی و اجرا
- امکان‌سنجی: report.json واقعی از research-compile و همان evidence.jsonl. exit code 2 برای review_required یا blocked یعنی تکمیل لازم است، نه شکست رندر.
- کشف آزاد: assessment.json واقعی و همان آرایه شواهد exact fingerprint، فرصت مشخص. خروجی اولیه محدود با نشانه کمبود داده بماند.
- یک proposal.json بساز؛ نمونه‌های واقعی و redacted در validation/dossier-1.1. قرارداد این سند با نسخهٔ اجراکننده v1.1 جفت است.
- اجرای `ideayab dossier EVIDENCE.jsonl PRIOR.json PROPOSAL.json --output dossier.json --markdown DOSSIER.md` در هر دو مسیر. گزارش ناقص فقط برنامه اعتبارسنجی مشروط است. برای مرور انسانی Markdown و برای agent توسعه JSON؛ فایل‌ها در مسیر جدا، بدون داده خام نظر و اسرار.
- وضعیت BUILD_CANDIDATE فقط پیشنهاد برای تصمیم مالک است؛ dossier آن را به VALIDATE برمی‌گرداند. ساخت، انتشار، تماس، پرداخت یا استخدام مجاز نشده.

## لایه‌های کاربردی (حداقل برای هر پرونده)
1. Decision brief: بازار/مخاطب/مسئله، چرا اکنون، گزینه جایگزین، شاهد/ضدشاهد، اهداف و عدم‌اهداف، محدودیت. خروجی باید نشان دهد کدام تصمیم را تغییر می‌دهد.
2. Research: شمار نمونه و مخرج، تاریخ، قدرت/رشد/موفقیت رقبا، قیمت و اعتماد، شدت رقابت و مشتری، منابع و نمونه‌های موفق و GitHub با تعهد روشن حقوق/نگهداری. اگر داده‌ای نیست unknown و قدم تکمیلی؛ عدم ذکر قابلیت ≠ نبود آن. داده واقعی و فرض جدا. رتبه و نصب فروش نیست.
3. Competitive actions: برای قوت، ضعف، gap، table_stakes یا counter، observation، مرجع، confidence، action، feature_ids، verification_needed. گپ با اعتماد بالا بدون مدرک عدم وجود ممنوع. قوت پلی برای قابلیت حفظی، ضعف با رفع مشکل، شباهت با پایه احتمالی. الزام مهندسی پایه به معنای اثبات اشتراک بازار نیست.
4. PRD/backlog: phase validate/mvp/later/exclude، basis evidence_backed/hypothesis/requirement؛ intent، مالک نقش، effort کیفی یا unknown؛ معیار given/when/then، وابستگی و دلیل اولویت. MVP مشروط به گیت؛ ویژگی بی‌شاهد فرضیه است نه تعهد. ابزار، بازی، B2B پروفایل متفاوت.
5. پیشنهاد خلاقانه AI: الهام، مسئله، ارزشی که انتظار می‌رود، هزینه/مالک/ریسک، آزمون و شرط رد. basis=hypothesis و intent=experiment، جدای ویژگی‌های مشاهده‌شده. ابتکار یا نو بودن را ادعا نکن.
6. UX: نقش/trigger/گام‌ها، loading/empty/error/offline/success، accessibility/RTL و قابلیت آزمون، مسیرهای حساس نقش/خرید، حفظ داده. تصمیم آینده را از MVP جدا کن.
7. Engineering: ADR اولیه تصمیم/جایگزین/tradeoff، مرز معماری، داده و مهاجرت، امنیت/حریم خصوصی، NFR و تست/عملیات، دستگاه یا مقیاس هدف، برآورد مشروط. معماری پیشنهادی پیاده نشده است.
8. Business: assumptions وضعیت unknown/hypothesis/observed؛ unknown نباید عدد یا واحد عددی داشته باشد؛ ادعای مشاهده به فیلد داده معتبر وصل شود. commercial_plan: مخاطب پرداخت، موقعیت، کانال، درآمد، هزینه، آزمون ورود، استفاده مجاز از کد، ورودی تصمیم. سناریوها forecast نیستند؛ گردش نقد و بازگشت سرمایه را یکی نکن. 
9. Risks/experiments: اثر/احتمال/مالک، کاهش و validation_id، برای هر فرضیه آزمون قابل اندازه‌گیری، موفقیت و stop، مسئول و تصمیم بعدی. برنامه تحویل مرحله‌ای با پیش‌نیاز و گیت، نه تاریخ یا بودجه ساختگی.
10. Game: core_loop, progression, economy_fairness, accessibility, live_ops, qa. تقسیم بازیکن و payer؛ پایان/تکرار، آفلاین، توقف ناگهانی، حقوق محتوا، دستگاه ضعیف و کارکرد واقعی. کودک/والد، آموزش و سرگرمی جدا.
11. Utility: jobs_to_be_done, workflow, data_portability. B2B افزون بر آن roles_permissions, auditability, integration, support.
12. مستقل review: نقد semantیک تمام بخش‌ها و تطابق متقابل. بازبینی مستقل AI، نه معیار انسانی؛ نقش‌ها و زمان‌بندی پیشنهاد، نه منابع قطعی. نتیجه اجرای unit/CLI با آزمون واقعی بازار/کاربر یا محصول یکی نیست.

قالب ماشینی: proposal schema_version=1، mode، market/dataset، title/profile، opportunity_id برای open، decision_brief، features، competitive_actions، ux_flows، engineering، business_assumptions، commercial_plan، risks، validation_plan، delivery_plan، profile_details. نمونه‌ها را ببین؛ نام فیلدها در dossier.py و tests/test_dossier.py. نگهداری داده و امنیت ورودی طبق AGENTS.md.
