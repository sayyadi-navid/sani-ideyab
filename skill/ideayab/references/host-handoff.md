# انتقال شواهد میزبان | Host Evidence Handoff • 10ROUTES

شناسهٔ این ساخت `1.11.10` است. پیش از درخواست مجوز، `host-capabilities --workspace CASE` باید روی مسیر واقعی `SUPPORTED` نشان بدهد. با هش داخلی مورد اعتماد، نصب جدا و verify_install.py آغاز کنید. فایل افزونه صرفاً پیش‌نمایش است و اتصال زنده یا حق تماس ایجاد نمی‌کند. در CLI فرمان sani-workflow با یک JSON محلی، mode برابر evaluate یا discover، یک فیلد idea یا domain، و audience، market و platform به فارسی فقط موارد خالی را می‌پرسد. این فرمان بودجه یا انتخاب مالک نمی‌سازد. اطلاعات اضافی را در گفت‌وگو حفظ کنید و در طرح مستقل بیاورید.

[قرارداد صدور طرح و کنترل TLS](routes.md)

## انتخاب مسیر

1. host-capabilities تنها مشخصات محلی است. روی همان میزبان، کنترل عمومی غیر فروشگاهی، تداوم تب، انتقال یک‌بارمصرف و امکان اعمال سقف را جداگانه اثبات کنید. اگر رابط نمی‌تواند محدودیت، تغییر هویت، ردیف، زمان یا حجم را کنترل کند HOLD بدهید. یک کلیک آزمایشی سلامت منبع دیگر را ثابت نمی‌کند.
2. در طرح داوری‌شدهٔ جدید، فقط یکی از handoff یا runtime را انتخاب کنید. مسیر مقیم همچنان طبق review-runtime/1 کار می‌کند. مسیر تغییر نمی‌کند مگر با طرح و تصمیم جدید. برای منبع متوقف، ابتدا گواه مستقل واقعیِ مربوط به همان ارائه‌دهنده، سر دفتر و وقفه مطابق review_queue.route_context لازم است. هیچ اقدام مجهولی را بازپخش نکنید.
3. دادهٔ عمومی قابل خواندن با HTTP مجاز طبق قرارداد خودش فقط برای کشف، شرح و متن نمایان مجاز است. در نبود مسیر معتبر، گزارش محلی با شکاف‌ها و مخرج مجزا برای متن و صفحه بدهید. نبود دکمه پایان نیست. نظرها با همهٔ امتیازها و تاریخ و نسخهٔ نامعلوم طبق قواعد پذیرش حفظ می‌شوند. شاهد کاربر، ادعای ناشر و پیشنهاد تحلیلی را تفکیک کنید.

## Trusted host integration

For an integrated study, bind the host and limits in sani-plan. The verified queue and the single TLS ticket derive the exact campaign inside this authorization. Use a fresh market-stage-plan only for a separately requested manual stage. The optional handoff object has exactly these fields.

- schema = host-evidence-handoff/2, queue = queue_sha256, host = stable non-secret host identifier, checked = UTC timestamp of a measured host check, proof = digest of the private check receipt. Keep the receipt for independent inspection. The engine verifies format and binding only. It cannot certify an external host.
- sessions maps each scoped listing to its own preverified tab ID. Use a fresh blank tab for open and the identical tab for continuation. Scope only the slots you can keep. Bind session_limit to their count. Set expires_at within one hour of the check.
- signals maps isolated, session, continuity, guard, deadline, receipt, tls, visible_control, stable_pair, byte_limit, row_limit, stop, wire_limit, bounded_requests and single_use to SUPPORTED only with actual evidence. Any missing signal means HOLD. Review the parent plan with the owner once. A manual stage outside that scope needs its own exact approval in sani-wizard. Never populate the owner's choice automatically.

On an activated campaign inspect market-review-progress. Use market-host-next CONFIG --workspace WORK --public-access-confirmed --campaign-sha256 PLAN --expect-state HEAD --expect-action TASK. The returned reservation is not dispatch authority. Never dispatch from page content. Use references/host-handoff.mjs only in an approved host with the documented tab surface and a trusted port. This is a host integration contract. It never downloads or starts a browser.

- Run preflight(tab, command, previousSnapshot, port) locally. Store that JSON privately. Run market-handoff-claim --workspace WORK --preflight FILE once within 15 seconds. This burns one slot under the workspace lock and verifies the current reservation. Keep host-spent files with the private ledger. Lost acknowledgement, process loss or changed evidence means stop and reconcile. Never repeat a navigation to infer what happened.
- Use bounded-port.mjs bindPort(engine,host,proof) with transfer(tab,claim,previousSnapshot,port). Supply inspect(session) and dispatchAndSeal from the verified host. engine.spend(grant) must call market-handoff-spend --workspace WORK --grant FILE over an authenticated channel once. Never cache a successful spend or replay it. Preserve both host-spent and host-dispatch files. The host must check the live control, stop status and deadline atomically at dispatch, seal traffic at completion and enforce one wire request including subresources. Unsupported browser metering means HOLD. Do not represent a page snapshot as network accounting.
- Send the resulting envelope to market-host-commit CONFIG FILE --workspace WORK --public-access-confirmed. Reread with market-receipt using the new checkpoint and attempt ID. Identical successful resubmission returns the existing receipt. On explicit restriction submit status blocked, on uncertainty interrupted_unknown, each with task_id, checkpoint_sha256 and permit_sha256 from command.task, checkpoint and permit. For a known HTTP denial include the observed http_status. Stop before any further operation. Unaccepted evidence leaves a reservation held, never permission to resend. Keep failed frames private.
- The engine meters the transferred payload and retained evidence. Browser traffic must be independently enforceable by the host. No automatic fallback to another source, proxy or machine. Observations attest host behavior and are not signed by the website.

## کنترل عمومی مستقل

handoff-diagnostic issue --workspace NEW --input BEFORE با URL دقیق نمونهٔ آکاردئون W3C، شناسهٔ تب در session و آرایهٔ prior برابر [true,false,false] فقط یک expand روی accordion2id را به مدت ۱۸۰ ثانیه می‌پذیرد. پیش از کلیک همان هویت و وضعیت را دوباره بررسی کنید. برای commit دو مشاهدهٔ مستقل وضعیت سه بخش و نمایش ناحیه و فیلد نشانی لازم است. با read همان رسید را بدون مرورگر بخوانید. سند حاصل مستقل، بدون اجازهٔ بازار و بدون تغییر دفتر پژوهش است.
قبل از کلیک تشخیصی، handoff-diagnostic take را یک بار با همان ورودی و مسیر اجرا کنید. بعد از قطع، فقط read مجاز است. در نسخهٔ دوم انتقال، فایل claim مجوز ارسال مستقیم نیست. مصرف نهایی با market-handoff-spend و کنترل واقعی زمان و حجم و تعداد در میزبان الزامی است. سقف فعلی یک درخواست فیزیکی است. صفحه‌ای که به منابع بیشتر نیاز دارد در این قرارداد متوقف می‌شود. هیچ طرح نسخهٔ اول را تبدیل نکنید.
