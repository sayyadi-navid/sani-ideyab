# Architecture overview

The system combines a host-driven skill with a local Python engine. It does not require the project to operate a hosted inference API or a database server.

| Layer | Responsibility |
|---|---|
| Skill and intake | Interpret request, choose assess/discover/refresh, clarify missing scope |
| Research planning and adapters | Bounded, permitted acquisition and explicit failure status |
| Local workspace | JSONL/SQLite evidence, provenance, checkpointing and retry state |
| Semantic analysis | Host-produced interpretation, hypotheses and reviewer judgment |
| Identity and credibility | Distinguish product, listing, review, source and claim; audit relationships and limitations |
| Product dossier and quality | Generate structured output, connect observations to decisions and expose uncertainty |
| Refresh and monitoring | Compare compatible snapshots; only use an external host scheduler with explicit approval |

The project keeps market transport, storage, analysis and reports separate. `skill/ideayab/SKILL.md` describes the host workflow, `skill/ideayab/references/` contains the data contracts and workflow methods, `skill/ideayab/scripts/ideayab_engine/` implements the engine, and The full acceptance suite is maintained privately. `pyproject.toml` defines the package and CLI entry point.

A release may validate the engine offline without verifying live access or semantic accuracy. Consult its acceptance report. When modifying an adapter or quality gate, preserve old fixtures, record reproducible test receipts and keep market observations distinct from synthetic cases.
