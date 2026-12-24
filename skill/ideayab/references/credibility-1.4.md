# قرارداد اعتبار و هویت محصول — v1.4.0 / schema 1

این قرارداد یک لایهٔ آفلاین و محافظه‌کارانه روی Evidence JSONL v1 است؛ مهاجرت یا بازنویسی ledger ندارد. ورودی‌های قدیمی همچنان خوانده می‌شوند ولی ادعای اعتبار قدیمی مجوز استفاده به‌عنوان شاهد مستقل نیست. در نبود رسید، داده را نگه دار، با `unverified`/`unknown` و علت؛ پیشنهاد را فرضیه کن. حتی رسید معتبر به معنای صحت انسانی یا صحت زندهٔ صفحه نیست.

## هویت، منشأ و شمارش

- **Record / review**: `evidence_id`، `source_id`، `source`، `scope`، `url` دقیق عمومی، `market`، `kind`، `dataset`، `observed_at` با timezone، `published_at` یا null، `text` و در صورت احراز `version` و `version_origin`. SHA-256 محتوای canonical JSON به خود رکورد متصل است؛ نمونه ساختگی/مشکوک، تاریخ/URL نامعتبر، تضاد هویت یا تکرار محتوا شاهد مستقل نیست. عدم دسترسی و 404 دلیل جعل نیست.
- **Listing**: hash کوتاه‌شدهٔ `[market, storefront/source, scope, url]`؛ برای بازار و مایکت، HTTPS و مسیر دقیق `/app/{package}`، نه تطبیق نام. Listing در فروشگاه‌های متفاوت جداست؛ نسخه به هر مشاهده متصل است. cohort بازارها مستقل نگه داشته می‌شود.
- **Product**: `product:` + ۳۲ نویسهٔ نخست SHA-256 از `[platform, package, publisher_domain_lowercase]` فقط پس از احراز. package مشترک بدون ناشر مستند کافی نیست. انتقال ناشر، alias، نسخه متعارض و تطبیق میان پلتفرم‌ها به بازبینی نیاز دارند؛ ادغام حدسی ممنوع. محصول واحد در دو فروشگاه یک محصول است؛ نظرهای متفاوت الزاماً خریداران مستقل نیستند. شمار hostnameهای منبع تنها شاخص منشأ است نه اثبات استقلال انسانی. `actor_independence=unknown`.
- **منبع احراز هویت**: رکورد جداگانه در همان ledger، با `kind=feature` و `verification=identity_document`، `dataset=real`، market/scope، `package`، `platform`، `publisher`، `listing_urls` (شامل URL دقیق listing)، URL و زمان مشاهده. authority URL با ناشر منطبق باشد؛ صرف معرفی URL یا ساخت فیلد از نام محصول کافی نیست. فیلدها را فقط از مستند واقعی پر کن. این نسخه منشأ رسمی را با رسید اعلامی میزبان کنترل می‌کند، خودِ صفحه را بازیابی یا امضای ناشر را اعتبارسنجی نمی‌کند.

## سند ورودی و اتصال رسید

ساختار پایه در `examples/credibility-empty.json`. سند جانبی workspace در `inputs/credibility.json` است؛ در `dossier`/`open-assess`/`blueprint`/quality، `identity_registry` در سطح proposal/claim document و `credibility_claims` سند schema 1 با `claims` است. CLI `credibility-audit` سند یکپارچهٔ schema 1 را می‌گیرد. در matrix/competition با `--evidence` و `--credibility` بده. برای رکوردهای غیرمنتسب به محصول هم اعتبار منشأ لازم است؛ نبود authority باعث unverified می‌شود. شناسه‌ها باید به رکوردهای واقعی در همان ورودی اشاره کنند.

