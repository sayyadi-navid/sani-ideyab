# Validation scope • دامنهٔ اعتبارسنجی

[Release notes](release-notes.md) · [Linux quickstart](quickstart.md) · [راهنما](quickstart.fa.md)

The tested distribution `1.11.2rc1+repair.2` is carried unchanged by v1.11.2-rc.2. Linux Python 3.12.16 and 3.13.5 rebuilt the same wheel. Python metadata permits 3.10 and later. Only the two Linux versions listed here have this acceptance evidence. A pre-provisioned local environment can run `python tests/offline_ci.py 3.12` or the same command with `3.13` on that interpreter. Provision pip, venv, wheel and setuptools locally first. This source tree enables no GitHub Actions workflows.

The public checks exercise installed smoke, preview and repair cases. The broader maintainer results use separate fixtures and test suites. Each interpreter passed 500 of 681 unchanged tests. Of the 181 remaining, 31 failed assertions and 150 encountered errors. The current-contract run passed 681 of 681 after fixture and contract migrations. For 129 rejected legacy scenarios, positive replacements and independent rejection checks were run. An expected rejection alone cannot demonstrate a positive path. Each interpreter also passed 108 focused cases. The Python 3.13 total combines 86 prior and 22 distinct browser-related cases. These results overlap with other suites.

Keep the original export immutable. With an independently trusted manifest digest, product-review can compare target-only demand and broader contexts. Reopen decisions when witnesses change. Keep complete source text and review workspaces outside the source tree. Do not infer feature performance from publisher descriptions or market demand from a sample.

آزمون‌های عمومی برای نصب، پیش‌نمایش و مسیرهای اصلاح‌شده‌اند. اعداد بزرگ‌تر حاصل مجموعه‌های ارزیابی نگهدارنده‌اند و با اجرای آزمون‌های همراه بسته به‌تنهایی بازتولید نمی‌شوند. نتیجهٔ ۶۸۱ از ۶۸۱ به قرارداد جاری مربوط است. در اجرای دست‌نخورده ۵۰۰ مورد موفق بود. دادهٔ زمینهٔ نامعلوم را جدا نگه دارید و تصمیم‌های حساس را به داوری انسانی بسپارید. هیچ ادعای تأیید انسانی، پشتیبانی بومی کامل، آمادگی پایدار یا تکمیل صفحات نظر از این آزمون‌ها نتیجه نمی‌شود.
