# Windows and Linux quickstart · v1.11.13

[فارسی](quickstart.fa.md) · [Standalone guide](../skill/ideayab/INSTALL.md) · [Downloads](https://github.com/sayyadi-navid/sani-ideyab/releases/tag/v1.11.13)

Use Python 3.10 through 3.14 and a new private project. Keep the old installation with its cases.

## From one approval to an illustrated report

Select `ideayab` in a fresh conversation. Try “Evaluate inventory counting for small shops. Include time and review allocations in one proposal. After approval, deliver one illustrated Persian PDF with the executive brief, product discovery, requirements and technical feasibility. Link each proposal to its evidence and a falsifiable test.” Follow [the delivery guide](../skill/ideayab/references/delivery.md) for the exact commands.

Use a dedicated environment for your project, including the browser driver when needed. Install the report renderer with the interpreter that launches the Skill.

```text
python -m pip install --only-binary=:all: PyMuPDF==1.26.6
```

Launch the Skill with that interpreter and `python -I -B sani.py` from its verified directory. For the CLI use `python -m pip install "./ideayab_engine-1.11.13-py3-none-any.whl[report]"`. Vazirmatn and the Sani illustration travel with the package. Optionally select your own licensed local regular and bold typefaces before planning.

## Windows PowerShell

Place the [Skill](https://github.com/sayyadi-navid/sani-ideyab/releases/download/v1.11.13/sani-ideyab-v1.11.13-skill.zip) and [checksums](https://github.com/sayyadi-navid/sani-ideyab/releases/download/v1.11.13/sani-ideyab-v1.11.13-SHA256SUMS.txt) in the project root on local NTFS. Verify the checksum list independently. If you use the Python launcher, substitute `py -3` for `python`.

```powershell
$zip = '.\sani-ideyab-v1.11.13-skill.zip'
$hash = (Get-FileHash $zip -Algorithm SHA256).Hash
$row = Select-String -Path .\sani-ideyab-v1.11.13-SHA256SUMS.txt -Pattern '  sani-ideyab-v1\.11\.12-skill\.zip$'
if (@($row).Count -ne 1 -or $row.Line.Split(' ')[0] -ne $hash) { throw 'Skill checksum mismatch' }
if (Test-Path .\.agents\skills\ideayab) { throw 'Choose a new private project' }
Expand-Archive -LiteralPath $zip -DestinationPath .\.agents\skills
$case = Join-Path $PWD 'case-01'
python -I -S -B .\.agents\skills\ideayab\check_native.py --workspace "$case"
if ($LASTEXITCODE -ne 0) { throw 'Preflight stopped' }
```

Check for `READY` and `13FLOW`. Open the project in Codex and select its `ideayab` Skill. Try “Evaluate an Android stock counter for small retailers in Iran. Show me the plan and budget first.” A successful preflight grants no authority.

## Linux CLI

Put all seven release assets in a new directory. Use the named source archive. With Python, venv and pip installed, run the following in Bash.

```sh
set -eu
sha256sum -c sani-ideyab-v1.11.13-SHA256SUMS.txt
python3 -m zipfile -e sani-ideyab-v1.11.13-source.zip .
python3 -m zipfile -e sani-ideyab-v1.11.13-skill.zip .
wheel='ideayab_engine-1.11.13-py3-none-any.whl'
digest=$(awk -v f="$wheel" '$2 == f {print $1}' sani-ideyab-v1.11.13-SHA256SUMS.txt)
test "${#digest}" -eq 64 && printf '%s  %s\n' "$digest" "$wheel" | sha256sum -c - || exit 1
(cd sani-ideyab-v1.11.13 && sha256sum -c ../sani-ideyab-v1.11.13-files.sha256)
(cd ideayab && sha256sum -c SHA256SUMS)
unset PYTHONPATH
python3 -m venv .venv
. .venv/bin/activate
python -m pip install --no-index --no-deps ./ideayab_engine-1.11.13-py3-none-any.whl
python -m pip show ideayab-engine
root=$(python -I -c 'import sysconfig, pathlib; print(pathlib.Path(sysconfig.get_path("purelib")).resolve())')
python -I -S ideayab/verify_install.py "$wheel" "$digest" "$root" wheel
python -I -S ideayab/verify_install.py "$wheel" "$digest" "$(realpath ideayab/scripts)" skill
ideayab --build-info
ideayab host-capabilities
ideayab sani-wizard --state welcome --locale en --chat-media hello.gif
ideayab sani-wizard --state welcome --locale en --output hello.html
ideayab sani-wizard --gallery --locale en --output poses.html
ideayab sani-workflow ideayab/examples/evaluate.json
ideayab sani-workflow ideayab/examples/discover.json
ideayab intake ideayab/examples/intake.json
ideayab host-capabilities --workspace "$PWD/case-01"
ideayab market-plan ideayab/examples/config.json --workspace "$PWD/case-01"
```

Confirm product `1.11.13` and build `13FLOW`. Start a new private case for this version. To roll back, reselect the older installation and matching snapshot. Never transfer authority, sessions or outstanding operations.

## Public pages and interactive controls

For a study with reviews, include a per-store allocation in the initial proposal. Use the same interpreter for the browser driver and the report renderer. After reviewing the product pages, inspect the queue with the approved `sani-run` command and `--review-preview`. The [browser routing guide](../skill/ideayab/references/routes.md) explains how to select a route and read the connection result.

Run `ideayab sani-doctor --workspace "$PWD/case-01"` in the CLI environment or follow the [PowerShell and Bash guide](../skill/ideayab/references/browser.md) from your verified Skill. Prepare the public plan first. Use `market-coverage` on the same case to see progress by store and see which approved review work remains.

## Sani in chat

Select `ideayab` in a new conversation and ask Sani to help evaluate an idea. Use `hello.gif` inline, open `hello.html` for a local card or choose a pose in `poses.html` to replay it. Use `--reduced-motion` for a still or `--text-only` for text. Choose new filenames for each export.

## Interactive review setup

Use `sani-doctor --workspace CASE --browser auto --probe-browser` offline. Add `--review-route auto --review-browser auto` to a new study with a review reserve. Inspect the selected route, control and browser resource budget before approval. Use the same trusted executable with `--browser` during the run.

[Browser routes · مسیرهای مرورگر](../skill/ideayab/references/routes.md)

For the verified system transport, choose `system` for GET-only reads or `system-ui` for bounded anonymous public review pagination. The latter can include one same-origin POST generated by the actual review button within the per-click read allowance. Approval is specific to that behavior. Requests with unsupported arguments stay local.

Opt into `system-list` only after reviewing the additional public origin and CORS permission check in the [route guide](../skill/ideayab/references/routes.md). The existing per-click ceiling includes that check.

## Choose a study

For broad research use `sani-plan CONFIG --study-scope market --workspace CASE --output PREPARED` with the review options in the [delivery guide](../skill/ideayab/references/delivery.md). For named products use `targeted`. For a technical check use `diagnostic`. Review the search families, limits and conditional steps before approval. After adjudication use `sani-deliver --workspace CASE --expect-receipt SHA --analysis AUTHORED.json`. Read the four chapters in the PDF and keep the evidence ledger in the private case. Add `--edition archive` to prepare a detailed copy for internal review.

For an adaptive market study, use [one shared plan](../skill/ideayab/references/delivery.md) with `--study-scope market --shared-budget`. Compare the expected work and actual receipts by store.