```text
identity_registry.schema_version = 1
identity_registry.identities[] = {
  evidence_id, record_sha256, market, storefront, scope, url, observed_at,
  platform, package, publisher, version (or null), canonical_id (optional),
  reviewer, rationale, authority_url, authority_evidence_id, authority_sha256,
  reviewed_at, method, review_status
}
```
`method`: official_identity/direct_test/independent_document؛ `review_status=confirmed` فقط بعد از احراز واقعی و توضیح روش. نسخه null هویت را به‌تنهایی باطل نمی‌کند، ولی ادعای نسخه‌خاص را تأیید نمی‌کند. `observed_at`/`reviewed_at` ISO-8601 با timezone؛ زمان مرور قبل از مشاهده مجاز نیست. تکرار رسید متعارض به unverified تنزل می‌یابد. `record_sha256` و `authority_sha256` از تابع `ideayab_engine.models.fingerprint` هستند؛ تابع JSON با sort_keys=True، ensure_ascii=False، separators=(',', ':')، allow_nan=False را UTF-8 و SHA-256 می‌کند. این hash امضا یا هویت cryptographic reviewer نیست.

## ادعاهای نوع‌دار

`claims[]` حاوی `id`, `section`, `kind`, `statement`, `market`, `author`, `evidence_ids`, `counter_evidence_ids`, `record_hashes` (map ID→hash برای همهٔ شواهد موافق/مخالف)، `coverage_limit`, `counter_search`, `counter_search_status` (found/none_in_sample)، `counter_resolution` (برای هر ضدشاهد: effect=narrowed_statement/different_version/different_facet و rationale)، `target_id`, `target_sha256`, `target_version` در صورت نیاز، و `review` است. هدف گزارش باید دقیقاً همان object ورودی بخش باشد؛ تغییر محتوای هدف رسید را باطل می‌کند. در ماتریس target عبارت است از `{id: feature_id+':'+competitor_id, cell: cell_input, competitor: competitor_input}`؛ در criteria هدف `{id: criterion_name, **criterion}` و در features/competitive_actions/cluster هدف object پیشنهاد پیش از enrichment است. `review={reviewer,status:'supports',rationale,reviewed_at,claim_sha256}`؛ claim_sha256 هش خود ادعا بدون review است. reviewer باید از author متفاوت باشد؛ مستقل بودن واقعی مدل/انسان نیازمند فرایند میزبان است، نه صرف نام متفاوت.

| نوع | شرط و حدود |
|---|---|
| observation | `observation_scope=selected_sample` یا historical_record؛ محدود به نمونه |
| review_report | review، نسخه منتسب به متن نظر (`version_origin=review_metadata`)، تاریخ انتشار معتبر و نسخه هدف یکسان؛ نقل تجربه نه اثبات علت/وضعیت فعلی |
| feature_declared | feature + verification=official_claim، محصول و نسخه مشخص؛ ادعای ناشر نه تست عملکرد |
| feature_tested | feature + direct_test، test_scope برابر، test_result=observed و نسخه مشخص |
| feature_absent | حتی not_observed در تست محدود، نبود مطلق نیست؛ unknown |
| causal_inference | نیازمند مقایسه کنترل‌شده مستقل؛ این موتور به‌تنهایی تأیید نمی‌کند |
| listed_price | price، value/currency برابر رکورد، نسخه و محصول مشخص؛ قیمت اعلامی نه فروش |
| payment | purchase + payment_level>=4 + documented_purchase/transaction_receipt، مبلغ/واحد در صورت ادعای مبلغ منطبق؛ نه بودجه آگهی |
| sales / market_share / counter_change | در claim ledger تأیید نمی‌شوند؛ نیازمند قرارداد جمعیت/مشاهده‌های سازگار جدا |
| hypothesis / requirement / design / scenario | همواره proposal_only؛ AI مستقل و پیش‌فرض فنی هرگز تقاضای اثبات‌شده نیستند |

