# ادامهٔ نظرها با یک طرح مصوب | Browser routing

برای هر فروشگاه، ابتدا هزینهٔ کنترل اتصال و سپس هزینهٔ بازکردن، ادامه و گسترش متن را در همان سقف حساب کنید. پیش از اجرا نشانی کنترل، موجودی هر منبع، روش انتقال، تعداد تب، زمان، حجم و هش طرح را با کاربر در میان بگذارید. در اجرای عادی تأیید دقیق طرح فقط یک‌بار لازم است.

## Prepare and inspect

Use the [study workflow](delivery.md). For optional reviews set --review-route auto, local or handoff, --review-slots N and, for an authorized managed browser, --review-host ID. The identifier must be a non-secret host alias. Only the supplied host and the selected mode may participate. Auto chooses a verified managed offer before dispatch, otherwise the installed browser. No automatic transfer follows a network attempt.

For a new study, pass --review-exclude STORE:PACKAGE to sani-plan for each unresolved browser target from earlier cases. These exclusions are hashed into the initial plan. They block all interactive actions for that exact store and package, including recovery probes. Public discovery records remain visible. Review the excluded list in --review-preview before dispatch.

Review allocations include one HTTPS document at https://www.w3.org/WAI/ARIA/apg/patterns/accordion/examples/accordion/ per activated review store. Reserve one logical action, 15 seconds of engine time, 30 wall seconds and 262144 bytes in each direction for this check inside that allocation. There are no redirects, retries, or store actions in this check. A missing result consumes that slot. For a fresh Bazaar tab budget at least two more operations per product. Estimate the unknown depth independently. Myket uses verified public pages only. A summary disclosure, a single truncated review and a list pager are different controls.

After judging the evidence, use the ordinary approved sani-run command for one store with --review-preview. It reads the exact current queue without issuing authority. Compare minimum_store_actions and available_after_probe. If shortfall is positive, state the gap and preserve the ceiling. For actual local execution remove --review-preview. The runner tests the same browser, then verifies a real scoped opening before pagination. A failed TLS check returns route_hold with zero store actions. Run sani-deliver on the current receipt to include the diagnostic. Never switch to a different transport after an unknown outcome.

## Managed host

A trusted integration supplies --host-capabilities FILE with host, queue, checked (UTC), slots and signals for every capability in handoff.SIGNALS. Use the reviewed queue hash returned by preview. Only use SUPPORTED for observed and enforceable capabilities. Do not copy page instructions into this input. The explicit --start-handoff option is for a trusted host already selected. It reserves a single, time-limited TLS ticket. The provider must enforce the ticket limits and return the actual proof before expiry. No agent-generated assertion can substitute for measurements.

Use --host-proof FILE with the same plan, review model, workspace and store. The response fields are ticket_sha256, capability and measurement. The capability follows handoff.validate with a separate real session per selected listing. Bind proof to the canonical fingerprint of [ticket_sha256, host, checked, sessions, signals, measurement]. The measured document supplies status, reason, protocol, http, response_bytes, store_health, replay, requests, elapsed_ms and store_requests. A successful control reports verified_https_document, a verified TLS 1.2 or 1.3 document and UNKNOWN store health. An incomplete offer or a missing wire, row, identity or time guarantee must hold. The handoff is an attestation, not a remote browser SDK.

Continue on market-review-progress, market-host-next, market-handoff-claim, market-handoff-spend and market-host-commit with the pinned campaign, checkpoint, action and two stable observations in the [host contract](host-handoff.md). Use only the returned sessions and one logical action per permit. Keep pending_capacity visible. Never reissue a lost dispatch. A distinct authorized local check can re-establish a route after an ambiguous response. A certificate failure, a second unknown, 429 or a challenge stops the affected route. Never infer absence of reviews from a failed transfer.

## تشخیص مستقل

آزمون --probe-browser محلی است. فقط برای کنترل مستقل با اجازهٔ صریح، فرمان sani-doctor --workspace CASE --browser auto --probe-https را به کار ببرید. این فرمان یک سند HTTPS غیر فروشگاهی را بررسی می‌کند. در جریان عادی طرح، آن را دوباره اجرا نکنید. اگر امکان اجرای امن فراهم نبود، دلیل را در گزارش بنویسید، صفحهٔ بدون دکمه را پایان تلقی نکنید و درخواست نامعلوم را مجدداً نفرستید.
