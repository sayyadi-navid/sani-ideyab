# Research workflow · گردش کار بررسی

[راهنمای دریافت عمومی و مرورگر | Browser and public collection](browser.md)

[حضور سانی در پیام‌ها | Display Sani in chat](presence.md)

Show the welcome pose on activation. Follow the verified `presentation` field at later milestones. The local gallery is separate from case status.

Use [the integrated delivery workflow](delivery.md) for a full study. The planning and additional approval steps below apply to separate manual stages outside the approved plan. Apply the evidence and safety rules to both paths.

## English

| Step | Operator check | Stop or continue |
|---|---|---|
| Local readiness | Run `host-capabilities --workspace CASE` and check for `SUPPORTED`. Pass the same path to `market-plan CONFIG --workspace CASE`. | Resolve storage problems before asking for approval. The check never grants access. |
| Intake and proposal | Use `sani-workflow` and `market-plan` with their respective input schemas. Check audience, tasks, sources, requests, retries, records, bytes and time. | Resolve missing inputs. Don't contact sources during planning. |
| Authorization | In a separate, explicitly approved job use the exact schema 5 plan and its `approval_sha256`. Verify the configuration and public-access permission. | A different hash needs a new review. Preserve reservations and receipts. |
| Product pages | Read the initial and active counts, outstanding reasons and ready subset in `pdp-queue.json`. Include late and secondary listings keyed by store plus package. | Rank determines order. Check the full description on each admitted page. Keep missing or blocked pages outstanding. |
| Scope and meaning | Compare the actor, intended user, task, polarity and time. Consider direct, substitute, adjacent and uncertain cases. | A beneficiary, a keyword or a publisher claim cannot establish operated functionality. Flag uncertain meaning for review. |
| Visible evidence | Read `market-coverage --workspace CASE`. Record the verified rows and unresolved controls before proposing a review campaign. | Report partial findings even when the interactive driver is unavailable. |
| Public reviews | Seek every accessible page and full text for eligible listings across all star levels. Keep observations scoped to the verified product. | A trusted host must preserve the authorized tab and perform one visible operation per grant. Without that capability, record partial coverage. |
| Further work | Re-estimate at each checkpoint with `market-estimate`. Use `market-stage-plan` with `--stage pdp` or `--stage reviews` and a new output file, then `market-stage-verify` and `sani-wizard`. | Show the exact plan to the user. Continue only after explicit approval for that state. Alternatively pause, narrow scope or request a partial draft. |
| Output | Compare the private observation archive with the deduplicated analysis view. Check support, counters, remaining scope and source status. | Report uncertainty separately. Require explicit human review before sharing or acting. |

**Visible reviews.** A public product page may begin with zero visible reviews and a scoped, working list control. For Bazaar, follow visible all-reviews, expand and more controls only as authorized. For Myket, use public web access only. A hidden route, mobile assumption or guessed URL cannot fill a gap. One view can reorder, add or remove rows. Retain prior occurrences. A source identifier helps match a review. Without one use conservative full-text and metadata matching. Keep occurrence counts distinct from new texts and independent authors. Require affirmative end evidence and reconcile unresolved gaps. Missing controls, repeated content and rating totals alone cannot close coverage.

**Interruption.** Check the last committed state before any next action. `market-recover` without repair flags inspects a workspace. Do not replay an unknown operation. A verified lost tab or changed control before the next reservation can be recorded via `market-defer-visible` for the exact affected listing. Independent eligible work remains subject to the same approvals. Use `market-host-next` only when an approved operation can actually be completed. It reserves work. `market-host-commit` requires the matching result. Never create a replacement receipt or edit state by hand.

**Interpretation.** Keep full text observations in private storage. Summarize a need with supporting and opposing observations, scope, alternatives and a test. Nullable author, date or version limits inference. Do not assert current feature behavior, independent customer counts or demand from these records.

## فارسی

برای پژوهش کامل، از [مسیر یکپارچهٔ تحویل](delivery.md) استفاده کن. دستورهای مرحله‌ای و تأیید مجدد در این بخش برای کار جداگانهٔ خارج از طرح تأییدشده‌اند. قواعد شاهد و ایمنی در هر دو مسیر برقرارند.

ابتدا هویت `13FLOW` و مسیر خصوصی را با `host-capabilities --workspace CASE` بررسی کن. همان مسیر را به `market-plan` بده. بدون تأیید قابلیت ذخیره روی مسیر واقعی از کاربر مجوز اجرا نگیر.

۱. در `intake` مخاطب، مسئله و دامنه را بررسی کن. در `market-plan` درخواست‌ها، زمان، تلاش مجدد، حجم و ظرفیت رکوردها را نشان بده. پیش از تماس، همان طرح و محدودهٔ مجاز را به تأیید کاربر برسان.

۲. در `pdp-queue.json` مخرج اولیه، دامنهٔ فعال، صف آماده و علت هر مورد باقی‌مانده را بخوان. هر ترکیب فروشگاه و بسته، حتی در کشف ثانویه، به بررسی صفحهٔ کامل نیاز دارد. تشخیص کاربرد را با فاعل، مخاطب، عمل، زمان و نفی در متن کامل بسنج. نامزد نامطمئن همچنان نیاز به داوری دارد.

۳. برای محصولات واجد شرایط، تمام صفحات عمومی قابل‌دسترسی و متن کامل نظرها را در همهٔ امتیازها دنبال کن. در بازار، شروع از صفر متن فقط با دکمهٔ معتبر همان محصول ممکن است. هر بازکردن، نمایش متن کامل یا بارگذاری بیشتر باید به همان تب و یک مجوز مشخص متصل باشد. مایکت محدود به وب عمومی است. نبود دکمه، تکرار ردیف یا شمار امتیازها پایان قطعی نیست.

۴. ترتیب و محتوای فهرست تغییر می‌کند. هر مشاهده و رسید قبلی را نگه دار. برای تطبیق، شناسهٔ واقعی نظر یا در نبود آن، متن کامل و فرادادهٔ موجود را به کار ببر. تعداد مشاهده، متن تازه و نویسندهٔ مستقل را یکی نگیر. تاریخ یا نسخهٔ نامعلوم به‌تنهایی مانع تحلیل تجربه نیست.

۵. در توقف، ابتدا وضعیت را با `market-recover` بدون گزینهٔ تعمیر بررسی کن. نتیجهٔ نامعلوم را دوباره نفرست. کمبود مجوز، منع دسترسی، از دست رفتن تب و ناتمام بودن صفحه را ثبت کن. گم‌شدن تب پیش از رزرو بعدی را فقط برای همان فهرست می‌توان با `market-defer-visible` ثبت کرد. هنگام تغییر وضعیت از `market-estimate` و `market-stage-plan` استفاده کن. طرح جدید باید بررسی و دوباره تأیید شود.

۶. پیش‌نویس باید شامل پوشش واقعی، کار باقی‌مانده، نیاز، شاهد موافق و مخالف، راه‌حل‌های موجود، فرضیه و آزمون بعدی باشد. پروندهٔ خصوصی و محتوای خام را منتشر نکن. در نبود ابزار، وضعیت ناقص را شفاف اعلام کن.

For a new multi-store study follow the [shared budget procedure](delivery.md). Use one proposal through the final review queue and account for every residual page. Preserve exact caps on previously fixed plans.
