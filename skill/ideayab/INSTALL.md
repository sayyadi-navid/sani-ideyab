# راه‌اندازی سانی روی Windows و Linux | Native setup

**1.11.10 · 10ROUTES** · نسخهٔ پایدار · Stable

[اسکیل ۱٫۱۱٫۱۰](https://github.com/sayyadi-navid/sani-ideyab/releases/download/v1.11.10/sani-ideyab-v1.11.10-skill.zip) را دریافت و هش آن را با [فهرست فایل‌های انتشار](https://github.com/sayyadi-navid/sani-ideyab/releases/download/v1.11.10/sani-ideyab-v1.11.10-SHA256SUMS.txt) تطبیق دهید. برای ارتقا پوشهٔ کامل اسکیل را در یک پروژهٔ خصوصی تازه نصب کنید و نسخه و پرونده‌های قبلی را جدا نگه دارید.

Use `python -I -B sani.py sani-wizard --gallery --output NEW_FILE.html` in the verified Skill directory with a fresh absolute output path in your private folder. Open the saved file locally. [Chat media and motion preferences](references/presence.md).

پس از به‌روزرسانی، یک گفت‌وگوی تازه باز کنید و اسکیل `ideayab` را انتخاب کنید. بنویسید «سانی سلام، ژست‌هایت را نشان بده». برای ساخت گالری مسیر تازهٔ خروجی را در پوشهٔ شخصی انتخاب کنید.

## محیط گزارش | Report environment

برای [گزارش فارسی](references/delivery.md) از یک محیط مجازی جداگانه و مفسر همان محیط استفاده کنید. اگر برای مرورگر محیط جدا ساخته‌اید، ابزار گزارش را در همان محیط نصب کنید. فایل فونت و تصویر به همراه اسکیل عرضه می‌شود.

Use a dedicated venv for reports. With that environment active, install the optional renderer before using the end-to-end commands, then use the same interpreter for the verified launcher.

```text
python -m pip install --only-binary=:all: PyMuPDF==1.26.6
python -I -B sani.py sani-plan --help
```

## راه‌اندازی در Codex Desktop

۱. از پایتون بومی ۳٫۱۰ تا ۳٫۱۴ استفاده کنید. در ویندوز به WSL یا اجرای برنامه با دسترسی مدیر نیازی نیست. هش ZIP را پیش از استخراج با مقدار دریافتی از منبع معتبر تطبیق دهید.

۲. یک پروژهٔ خصوصی تازه بیرون مخزن عمومی انتخاب کنید. پوشهٔ کامل `ideayab` را از ZIP یا از `skill/ideayab` همین نسخه در `.agents/skills/` پروژه قرار دهید. مسیر نهایی باید `.agents/skills/ideayab/SKILL.md` باشد. نسخهٔ قبلی و پروندهٔ آن را جدا نگه دارید. پروژه را در Codex باز کنید و در فهرست مهارت‌ها مسیر نسخهٔ انتخاب‌شده را بررسی کنید. اگر چند نسخه دیده می‌شوند یا خروجی ساخت دیگری است، ادامه ندهید.

۳. از ریشهٔ همین پروژه در PowerShell و با پایتون ویندوز اجرا کنید. در صورت استفاده از Python Launcher می‌توانید به جای `python` از `py -3` استفاده کنید.

```powershell
$case = Join-Path $PWD 'case-01'
python -I -S -B .\.agents\skills\ideayab\check_native.py --workspace "$case"
```

این فرمان فایل‌های مهارت، هویت موتور، نوشتن، قفل، جابه‌جایی، بازخوانی و ساخت یک طرح مصنوعی را بررسی می‌کند. مسیر پرونده می‌تواند تازه ساخته شود. برای ویندوز، انتظار `READY`، `10ROUTES`، `windows-ntfs`، `SUPPORTED`، `network_calls=0` و `grants_authority=false` داشته باشید. مسیر باید محلی، خصوصی، قابل نوشتن و روی NTFS ثابت باشد. در صورت خطا، کد سیستم و نام مرحله را بررسی کنید. از مسیر شبکه‌ای، لینک، junction یا تغییر سیاست‌های امنیتی برای عبور از خطا استفاده نکنید.

۴. نمونهٔ درخواست در گفت‌وگوی تازه با مهارت انتخاب‌شده

> ساخت موتور و مسیر پرونده را با بررسی محلی تأیید کن. ایده‌ام را بررسی کن و فقط طرح، زمان، بودجه و شرایط توقف را نشان بده. پیش از هر دریافت منتظر تأیید من بمان.

قبل از درخواست تأیید، روی همان پوشه `host-capabilities --workspace` و `market-plan INPUT.json --workspace` را اجرا کنید. فایل طرح را در نام تازه ذخیره کنید. تأیید و وضعیت اجرا بین دو پرونده منتقل نمی‌شود. گزارش‌ها را بیرون مسیر همگام‌سازی یا مخزن عمومی نگه دارید.

## Native setup in English

Verify the ZIP digest independently. Copy the full `ideayab` directory into a fresh private project's `.agents/skills/` for Codex or `.claude/skills/` for Claude Code where supported. Verify which copy your host selects. Keep private cases outside the installation and version control. The PowerShell check above runs with native Windows Python. A local fixed NTFS volume is required. On Linux, run the following from the root of your new Codex project.

```sh
set -eu
case_dir="$PWD/case-01"
python3 -I -S -B .agents/skills/ideayab/check_native.py --workspace "$case_dir"
cd .agents/skills/ideayab/scripts
python3 -B -m ideayab_engine --build-info
python3 -B -m ideayab_engine sani-workflow ../examples/evaluate.json
python3 -B -m ideayab_engine market-plan ../examples/config.json --workspace "$case_dir"
```

The standalone check runs the bundled engine with your local Python with standard libraries only. It inspects the supplied folder and a disposable child. Readiness is local to this path and build. Use a matching owner-approved plan for public acquisition. Check browser continuity separately for interactive reviews. Without a local execution tool, use the [text guide](references/chat.md).

## بررسی مسیرها | Check the two paths

از پوشهٔ همین اسکیل با `python -I -B sani.py sani-doctor --workspace "$case"` وضعیت جست‌وجو و مرورگر را جدا ببینید. [نصب اختیاری درایور، آزمون تب و بازخوانی صف](references/browser.md) را برای مرحلهٔ نظرات دنبال کنید.

Run `sani-doctor` after verifying the Skill. Use the [browser guide](references/browser.md) to prepare an isolated driver for interactive review controls.

## Optional CLI | نصب اختیاری خط فرمان

Use a fresh virtual environment and the matching file `ideayab_engine-1.11.10-py3-none-any.whl`. Read the matching wheel digest in the verified release checksums. Verify the digest independently before installing. From the directory holding that wheel on Windows, run the following commands.

```powershell
python -m venv .venv-sani
.\.venv-sani\Scripts\python.exe -m pip install --no-deps --no-index .\ideayab_engine-1.11.10-py3-none-any.whl
.\.venv-sani\Scripts\ideayab.exe --build-info
.\.venv-sani\Scripts\ideayab.exe host-capabilities --workspace "$case"
```

On Linux use `python3 -m venv .venv-sani` and the executables in `.venv-sani/bin/`. The wheel is optional for the standalone Skill. Keep the original filename when using `verify_install.py`. Confirm the archive before trusting bundled verification tools. Selecting an older verified installation requires its matching snapshot. A pinned workspace stores the engine version in its verification policy. Start a fresh case when changing versions and retain the original installation for its previous cases. Never transfer live grants or retry an unresolved operation.

کد و اسناد تحت مجوز MIT هستند. حقوق تصاویر در [NOTICE](NOTICE) آمده است.

## Interactive review setup

Use `sani-doctor --workspace CASE --browser auto --probe-browser` offline. Add `--review-route auto --review-browser auto` to a new study with a review reserve. Inspect the selected route, control and browser resource budget before approval. Use the same trusted executable with `--browser` during the run.

[Browser routes · مسیرهای مرورگر](references/routes.md)
