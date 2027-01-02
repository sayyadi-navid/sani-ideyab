# From proposal to evidence · از طرح تا شواهد

[English overview](../README.md) · [راهنما](../README.fa.md) · [Operating rules](../skill/ideayab/references/workflow.md)

The skill is a text workflow. The optional Python engine lives in [skill/ideayab/scripts/ideayab_engine](../skill/ideayab/scripts/ideayab_engine/). Stable evidence and access decisions belong to the local engine and authorized operator. A conversation alone cannot establish either.

| Boundary | Implementation | Check |
|---|---|---|
| Local persistence | `secure_io.py`, `posix_io.py`, `windows_io.py` | Check the actual volume, immutable writes, rotation, single writer, ownership and recovery before authorization. |
| Intake and approval | `intake.py`, `execution.py`, `staged_budget.py` | Verify scope, purpose, targets and time. Re-estimation grants no extra work. |
| Queue and recovery | `research110.py`, `discovery_frontier.py`, `durable_checkpoint.py` | Keep each store/package pair, including late arrivals. Reserve before dispatch. Preserve unresolved attempts. |
| Page identity | `native_identity.py`, `listing_admission.py`, `pdp_validity.py` | Compare the observed page with the requested product. Hold conflicts and incomplete descriptions. |
| Proposed competitors | `scope_relevance.py`, `application_role.py` | Inspect the full description for use and audience. Review the underlying clauses for wrong actors, negation or ambiguity. |
| Text and provenance | `public_page.py`, `public_walk.py`, `review_snapshot.py`, `review_archive.py` | Preserve each observation. Match complete text conservatively. Record repeats, changes, missing controls and gaps. |
| Decision | `research_intelligence.py`, `decision.py`, `sharing.py` | Check evidence references, counters, permissions and unknowns before any decision or share. |

## Native storage contract

`host-capabilities` without a workspace leaves storage readiness unknown. Probing a private workspace creates it if necessary and exercises a disposable child. A valid matching plan, budget and separate permissions are still required for dispatch. Missing storage support never selects another directory automatically.

Linux uses pinned directory descriptors, no-follow operations and file and directory synchronization. Windows uses a fixed local NTFS volume, owner and SYSTEM access for new objects, pinned directory handles, file flushing and same-directory rename. A short directory spelling supplied by Windows must resolve to the same file ID with a consistent reverse name. Reject links, ambiguous destinations and unproven identity. Windows reports `directory_fsync=false`. Process-interruption recovery does not establish physical power-loss durability. Keep a single trusted user and workspace per case. Never expose a case to concurrent untrusted writers.

Use `market-recover --workspace CASE` for inspection. After independently verifying a stopped writer, an explicit `--release-stale-lock` checks the same machine, process and current owner. Uncertain liveness blocks unlock. A separate `--repair-pointer` is only for a verified complete chain. Neither operation authorizes replay.

## What to count

The initial set is the baseline for the run. The active set can grow through secondary discovery or change after an approved scope revision. A ready subset is the work currently executable. A zero-length ready queue can coexist with unresolved access or identity failures. Show the initial set, active set, fully reviewed pages, outstanding work and reasons. If a required page is unresolved, report incomplete coverage.

For eligible listings, distinguish totals displayed by a store, rating counts, visible rows, complete attributable texts, repeated occurrences and deduplicated analysis. An observation may be positive, negative, mixed or inconclusive. Complete texts from old or unspecified versions can describe a need. They do not prove that a specific release is affected today.

The local `public-reviews.jsonl` archive and `market-evidence.jsonl` analysis view serve different purposes. Both remain private. A trusted, separately supplied browser can use the optional `visible_host.py` integration. Public operations require checked identity and session continuity. Missing access or a missing next-page control on Myket's web surface may prevent confirmation of the end. No browser, Android runtime or private endpoint credentials are distributed.

Inspect the description, actor and intended audience before accepting a proposed role.

The CLI retains its conservative `public_release_status` field for plan compatibility. A GitHub release does not change the engine's acceptance state. Preserve the original configuration, ledger, checkpoint and operator approvals outside the checkout. Hashes detect inconsistencies against trusted values. They do not authenticate an operator with unrestricted write access.

