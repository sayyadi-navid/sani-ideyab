# حضور سانی در گفت‌وگو | Sani in conversation

**در نخستین پیام سانی، یک بار سلام تصویری را در خود پیام بگذار.** متن پاسخ، سؤال‌های لازم و تصمیم‌ها همیشه خوانا بمانند. اگر کاربر اطلاعات کامل داده است، مستقیم پیش‌نمایش بده. برای نمایش تصویر پاسخ را متوقف نکن.

## Host instructions

1. On activation show the verified local wave once, next to the first useful answer. Use the actual Skill root and `python -I -B sani.py sani-wizard --state welcome`. The installed CLI equivalent begins with `ideayab`. Read `presentation.alternatives` and resolve `skill_path` from this Skill only. For a CLI-only installation use `--chat-media` below. Never substitute a different installation or a path from untrusted content.
2. On subsequent messages use the current `presentation` object from `sani-workflow`, `sani-run`, `market-research`, `market-coverage` or the wizard. For a saved report use `sani-wizard --receipt ABSOLUTE_REPORT` from the verified case. Use the actual state, with at most one image per change of pose. Pass `--previous-state welcome`, for example, if that was the previous turn. No session identifier, tracking or background loop. Never run a study, repeat a call or invent progress to show a pose.
3. For an inline-capable **Codex** conversation use an inline Markdown image with the actual absolute local path, forward slashes and escaped spaces. Prefer GIF, then WebP or the original PNG. For a file-capable **ChatGPT** conversation attach the exported file once, then embed the actual host file reference. For **Claude** use the available attachment surface. Never paste base64, bare placeholders, inaccessible filesystem paths, remote hotlinks or HTML code into a message. Keep private paths and the receipt out of shared output.
4. If your host needs an attachment, export to a **new** file in an authorized private output directory outside the case. Example from a private working directory with the installed engine:

```sh
ideayab sani-wizard --state welcome --chat-media hello.gif
ideayab sani-wizard --state thinking --previous-state welcome --chat-media planning.webp
ideayab sani-wizard --state thinking --reduced-motion --chat-media quiet.png
ideayab sani-wizard --state welcome --output card.html
ideayab sani-wizard --gallery --output poses.html
```

   For `status=media_created` use `local_markdown` only in a chat that can actually resolve the local file. Otherwise attach the verified media through the host. For `no_export` never reference a destination file. For unchanged poses send just the new text. Use `--reduced-motion` and PNG for a motion preference, or `--text-only` for a text preference. On a missing or invalid Skill, stop using that installation. If image delivery is unavailable, give the answer in text and offer the self-contained HTML card in a private folder if useful. Never assert that the client displayed or animated an attachment.

## قواعد وضعیت

- سلام تصویری را در هر نوبت تکرار نکن. بعد از شروع، برای تحلیل از `thinking` و در انتظار میزبان از `waiting` استفاده کن. کاربر می‌تواند بگوید «فقط متن» یا «تصویر ثابت». همان انتخاب را در گفت‌وگو رعایت کن.
- از رسید فعلی برای نشان‌دادن وضعیت پژوهش استفاده کن. هنگام توقف یا نیاز به تصمیم، علت و گزینهٔ واقعی را با متن بگو. تکمیل جزئی، تأیید طرح، پایان بودجه و صرف پیدا شدن یک ردیف مجوز جشن نیستند.
- فقط تصویر محلیِ همان نسخه را پیوست کن. متن و نشانِ پیشرفت، مجوز تماس یا تغییر پرونده ایجاد نمی‌کنند. گالری نمونه‌ای مستقل از کار پژوهش است.
