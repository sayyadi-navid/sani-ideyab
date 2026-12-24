# Quick start

## Choose your environment

- **Web chat:** attach `IDEAYAB-CHAT.md`. The host must have suitable tools for real research; otherwise analyze authorized supplied evidence and report limitations.
- **Agent Skills:** copy the complete `skill/ideayab/` folder, including its scripts and references, to a directory supported by your installed host. Consult that host's current skill installation guide. This repository does not change host settings for you.
- **Local Python:** run the CLI from a source checkout or install the wheel provided by a release. The Python engine performs deterministic operations; a host model interprets and reviews free-text evidence.

## Install the skill in Codex or Claude Code

From the repository root, copy the complete folder into your target project's skill directory. Inspect the skill first. Use a fresh project or a destination that does not already contain an `ideayab` skill to avoid overwriting an installation.

| Host | Project-local path | Personal path | Invocation |
|---|---|---|---|
| Codex | `.agents/skills/ideayab/` | `~/.agents/skills/ideayab/` | `$ideayab` or request activation |
| Claude Code | `.claude/skills/ideayab/` | `~/.claude/skills/ideayab/` | `/ideayab` or natural language |
| ChatGPT conversation | Attach `IDEAYAB-CHAT.md` | No native installation implied | Ask to use the attached instructions |

See the [Codex skill documentation](https://developers.openai.com/codex/skills) and [Claude Code skill documentation](https://code.claude.com/docs/en/skills). On both CLI hosts, the engine and actual research depend on the host's available Python, browsing and tool permissions. Chat-only use cannot guarantee the same execution features.

## From the source checkout

Linux/macOS (Bash):

```bash
export PYTHONPATH="$PWD/skill/ideayab/scripts"
python -m ideayab_engine --version
python -m ideayab_engine --help
python -m ideayab_engine intake examples/intake-discovery.json
```

Windows (PowerShell):

```powershell
$env:PYTHONPATH = Join-Path (Get-Location) 'skill/ideayab/scripts'
python -m ideayab_engine --version
python -m ideayab_engine --help
python -m ideayab_engine intake examples/intake-discovery.json
```

## Install an official release wheel

Download the wheel from the release you intend to use. Check its SHA-256 against the release's manifest, then install from the downloaded file inside an isolated environment. The placeholders below mean the actual downloaded path, not a package registry name.

```bash
python -m venv .venv
source .venv/bin/activate
python -m pip install --no-index --no-deps /path/to/ideayab_engine-RELEASE-py3-none-any.whl
ideayab --version
ideayab --help
```

On Windows use `.venv\Scripts\Activate.ps1` to activate, or execute `.venv\Scripts\python.exe -m pip` and `.venv\Scripts\ideayab.exe` directly. Do not bypass local execution policy to activate a virtual environment.

The engine requires Python 3.10 or newer; exact validated environments belong in the release acceptance report. A wheel installs the engine, not the host's skill directory.

## First run

Ask your host: `Start IdeYab`. Pick Assess an idea, Discover opportunities, or Update research. You may set a market, product type, platform, depth, constraints and target audience. A complete natural-language request skips redundant questions. Use `examples/intake-discovery.json` for an offline synthetic smoke test. It is not market research.

## Before real collection

Use only public or explicitly authorized data. Respect terms, rate limits, privacy and access restrictions; stop on a challenge or access denial. Never treat missing data as a zero result. Keep live workspaces and raw data out of public commits. Scheduling a follow-up is separate from collecting or comparing data; approve the job only after reviewing its exact scope and date.

## Results

The resulting dossier distinguishes observed evidence, derived analysis, AI proposals, risks and unknowns. Read the quality gate and the next validation action first, then inspect the supporting evidence.
