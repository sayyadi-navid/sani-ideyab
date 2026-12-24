# Contributing to IdeYab

Thank you for helping improve evidence-led product research. Before proposing a change, identify the problem, expected behavior, evidence boundaries and acceptance test. For a substantial feature or source adapter, describe it in an issue before submitting implementation.

## Development

1. Work on a separate branch; use Python 3.10+ and an isolated environment.
2. Read `AGENTS.md` and the relevant contract in `skill/ideayab/references/`.
3. Add deterministic fixtures and tests for success, failure and ambiguous data. Preserve existing tests and avoid unexplained changes to historical reports.
4. Provide a reproducible synthetic CLI smoke test or standalone test for relevant changes. The full internal acceptance suite is maintained separately.
5. Update user-facing documentation and disclose limitations and source authority.

Do not submit session tokens, environment files, private records, user databases or unlicensed datasets. Use synthetic/minimized fixtures whenever possible. Do not bypass access restrictions, solve challenges automatically or build new collection routes that violate source conditions. An external integration may be unverified until its permitted live behavior is checked separately.

Keep pull requests small enough to review, describe how to reproduce the result and explain any contract or behavior changes. For security concerns, follow [SECURITY.md](SECURITY.md) instead of opening a public vulnerability issue.
