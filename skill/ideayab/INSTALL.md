# Sani | راه‌اندازی مهارت مستقل • v1.11.2

[Downloads • دریافت](https://github.com/sayyadi-navid/sani-ideyab/releases/tag/v1.11.2) · [Linux](https://github.com/sayyadi-navid/sani-ideyab/blob/v1.11.2/docs/quickstart.md) · [راهنمای کامل](https://github.com/sayyadi-navid/sani-ideyab/blob/v1.11.2/docs/quickstart.fa.md)

Verify the named skill ZIP using a trusted release digest before extracting it. Keep the complete ideayab folder. From the folder containing this file on Linux, try the offline entry point with Python 3.12 or 3.13 in a clean environment without PYTHONPATH.

هش فایل ZIP را با مرجع مطمئن تطبیق دهید. پوشهٔ ideayab را کامل نگه دارید و از محل همین فایل، نمونهٔ آفلاین را در محیط تمیز لینوکس اجرا کنید.

```sh
set -eu
unset PYTHONPATH
sha256sum -c SHA256SUMS
cd scripts
python3 -B -m ideayab_engine --build-info
python3 -B -m ideayab_engine intake ../examples/intake.json
python3 -B -m ideayab_engine sani-workflow ../examples/evaluate.json
python3 -B -m ideayab_engine market-plan ../examples/config.json
```

Where supported, place ideayab in a new project's `.agents/skills/` for Codex or `.claude/skills/` for Claude Code. Confirm that your host actually lists the skill before selecting it. A chat without execution tools can use [the text guide](references/chat.md). The optional workflow plugin handles intake only.

The optional wheel is `ideayab_engine-1.11.2-py3-none-any.whl`. Keep this filename when using verify_install.py. Its SHA-256 is `5aac767ae1f7a1405befca3f6cbd97339e345ca6aa737dc855aff1e188065387`. Confirm it through a trusted channel. Product 1.11.2 and build 3HANDOFF alone are insufficient.

انتخاب بومی در هر میزبان نیاز به بررسی مستقل دارد. در نبود ابزار، [راهنمای متنی](references/chat.md) در دسترس است. نسخهٔ بستهٔ پایتون `1.11.2` است. پیش‌نمایش مجوز تماس نیست. کد و اسناد تحت مجوز MIT هستند. حقوق تصاویر در [NOTICE](NOTICE) آمده است.
