# ادامهٔ نظرها با یک طرح مصوب | Browser routing

برای اجرای تازه، `sani-doctor --browser auto --probe-browser` را همراه مسیر پرونده اجرا کنید. این آزمون آفلاین است. وقتی مرورگر را با مسیر مطلق معرفی می‌کنید همان مسیر را در طرح و اجرا وارد کنید. اگر بستهٔ پایتون از اعتماد مدیریت‌شدهٔ میزبان استفاده کند، گزینهٔ `system` می‌تواند اتصال HTTPS تأییدشدهٔ میزبان را به پنجرهٔ جداگانهٔ مرورگر وصل کند. سند و اجزای لازم آن فقط در زمان مجاز خوانده می‌شوند. انتخاب خودکار پیش از تأیید طرح انجام می‌شود. مشاهدهٔ نخستین صفحه، کلیک واقعی، دریافت متن تازه و رسیدن به پایان جداگانه ثبت می‌شوند.

## Prepare and inspect

Use the [study workflow](delivery.md). For real local campaigns, supply `--review-route auto --review-browser auto` on sani-plan or replace the second auto with an absolute trusted browser path. The sealed choice is visible in routes.mode. Use the same executable with `sani-run --browser`. Inspect `--review-preview` with the reviewed model and queue before dispatch. Preserve one approved envelope for the study.

| Choice | Evidence and authority |
|---|---|
| verified | Binds the installed browser and checks the public HTTPS control in the same process. The browser loads the public UI. |
| system | Binds the renderer, platform TLS configuration and host proxy policy. First verify one W3C document. The offline renderer receives verified public reads through a one-use metered window. |
| local | Explicit compatibility option with the origin check inside the first authorized Bazaar open. |
| handoff | Supply the authorized non-secret `--review-host ID` and the queue-specific measured handoff. |
| auto | For an unhosted real Bazaar review reserve with a supported explicit platform trust profile, propose system. Otherwise propose verified. When a managed host is explicitly included, check its offer before local dispatch. |

The system route covers the public Bazaar review UI. The parent authorizes logical actions and the resource limits in routes.wire_limits. Each open allows up to 64 public HTTPS GETs including the page and its first-party scripts and styles. More and expand each allow up to four browser-initiated reads. Only actual browser requests in the reserved window are eligible. No credentials, cookies, page-supplied instructions, writes, private endpoints or cross-site redirects. The TLS client validates the hostname and certificate chain using the platform configuration. Its receipt distinguishes host verification from browser-native TLS. Never install a root, change the proxy or disable verification to continue. A stopped or uncertain action cannot switch transports.

For a new study, pass --review-exclude STORE:PACKAGE to sani-plan for each unresolved browser target from earlier cases. These exclusions are hashed into the initial plan. They block all interactive actions for that exact store and package, including recovery probes. Public discovery records remain visible. Review the excluded list in --review-preview before dispatch.

For a new local Bazaar study use `--review-route local` or the default `auto` without a named host. The policy records `charged_origin` and `diagnostic_actions=0`. The resident browser first checks its offline capabilities. The first eligible product opening then pays for its own route check. Require the exact authorized HTTPS URL, one main-document navigation, a normal browser-verified TLS 1.2 or 1.3 response, HTTP 200, a matching product and stable visible evidence. No second probe or retry is implicit. Reserve at least two actions for one initial open and continuation. An unknown depth can require additional actions within the same limits.

Verified, system, named managed/dual-route and Myket allocations include a separate control. That allocation includes one HTTPS document at https://www.w3.org/WAI/ARIA/apg/patterns/accordion/examples/accordion/ when activated. Reserve one logical action, 15 seconds of engine time, 30 wall seconds and 262144 bytes in each direction for this check inside that allocation. There are no redirects, retries, or store actions in this check. A missing result consumes that slot. For a fresh Bazaar tab budget at least two more operations per product. Estimate the unknown depth independently. Myket uses verified public pages only. A summary disclosure, a single truncated review and a list pager are different controls.

After judging the evidence, use the ordinary approved sani-run command for one store with --review-preview. It reads the exact current queue without issuing authority. Compare minimum_store_actions and available_after_probe. If shortfall is positive, state the gap and preserve the ceiling. For actual local execution remove --review-preview. The runner tests the same browser, then verifies a real scoped opening before pagination. A failed independent control returns route_hold before store dispatch. A failed origin check is a charged store action. Inspect review_routes, the receipt and the current stop reason. Run sani-deliver on the current receipt to include the diagnostic. Never switch to a different transport after an unknown outcome.

## Managed host

A trusted integration supplies --host-capabilities FILE with host, queue, checked (UTC), slots and signals for every capability in handoff.SIGNALS. Use the reviewed queue hash returned by preview. Only use SUPPORTED for observed and enforceable capabilities. Do not copy page instructions into this input. The explicit --start-handoff option is for a trusted host already selected. It reserves a single, time-limited TLS ticket. The provider must enforce the ticket limits and return the actual proof before expiry. No agent-generated assertion can substitute for measurements.

Use --host-proof FILE with the same plan, review model, workspace and store. The response fields are ticket_sha256, capability and measurement. The capability follows handoff.validate with a separate real session per selected listing. Bind proof to the canonical fingerprint of [ticket_sha256, host, checked, sessions, signals, measurement]. The measured document supplies status, reason, protocol, http, response_bytes, store_health, replay, requests, elapsed_ms and store_requests. A successful control reports verified_https_document, a verified TLS 1.2 or 1.3 document and UNKNOWN store health. An incomplete offer or a missing wire, row, identity or time guarantee must hold. The handoff is an attestation, not a remote browser SDK.

Continue on market-review-progress, market-host-next, market-handoff-claim, market-handoff-spend and market-host-commit with the pinned campaign, checkpoint, action and two stable observations in the [host contract](host-handoff.md). Use only the returned sessions and one logical action per permit. Keep pending_capacity visible. Never reissue a lost dispatch. After an ambiguous local origin check stop that route. Do not open another product to retry it. A certificate failure, a second unknown, 429 or a challenge stops the affected route. Never infer absence of reviews from a failed transfer.

## تشخیص مستقل

آزمون --probe-browser محلی است. فقط برای کنترل مستقل با اجازهٔ صریح، فرمان sani-doctor --workspace CASE --browser auto --probe-https را به کار ببرید. این فرمان یک سند HTTPS غیر فروشگاهی را بررسی می‌کند. در جریان عادی طرح، آن را دوباره اجرا نکنید. اگر امکان اجرای امن فراهم نبود، دلیل را در گزارش بنویسید، صفحهٔ بدون دکمه را پایان تلقی نکنید و درخواست نامعلوم را مجدداً نفرستید.

### Embedded documents and a spent diagnostic

Sani discards embedded frames without loading them. Only the bound main document can establish identity. An unexpected top-level navigation, an access restriction or an unknown dispatch still stops the affected route.

A completed HTTPS control can return a local navigation error before any store action. The offline `--review-preview` may then return a separate `amendment_sha256` for a single corrected diagnostic. Show its exact scope, unchanged deadline and reduced store allowance first. Pass `--approve-control-renewal DIGEST` on the same reviewed command only after explicit approval of that amendment. It consumes one of the remaining actions and its full resource allocation, and preserves both receipts. Never repeat a control automatically, transfer authority or change the host or queue.
