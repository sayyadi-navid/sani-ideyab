# Install & run Sani

**Known regression in this prerelease.** The legacy command `ideayab intake` raises `UnboundLocalError` and `tests/smoke.py` fails there. Use the structured preview examples below for evaluation. Keep the legacy check separate.

[راهنمای فارسی](quickstart.fa.md) · [Home](../README.md)

Use a fresh directory and a virtual environment with Python 3.10 or later. Pick one installation route. Avoid sharing a workspace between versions. Compare the download with the published SHA-256 list from a trusted source before installation. On Linux use `sha256sum FILE`, on macOS `shasum -a 256 FILE` and in PowerShell `Get-FileHash FILE -Algorithm SHA256`.

## From a source archive

Work from the directory containing `pyproject.toml`. The engine uses the standard library at runtime. Source builds require setuptools 61 or later and wheel support. Pip's isolated build may download these. For an offline source build, provision the tools in advance and add `--no-index --no-build-isolation` to the install command.

```sh
python -m venv .venv
. .venv/bin/activate
python -m pip install --no-deps .
ideayab --build-info
python tests/preview.py
```

In Windows PowerShell you can invoke the environment directly. This is a suggested setup. Windows and native host presentation have not been verified for this preview.

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install --no-deps .
.\.venv\Scripts\ideayab.exe --version
```

## From the evaluation wheel

Run inside a fresh activated environment beside the verified wheel. The wheel includes the CLI and static assets. Skill instructions and examples ship separately.

```sh
python -m pip install --no-index --no-deps ./ideayab_engine-1.11.2rc1-py3-none-any.whl
ideayab --build-info
ideayab sani-wizard --locale fa --state welcome --text-only
```

The Python distribution is `ideayab-engine==1.11.2rc1` (PEP 440). Confirm it with `python -m pip show ideayab-engine`. The CLI keeps engine version `1.11.2` and build `3HANDOFF` for compatibility. A future stable `1.11.2` sorts after this candidate.

**Offline evaluation.** Use the text wizard, planning and workflow examples below. Bazaar live collection is on HOLD. The included integration contract requires a trusted host with a retained tab, independently enforceable limits and an approved plan. Without it, report partial coverage.

[Code license](../LICENSE) · [Brand notice](../NOTICE)

## First interaction

From the source root, use these synthetic inputs. In the standalone skill folder, omit `skill/ideayab/` from the example paths.

```sh
ideayab sani-workflow skill/ideayab/examples/evaluate.json
ideayab sani-workflow skill/ideayab/examples/discover.json
ideayab market-plan skill/ideayab/examples/config.json
```

The inventory example budgets four possible requests across two stores and makes zero. It intentionally reserves no review stage. A ready intake and an approval digest are a proposal. Private plans can include terms, limits and target identifiers. Keep them out of issues and version control.

## Chat and agent environments

| Environment | Start | Limit |
|---|---|---|
| ChatGPT or ordinary web chat | Attach [IDEAYAB-CHAT.md](../IDEAYAB-CHAT.md) and ask for a plan only. | No execution or installation follows from an attachment. |
| [Codex](https://developers.openai.com/codex/skills) | Copy the entire `skill/ideayab` directory to a new `.agents/skills/ideayab/` under the project. Request `$ideayab`. | Check current skill discovery and shell permissions. |
| [Claude Code](https://code.claude.com/docs/en/skills) | Copy that directory to a new `.claude/skills/ideayab/` in the project. Try `/ideayab` where supported. | Regular Claude chat can use the chat instructions. |

Use a new destination. Do not overwrite an existing skill or assume an installed agent has a particular UI, network access or a retained browser tab. If Python is unavailable, request a text plan. If HTML or the mascot is unavailable, use `--text-only`. A browser integration requires a separately provided, approved, isolated host. No mobile client is included.

## Inspect a paused project without dispatch

Use a private copy of a paused schema 5 workspace with no active writer. Set `WORK` to that copy. Work from a private directory outside the checkout and choose new filenames. The planning example assumes pending product pages. An ineligible stage should be reported as unavailable.

```sh
ideayab market-recover --workspace "$WORK"
ideayab market-estimate "$WORK/market-state.json"
ideayab market-stage-plan "$WORK/market-state.json" --stage pdp --output next-pdp.json
ideayab market-stage-verify "$WORK/market-state.json" next-pdp.json
ideayab sani-wizard --receipt "$WORK/market-report.json" --stage-plan next-pdp.json --text-only
```

For a pending public review action, substitute `--stage reviews` and a fresh plan filename throughout. An unverified plan, a mismatched checkpoint, a lost tab or an unknown attempt must be investigated first. Do not repair pointers, clear locks or retry as part of preparation.

After the operator explicitly accepts the exact limits and targets, `sani-wizard` can save a checkpoint-bound choice with `--confirm-plan` and `--choice-output`. Only the separately authorized `market-research` command with the original configuration, workspace and matching `--choice` can act on it. Re-estimate when the state changes. Consult [the workflow](../skill/ideayab/references/workflow.md) for the evidence and stopping rules.

## Roll back

Return to the previous isolated environment and its untouched workspace. Never overwrite a newer checkpoint with an older state or reuse an approval across versions. Keep project data outside the source directory.

## Preview plugin

Where available on ChatGPT web, open Plugins → Add ZIP file and select only the archive ending in workflow-plugin.zip. Check mobile selection separately in the same account and workspace. Ask “Sani” for a mode choice or “Discover web opportunities in education for teachers in Iran” for a complete preview. Expect no store access. The plugin does not run Python. Account support remains unverified.

From the source root in the new environment run `python tests/preview.py`. To roll back, reactivate the previous environment. Never transfer grants or browser state. Read [the host contract](../skill/ideayab/references/host-handoff.md).

The offline preview uses the standard library. Optional PDF rendering imports PyMuPDF. A resident browser integration imports Playwright. Neither dependency, any browser executable nor additional fonts are bundled. Review licensing and host controls before choosing those optional features. This package does not enable live marketplace access.