## راهنمای خواندن خروجی

در کشف اولیه یک مخرج ثبت می‌شود. کشف‌های بعدی به دامنهٔ فعال اضافه می‌شوند و محدودکردن دامنه نیاز به تصمیم صریح دارد. خالی بودن صف آماده ممکن است هم‌زمان با موارد مسدود یا فاقد هویت معتبر رخ دهد. کنار شمار شناسه‌ها، صفحه‌های کاملاً بررسی‌شده و علت هر مورد باقی‌مانده را گزارش کنید.

شمار امتیاز، ردیف قابل مشاهده، متن کامل، رخداد تکراری و متن تحلیل‌شده را جدا بخوانید. آرشیو مشاهدات و دادهٔ تحلیل هر دو خصوصی‌اند. فقدان کنترل ادامه در وب مایکت می‌تواند پوشش را ناقص نگه دارد. برای ادامهٔ عملیات مرورگر، هویت و همان نشست باید احراز شوند. هیچ کلاینت اندروید یا مرورگر همراه بسته ارائه نمی‌شود.

نقش رقیب را با شرح محصول و مخاطب آن تطبیق دهید. برچسب انتشار GitHub تغییری در وضعیت پذیرش داخلی طرح ایجاد نمی‌کند. پرونده و مجوزها را بیرون مخزن نگه دارید.

## Review handoff

A new reviewed campaign may select one explicit host evidence handoff or the existing resident runtime. A reservation alone grants no dispatch. A trusted host must durably consume the exact claim at the action boundary, enforce budgets and refuse unknown or restricted actions. Read [the host contract](../skill/ideayab/references/host-handoff.md). An agent-relayed observation attests what the operator saw. A browser or a plugin alone cannot establish route health, a complete corpus or independent market validation.

برای اتصال میزبان به دفتر، شناسهٔ محصول، نقش، تب، نسخه، کنترل و قاب پیشین را بررسی کنید. پیش از عمل، مصرف مجوز باید پایدار ثبت شود. در قطع ارتباط، نتیجهٔ نامعلوم را قرنطینه کنید. بدون شاهد مستقل سلامت و مجوز معتبر، ادامه ندهید. گزارش آفلاین، ادعای ناشر، تجربهٔ کاربر و پیشنهاد تحلیلی را جدا نگه دارید.

## Evidence and retry policy since v1.11.2

A retry reserve buys only a named cooldown task in its approved provider and phase. First attempts have a separate counter. A reopened identical profile does not double its support. A context-only substitute must have a successful matching listing receipt. Its job cells stay unknown and cannot authorize a capability. The offline assessment helpers rank leads and compare counter snapshots without transporting observations or creating grants. Product review now includes a second trace projection limited to target requests, support and counters. A change reopens review. No automatic priority or approval follows. Frozen ambiguous PDP peers, malformed JSON-LD, null routes and non-locale parameters stay untrusted. Do not resume older approvals on this build.

در این نسخه، امکان مصرف رزرو مجدد به شناسه و منبع همان طرح محدود است. شاهد جایگزین صرفاً زمینهٔ مقایسه است. اولویت پس از حذف زمینهٔ نامعلوم باید بازبینی شود. تأییدهای قبلی و درخواست‌های زنده به این نسخه منتقل نمی‌شوند.

## Conversation display

`presence.py` maps recorded status to a local presentation. CLI projections carry a `sani-presence/1` descriptor outside plans and receipts. A host may attach a verified image on a pose change. Consent, collection, evidence and budget records remain independent. Named exports use exclusive publication. The HTML card uses a local picture source and the operating system motion preference. The separate pose gallery reads no case, accepts no content from external pages and uses only its bundled, hash-pinned playback controls.

The shared market contract in `shared_budget.py` prices alternate uses of a single action. The signed maximum, store ceilings and purpose remain independent of the estimate. The receipt counts active, exhausted and reserved work separately. The error classifier stores only bounded categories and header presence.