بخش‌های قرارداد: decision_brief, competitors, competitive_actions, feature_parity, strength, weakness, gap, price, growth, features, mvp, ux_flows, engineering, business_assumptions, economics, risks, commercial_plan, innovation_portfolio, gate, profile_details, delivery_plan, validation_plan, research_context, clusters, opportunities, criteria, claims. برای هر ادعای مهم، رسید نوع‌دار جدا با همان scope و ضدشاهد بساز؛ ارجاع ساختگی رد می‌شود. خروجی `review_attested_observation` صرفاً کنترل نوع/هویت/پیوند و اظهار بازبینی است؛ `unverified` نیازمند مرور و `proposal_only` فرضیه/طرح. ابزار NLP برای entailment آزاد یا detector قطعی نظر جعلی ندارد. `eligible_ids` در بخش support فقط صلاحیت اولیه منشأ/هویت را نشان می‌دهد، نه صدق متن یا اثبات پرداخت. هر بخش free-text بدون رسید منطبق همچنان گزارش اولیه/طرح است؛ نمره کامل جای تأیید معنایی نیست.

## سه مسیر اجرایی و سازگاری

- Feasibility: `research-compile` اعتبار را در report، ماتریس، competition/score و blueprint اعمال می‌کند؛ رسید نامعتبر blocked، داده قدیمی review_required (exit 2) و پیشنهادهای مبتنی بر شاهد بی‌احراز به experiment/validate تنزل می‌یابند. `dossier` برای پروندهٔ نهایی receipt بخش‌ها، هش هدف، شواهد، محدودیت و fields `reported_*` را نگه می‌دارد؛ MVP تعهد اجرا نیست. `matrix` CLI حالت سخت‌گیرانه است؛ API مستقیم `competitor_matrix(matrix)` بدون rows برای مصرف‌کنندهٔ قدیمی، محاسبه تاریخی را در کنار `verified_view` نگه می‌دارد و نباید مبنای تصمیم معتبر قرار گیرد. با `rows=` یا CLI شمارش محافظه‌کارانه را استفاده کن.
- Discovery: `open-assess` برای tier عمیق‌تر در داده واقعی، دو محصول canonical مستقیم، شاهد کافی، claim پیوندخورده به cluster، ضدشاهد و scope/QA را کنترل می‌کند؛ مسیر کم‌شاهد فقط انتقال صریح provisional، نه ساخت. در fixture synthetic شمارش legacy برای تست قرارداد باقی است، نه اعتبار بازار.
- Refresh: `competitor-history` و `monitor-run` تغییر شمارندهٔ همان listing/market را در snapshot سازگار گزارش می‌کنند؛ تعارض ناشر/نسخه/زمان به review، رشد محصول `unknown`. شمارنده رأی/دانلود نه سهم بازار/درآمد. برنامه/receipt قبلی تغییر نمی‌کند، هیچ job تازه از این قرارداد ساخته نمی‌شود.

## اجرا و بازبینی پرونده قبلی

```bash
ideayab credibility-audit evidence.jsonl credibility.json --output credibility-audit.json
ideayab archive-credibility validation/dossier-1.1/educational-game/result.json --output reviewed.json --markdown reviewed.md
```
فرمان دوم فقط metadata خروجی قبلی را ممیزی می‌کند؛ با خام یکسان نیست. در بازی آموزشی، جداگانه آزمون startup/update loop (نصب تازه/نسخه/شبکه/چرخه update)، رفتار بازی offline (اجرای تمرین، ذخیره/همگام‌سازی) و بازیابی entitlement (خرید، restore، اشتراک) تعریف کن. شکایت یک کاربر را علت قطعی هیچ‌یک قرار نده. اگر هویت/نسخه/متن خام موجود نیست، شاهد حفظ می‌شود اما حمایت مستقل صفر و پیشنهاد validate است.

هیچ پژوهش زنده، تماس، نصب وابستگی، تولید محصول یا job با اجرای این ممیزی مجاز نمی‌شود. فقط دادهٔ مجاز و مستند. مرزهای آزمایش و کاستی‌ها در `docs/RELEASE-1.4.md`.
