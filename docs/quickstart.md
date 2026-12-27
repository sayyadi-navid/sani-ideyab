# Install & run Sani

[راهنمای فارسی](quickstart.fa.md) · [Home](../README.md)

Use a fresh directory and a virtual environment with Python 3.10 or later. Pick one installation route. Avoid sharing a workspace between versions. Compare the download with the published SHA-256 list from a trusted source before installation. On Linux use `sha256sum FILE`, on macOS `shasum -a 256 FILE` and in PowerShell `Get-FileHash FILE -Algorithm SHA256`.

## From a source archive

Work from the directory containing `pyproject.toml`. The engine uses the standard library at runtime. Source builds require setuptools 61 or later and wheel support. Pip's isolated build may download these. For an offline source build, provision the tools in advance and add `--no-index --no-build-isolation` to the install command.

```sh
python -m venv .venv
. .venv/bin/activate
python -m pip install --no-deps .
ideayab --build-info
python tests/smoke.py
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
python -m pip install --no-index --no-deps ./ideayab_engine-1.11.1rc1-py3-none-any.whl
ideayab --build-info
ideayab sani-wizard --locale fa --state welcome --text-only
```

The Python distribution is `ideayab-engine==1.11.1rc1` (PEP 440). Confirm it with `python -m pip show ideayab-engine`. The CLI keeps engine version `1.11.1` and build `1rc1` for compatibility. A future stable `1.11.1` sorts after this candidate.

**Public ZIP test scope.** The offline check exercises only CLI intake, the text wizard and planning. The host-specific tools for continuing browser sessions are omitted. Deep Bazaar review pagination and text expansion require a separate compatible bridge to a trusted, persistent tab and an approved budget. A standard browser alone has not been verified for this workflow. Without the bridge, show partial coverage and the work still pending.

[Code license](../LICENSE) · [Brand notice](../NOTICE)

## First interaction

From the source root, use these synthetic inputs. In the standalone skill folder, omit `skill/ideayab/` from both paths.

```sh
ideayab intake skill/ideayab/examples/intake.json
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
