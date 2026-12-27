# Use the standalone skill · راه‌اندازی مهارت مستقل

**v1.11.1-rc.1** · Python 3.10+

Keep this directory intact. Verify the ZIP against a trusted SHA-256 digest first. From the extracted `ideayab` folder, `sha256sum -c SHA256SUMS` checks individual files on systems with GNU coreutils. A list stored beside the files cannot by itself authenticate the publisher.

In a new project, install this directory as `.agents/skills/ideayab/` for Codex or `.claude/skills/ideayab/` for Claude Code where the installed version supports that location. Ask for `$ideayab` or `/ideayab` as appropriate. In ChatGPT or plain Claude chat, attach [the text guide](references/chat.md). These paths and commands depend on the host. Native display and tool access have not been verified.

Try this offline from the folder containing `SKILL.md`. A wheel is optional for this path.

```sh
cd scripts
python -m ideayab_engine --build-info
python -m ideayab_engine sani-wizard --state welcome --locale fa --text-only
python -m ideayab_engine intake ../examples/intake.json
python -m ideayab_engine market-plan ../examples/config.json
```

For an installed command instead, use a fresh virtual environment and the exact verified wheel.

```sh
python -m pip install --no-index --no-deps ./ideayab_engine-1.11.1rc1-py3-none-any.whl
ideayab --build-info
```

The two JSON inputs model a fictional stock counter. They contain no market results. See [workflow](references/workflow.md) before any action.

ابتدا هش ZIP را با مرجع معتبر بسنجید. پوشهٔ کامل مهارت را در مسیر پشتیبانی‌شدهٔ میزبان قرار دهید و روی نصب قبلی ننویسید. چهار فرمان نخست نمونهٔ ساختگی را بدون تماس با فروشگاه بررسی می‌کنند. برای مرورگر و هر اقدام بیرونی مجوز جدا لازم است. در گفت‌وگوی عادی فایل [راهنمای متنی](references/chat.md) را پیوست کنید. نمایش بومی میزبان‌ها تأیید نشده است.

The Python distribution is `ideayab-engine==1.11.1rc1` (PEP 440). Confirm it with `python -m pip show ideayab-engine`. The CLI keeps engine version `1.11.1` and build `1rc1` for compatibility. A future stable `1.11.1` sorts after this candidate.

**Public ZIP test scope.** The offline check exercises only CLI intake, the text wizard and planning. The host-specific tools for continuing browser sessions are omitted. Deep Bazaar review pagination and text expansion require a separate compatible bridge to a trusted, persistent tab and an approved budget. A standard browser alone has not been verified for this workflow. Without the bridge, show partial coverage and the work still pending.

نسخهٔ توزیع پایتون طبق PEP 440 برابر `ideayab-engine==1.11.1rc1` است. با `python -m pip show ideayab-engine` آن را بررسی کنید. برای حفظ سازگاری، CLI نسخهٔ موتور `1.11.1` و شناسهٔ ساخت `1rc1` را گزارش می‌کند. نسخهٔ پایدار آتی `1.11.1` بعد از این پیش‌انتشار قرار می‌گیرد.

**دامنهٔ آزمون ZIP عمومی** فقط دریافت ورودی، ویزارد متنی و برنامه‌ریزی آفلاین از CLI بررسی شده‌اند. ابزارهای اختصاصی میزبان برای ادامهٔ نشست مرورگر در بسته نیستند. دریافت صفحه‌های بعدی نظرهای بازار و بازکردن متن‌های بریده به یک رابط واسط جداگانه و سازگار، همان تب معتبر و بودجهٔ تأییدشده نیاز دارد. کارکرد این مسیر با مرورگر عادی به‌تنهایی احراز نشده است. در نبود واسط، پوشش ناقص و کار باقی‌مانده را گزارش کنید.

[MIT](LICENSE) · [Brand image notice | اطلاعیهٔ تصاویر برند](NOTICE)
