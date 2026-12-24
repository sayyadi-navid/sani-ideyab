# Engineering guidance

Read `README.md`, `docs/architecture-overview.md` and relevant references in `skill/ideayab/references/` before changes. Keep scope explicit, change small and reversible, and preserve historical behavior unless an intentional contract change is documented. Never represent a synthetic test, source failure, AI inference or missing data as market evidence.

- Use only authorized/public data and bounded acquisition; stop on access challenges or rate limits. No external actions or scheduling without explicit permission.
- Preserve evidence provenance, market, time, identity, independent support, source status and uncertainty. Separate listed from tested features, counters from commercial outcomes and derived text from raw quotations.
- Audit every material claim and retain counterevidence, hypotheses and unknowns. Keep market attractiveness separate from report quality; no automatic build authorization. `report_quality.py` receipts do not certify independent semantic review.
- Add regression tests for changes. Maintain reproducible smoke tests; the maintainer runs the private comprehensive regression suite before publishing. Test the installed wheel and CLI. Synthetic examples must be explicitly identified. Avoid private data in source, tests, fixtures, logs and documentation.
- Default to the Python standard-library architecture, independent source adapters, explicit schema contracts and reproducible checkpoints. Changes to time, identity, evidence or gating require tests and documentation.
- Publication excludes private workspaces, credentials, historical internal archives, real review corpora and monitoring state. See `CONTRIBUTING.md` and `SECURITY.md`.
