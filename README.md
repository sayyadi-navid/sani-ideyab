<p align="center"><img src="assets/ideayab-banner-sani.png" alt="Sani, the golden dog mascot of IdeYab" width="100%"></p>

# Sani | IdeYab

[فارسی](README.fa.md) · [Install & run](docs/quickstart.md) · [Chat instructions](IDEAYAB-CHAT.md) · [How evidence works](docs/architecture-overview.md) · [Changes](CHANGELOG.md)

**Known regression in this prerelease.** The legacy command `ideayab intake` raises `UnboundLocalError` and `tests/smoke.py` fails there. Use the structured preview examples below for evaluation. Keep the legacy check separate.

**Preview · v1.11.2-rc.1** · `ideayab-engine==1.11.2rc1` · Python 3.10+ · English and Persian

**[Download this prerelease](https://github.com/sayyadi-navid/sani-ideyab/releases/tag/v1.11.2-rc.1)** · [Validation and limits](docs/release-notes.md)

## Choose an entry point

- For conversation, the workflow plugin prepares a preview for an idea or open discovery. Account installation on web and mobile is unverified.
- For local execution, use the standalone skill or wheel in a clean environment. Engine 1.11.2 build 3HANDOFF supports a separate host evidence handoff to the same ledger.
- **Live Bazaar collection is on HOLD.** Stop without verified route health and explicit authority. Myket coverage is limited to public web access. A missing control leaves the end unconfirmed.


IdeYab helps a product team decide what to investigate next. Start with an idea, explore an audience's unmet needs, or compare a previous assessment. A portable skill guides the conversation. The Python CLI plans the work, records source observations and links a decision draft to its evidence.

**Live validation is in progress.** Coverage and the quality of interpretation remain open. Use this prerelease for evaluation. Stable distribution requires a separate decision.

## Try a plan in a minute

Unpack the source archive. From its root, use a fresh Python environment. The example is a fictional shop inventory tool. These commands make no store requests.

```sh
python -m venv .venv
. .venv/bin/activate
python -m pip install --no-deps .
ideayab --version
ideayab sani-wizard --state welcome --locale en --text-only
ideayab sani-workflow skill/ideayab/examples/evaluate.json
ideayab sani-workflow skill/ideayab/examples/discover.json
ideayab market-plan skill/ideayab/examples/config.json
```

Look for `ready_for_preview` and zero network calls. In the plan, compare the requested searches, budget, coverage floor and `approval_sha256`. Keep the hash private. Generating the plan gives no permission to run it. Installation from source may fetch build tools. [Wheel, offline and Windows options](docs/quickstart.md).

## Choose an entry point

| Starting point | How to begin | What to expect |
|---|---|---|
| ChatGPT or a regular chat | Attach [IDEAYAB-CHAT.md](IDEAYAB-CHAT.md) and ask for a plan | Guided questions and a text draft. State which tools, if any, actually ran. |
| Codex or Claude Code | Place [the complete skill](skill/ideayab/) in a supported project skill directory | Reusable workflow with optional local execution, subject to host permissions |
| Terminal | Run `ideayab --help` in the installed environment | Inspectable JSON, text and optional local HTML |

For example, ask *“Evaluate an offline stock counter for small shops. First show me the proposed sources, time limit and unresolved questions. Wait before contacting any source.”* No native host UI, browser, background scheduler or account access comes with the package.

## Read the coverage before the recommendation

1. **Discovery.** Each in-scope store and package pair gets a place in a persistent queue, including later discoveries. Card signals only order the work. A queued identifier still needs a product page.
2. **Product pages.** Inspect every eligible page, its identity and full description. Record incomplete pages, restrictions, contradictions and remaining work. A title or excerpt cannot establish a competing use.
3. **Reviews.** For eligible products, aim to inspect every permitted public page and expand every accessible review across all star levels. Further Bazaar pages require explicit approval and a separate compatible browser bridge. This package includes a host contract. A trusted operator must supply the browser and enforce the limits. Myket coverage is limited to its public web surface and may remain partial.
4. **Evidence.** Keep attributed full text, original observations and counterexamples. Missing dates, unknown versions and older reviews can still inform user needs. Repeated text, a rating count or a missing button cannot establish independent users or complete coverage.
5. **Decision.** Separate observations, publisher statements, hypotheses and unknowns. A comparison matrix or PRD is a draft for human review. A report cannot authorize building, spending or publication.

Re-estimate requests, time and record limits as the queue changes. If a limit is reached, pause and show the outstanding work. Resume only from the verified checkpoint with appropriate approval. Never bypass an access restriction or replay an action with an unknown outcome.

The classifier includes narrow, domain-specific rules. Check the audience, actor, wording and counterevidence before relying on a proposed match. No market-wide accuracy is claimed.

[Security](SECURITY.md) · [Contributing](CONTRIBUTING.md) · [MIT for code and documentation](LICENSE) · [Brand notice](NOTICE)
