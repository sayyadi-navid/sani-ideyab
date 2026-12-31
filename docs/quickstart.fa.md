# نصب و شروع سانی ۱٫۱۱٫۳

[English](quickstart.md) · [راهنمای اسکیل](../skill/ideayab/INSTALL.md) · [همهٔ فایل‌ها](https://github.com/sayyadi-navid/sani-ideyab/releases/tag/v1.11.3)

برای کار در Codex به اسکیل مستقل و پایتون بومی ۳٫۱۰ تا ۳٫۱۴ نیاز دارید. در پروژه‌ای تازه و خصوصی شروع کنید. نصب و پرونده‌های قبلی را جدا نگه دارید.

## ویندوز با PowerShell

[اسکیل](https://github.com/sayyadi-navid/sani-ideyab/releases/download/v1.11.3/sani-ideyab-v1.11.3-skill.zip) و [فهرست هش‌ها](https://github.com/sayyadi-navid/sani-ideyab/releases/download/v1.11.3/sani-ideyab-v1.11.3-SHA256SUMS.txt) را در ریشهٔ پروژه روی NTFS محلی بگذارید. اصالت فهرست را از مسیر معتبر بررسی کنید. اگر از اجراگر پایتون استفاده می‌کنید، می‌توانید `python` را با `py -3` جایگزین کنید.

```powershell
$zip = '.\sani-ideyab-v1.11.3-skill.zip'
$hash = (Get-FileHash $zip -Algorithm SHA256).Hash
$row = Select-String -Path .\sani-ideyab-v1.11.3-SHA256SUMS.txt -Pattern '  sani-ideyab-v1\.11\.3-skill\.zip$'
if (@($row).Count -ne 1 -or $row.Line.Split(' ')[0] -ne $hash) { throw 'Skill checksum mismatch' }
if (Test-Path .\.agents\skills\ideayab) { throw 'Choose a new private project' }
Expand-Archive -LiteralPath $zip -DestinationPath .\.agents\skills
$case = Join-Path $PWD 'sani-private\case-01'
python -I -S -B .\.agents\skills\ideayab\check_native.py --workspace "$case"
if ($LASTEXITCODE -ne 0) { throw 'Preflight stopped' }
```

با دیدن `READY` و `4NATIVE` پروژه را در Codex باز کنید و اسکیل `ideayab` را از همین پروژه انتخاب کنید. نمونهٔ درخواست «برای مغازه‌داران ایرانی، ایدهٔ اپ اندرویدی شمارش موجودی را بررسی کن و ابتدا طرح و بودجه را نشان بده.» بررسی نصب مجوز دریافت ایجاد نمی‌کند.

## لینوکس و نصب خط فرمان

هر هفت فایل انتشار را در یک پوشهٔ خالی قرار دهید. از آرشیو نام‌گذاری‌شدهٔ سورس در همین انتشار استفاده کنید. در Bash با پایتون، venv و pip مراحل زیر را اجرا کنید.

```sh
set -eu
sha256sum -c sani-ideyab-v1.11.3-SHA256SUMS.txt
python3 -m zipfile -e sani-ideyab-v1.11.3-source.zip .
python3 -m zipfile -e sani-ideyab-v1.11.3-skill.zip .
echo 'abf635dd1e2dab3efc0307f06395f7f58f11518a237c033b32754c73e97dfaf2  ideayab_engine-1.11.3-py3-none-any.whl' | sha256sum -c -
(cd sani-ideyab-v1.11.3 && sha256sum -c ../sani-ideyab-v1.11.3-files.sha256)
(cd ideayab && sha256sum -c SHA256SUMS)
unset PYTHONPATH
python3 -m venv .venv
. .venv/bin/activate
python -m pip install --no-index --no-deps ./ideayab_engine-1.11.3-py3-none-any.whl
python -m pip show ideayab-engine
wheel='ideayab_engine-1.11.3-py3-none-any.whl'
digest='abf635dd1e2dab3efc0307f06395f7f58f11518a237c033b32754c73e97dfaf2'
root=$(python -I -c 'import sysconfig, pathlib; print(pathlib.Path(sysconfig.get_path("purelib")).resolve())')
python -I -S ideayab/verify_install.py "$wheel" "$digest" "$root" wheel
python -I -S ideayab/verify_install.py "$wheel" "$digest" "$(realpath ideayab/scripts)" skill
ideayab --build-info
ideayab host-capabilities
ideayab sani-wizard --state welcome --locale fa --text-only
ideayab sani-workflow ideayab/examples/evaluate.json
ideayab sani-workflow ideayab/examples/discover.json
ideayab intake ideayab/examples/intake.json
ideayab host-capabilities --workspace "$PWD/case-01"
ideayab market-plan ideayab/examples/config.json --workspace "$PWD/case-01"
```

در هر دو روش هویت نسخه باید `1.11.3` و `4NATIVE` باشد. برای هر مطالعه مسیر خصوصی مستقلی انتخاب کنید. هنگام بازگشت به نسخهٔ قبلی از نصب و پروندهٔ متناظر آن استفاده کنید. مجوز و درخواست‌های تعیین‌تکلیف‌نشده قابل انتقال نیستند.
