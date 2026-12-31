# نصب و آزمون آفلاین · v1.11.2-rc.2

[English](quickstart.md) · [فایل‌های همین تگ](https://github.com/sayyadi-navid/sani-ideyab/releases/tag/v1.11.2-rc.2) · [حدود اعتبار](validation.md)

روی لینوکس با Python 3.12 یا 3.13 و ابزارهای venv و pip آماده، یک پوشهٔ خالی بسازید. هفت پیوست نام‌دار همین انتشار را در آن ذخیره کنید. آرشیوهای خودکار GitHub را جایگزین فایل source.zip نکنید. هش فهرست SHA256SUMS را از مسیر مستقل مطمئن تطبیق دهید. اگر هشی متفاوت بود، ادامه ندهید.

برچسب انتشار v1.11.2-rc.2 و نام بستهٔ پایتون `1.11.2rc1+repair.2` است. ZIP حاوی Wheel را باز کنید تا علامت + در نام حفظ شود. این دستورها در پوستهٔ Bash با همان نام فایل‌ها، نمونه‌های مصنوعی را آزمایش می‌کنند. دستور market-plan فقط برنامه می‌سازد.

```sh
set -eu
sha256sum -c sani-ideyab-v1.11.2-rc.2-SHA256SUMS.txt
python3 -m zipfile -e sani-ideyab-v1.11.2-rc.2-source.zip .
python3 -m zipfile -e sani-ideyab-v1.11.2-rc.2-wheel.zip .
python3 -m zipfile -e sani-ideyab-v1.11.2-rc.2-skill.zip .
echo '6cb2f34c0bd26981033288aa22d052ddfa486db231418d8d8969b585e3ece9a1  ideayab_engine-1.11.2rc1+repair.2-py3-none-any.whl' | sha256sum -c -
(cd sani-ideyab-v1.11.2-rc.2 && sha256sum -c ../sani-ideyab-v1.11.2-rc.2-files.sha256)
(cd ideayab && sha256sum -c SHA256SUMS)
unset PYTHONPATH
python3 -m venv .venv
. .venv/bin/activate
python -m pip install --no-index --no-deps ./ideayab_engine-1.11.2rc1+repair.2-py3-none-any.whl
python -m pip show ideayab-engine
wheel='ideayab_engine-1.11.2rc1+repair.2-py3-none-any.whl'
digest='6cb2f34c0bd26981033288aa22d052ddfa486db231418d8d8969b585e3ece9a1'
root=$(python -I -c 'import sysconfig, pathlib; print(pathlib.Path(sysconfig.get_path("purelib")).resolve())')
python -I -S ideayab/verify_install.py "$wheel" "$digest" "$root" wheel
python -I -S ideayab/verify_install.py "$wheel" "$digest" "$(realpath ideayab/scripts)" skill
ideayab --build-info
ideayab host-capabilities
ideayab sani-wizard --state welcome --locale fa --text-only
ideayab sani-workflow ideayab/examples/evaluate.json
ideayab sani-workflow ideayab/examples/discover.json
ideayab intake ideayab/examples/intake.json
ideayab market-plan ideayab/examples/config.json
python sani-ideyab-v1.11.2-rc.2/tests/smoke.py
python sani-ideyab-v1.11.2-rc.2/tests/preview.py
python sani-ideyab-v1.11.2-rc.2/tests/repair.py
```

خروجی باید نسخهٔ توزیع بالا، محصول 1.11.2 و ساخت 3HANDOFF را نشان دهد. هر دو نتیجهٔ verify_install باید verified_bytes_and_lookup برابر true داشته باشند. خروجی آمادهٔ پیش‌نمایش، مجوز دریافت نیست. کنترل host-capabilities به تنهایی سلامت مرورگر را اثبات نمی‌کند.

برای استفادهٔ مستقل از اسکیل، [نصب مهارت](../skill/ideayab/INSTALL.md) را بخوانید. افزونهٔ workflow-plugin.zip جداست و فقط پیش‌نمایش متنی می‌دهد. در نبود ابزار اجرایی [راهنمای گفت‌وگو](../IDEAYAB-CHAT.md) را به کار ببرید. اگر نسخهٔ قبلی دارید، محیط و داده‌های آن را جدا نگه دارید. برای بازگشت، همان محیط معتبر قبلی و نسخهٔ متناظر داده را دوباره انتخاب کنید. مجوز، نشست یا عملیات معلق را منتقل نکنید.
