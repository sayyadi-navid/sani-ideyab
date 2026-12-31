# Windows and Linux quickstart · v1.11.5

[فارسی](quickstart.fa.md) · [Standalone guide](../skill/ideayab/INSTALL.md) · [Downloads](https://github.com/sayyadi-navid/sani-ideyab/releases/tag/v1.11.5)

Use Python 3.10 through 3.14 and a new private project. Keep the old installation with its cases.

## Windows PowerShell

Place the [Skill](https://github.com/sayyadi-navid/sani-ideyab/releases/download/v1.11.5/sani-ideyab-v1.11.5-skill.zip) and [checksums](https://github.com/sayyadi-navid/sani-ideyab/releases/download/v1.11.5/sani-ideyab-v1.11.5-SHA256SUMS.txt) in the project root on local NTFS. Verify the checksum list independently. If you use the Python launcher, substitute `py -3` for `python`.

```powershell
$zip = '.\sani-ideyab-v1.11.5-skill.zip'
$hash = (Get-FileHash $zip -Algorithm SHA256).Hash
$row = Select-String -Path .\sani-ideyab-v1.11.5-SHA256SUMS.txt -Pattern '  sani-ideyab-v1\.11\.4-skill\.zip$'
if (@($row).Count -ne 1 -or $row.Line.Split(' ')[0] -ne $hash) { throw 'Skill checksum mismatch' }
if (Test-Path .\.agents\skills\ideayab) { throw 'Choose a new private project' }
Expand-Archive -LiteralPath $zip -DestinationPath .\.agents\skills
$case = Join-Path $PWD 'sani-private\case-01'
python -I -S -B .\.agents\skills\ideayab\check_native.py --workspace "$case"
if ($LASTEXITCODE -ne 0) { throw 'Preflight stopped' }
```

Check for `READY` and `5MOTION`. Open the project in Codex and select its `ideayab` Skill. Try “Evaluate an Android stock counter for small retailers in Iran. Show me the plan and budget first.” A successful preflight grants no authority.

## Linux CLI

Put all seven release assets in a new directory. Use the named source archive. With Python, venv and pip installed, run the following in Bash.

```sh
set -eu
sha256sum -c sani-ideyab-v1.11.5-SHA256SUMS.txt
python3 -m zipfile -e sani-ideyab-v1.11.5-source.zip .
python3 -m zipfile -e sani-ideyab-v1.11.5-skill.zip .
echo 'a7a6208b3ebfeb24e503bb665dd155e2505a9c8d922db81fb8f2ef6c52f9e070  ideayab_engine-1.11.5-py3-none-any.whl' | sha256sum -c -
(cd sani-ideyab-v1.11.5 && sha256sum -c ../sani-ideyab-v1.11.5-files.sha256)
(cd ideayab && sha256sum -c SHA256SUMS)
unset PYTHONPATH
python3 -m venv .venv
. .venv/bin/activate
python -m pip install --no-index --no-deps ./ideayab_engine-1.11.5-py3-none-any.whl
python -m pip show ideayab-engine
wheel='ideayab_engine-1.11.5-py3-none-any.whl'
digest='a7a6208b3ebfeb24e503bb665dd155e2505a9c8d922db81fb8f2ef6c52f9e070'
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

Confirm product `1.11.5` and build `5MOTION`. Start a new private case for this version. To roll back, reselect the older installation and matching snapshot. Never transfer authority, sessions or outstanding operations.

## Public pages and interactive controls

Run `ideayab sani-doctor --workspace "$PWD/case-01"` in the CLI environment or follow the [PowerShell and Bash guide](../skill/ideayab/references/browser.md) from your verified Skill. Prepare the public plan first. Use `market-coverage` on the same case to see progress by store and prepare the separate review stage.

## Sani in chat

Select `ideayab` in a new conversation and ask Sani to help evaluate an idea. Use `hello.gif` inline, open `hello.html` for a local card or choose a pose in `poses.html` to replay it. Use `--reduced-motion` for a still or `--text-only` for text. Choose new filenames for each export.
