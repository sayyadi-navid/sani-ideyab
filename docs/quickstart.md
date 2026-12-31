# Windows and Linux quickstart · 1.11.3.dev1

Use the [native setup and offline check](../skill/ideayab/INSTALL.md) for this branch. Expect `4NATIVE` and `READY` in the exact workspace. On Windows choose local NTFS and native Python. The archived commands and hashes below apply only to the previous release.

## Offline quickstart · v1.11.2

[فارسی](quickstart.fa.md) · [Release downloads](https://github.com/sayyadi-navid/sani-ideyab/releases/tag/v1.11.2) · [Package guide](validation.md)

Use Linux with Python 3.12 or 3.13, venv and pip available. Save all seven named release assets into an empty directory. Use the named source ZIP for these commands. GitHub also generates archives with other root names. Verify the SHA256SUMS file against a digest received independently from a trusted maintainer. Stop on any mismatch.

The GitHub tag v1.11.2 identifies distribution `1.11.2`. Keep the wheel filename as downloaded. In Bash run the following local checks with the synthetic inputs. The plan command makes no store requests.

```sh
set -eu
sha256sum -c sani-ideyab-v1.11.2-SHA256SUMS.txt
python3 -m zipfile -e sani-ideyab-v1.11.2-source.zip .
python3 -m zipfile -e sani-ideyab-v1.11.2-skill.zip .
echo '5aac767ae1f7a1405befca3f6cbd97339e345ca6aa737dc855aff1e188065387  ideayab_engine-1.11.2-py3-none-any.whl' | sha256sum -c -
(cd sani-ideyab-v1.11.2 && sha256sum -c ../sani-ideyab-v1.11.2-files.sha256)
(cd ideayab && sha256sum -c SHA256SUMS)
unset PYTHONPATH
python3 -m venv .venv
. .venv/bin/activate
python -m pip install --no-index --no-deps ./ideayab_engine-1.11.2-py3-none-any.whl
python -m pip show ideayab-engine
wheel='ideayab_engine-1.11.2-py3-none-any.whl'
digest='5aac767ae1f7a1405befca3f6cbd97339e345ca6aa737dc855aff1e188065387'
root=$(python -I -c 'import sysconfig, pathlib; print(pathlib.Path(sysconfig.get_path("purelib")).resolve())')
python -I -S ideayab/verify_install.py "$wheel" "$digest" "$root" wheel
python -I -S ideayab/verify_install.py "$wheel" "$digest" "$(realpath ideayab/scripts)" skill
ideayab --build-info
ideayab host-capabilities
ideayab sani-wizard --state welcome --locale en --text-only
ideayab sani-workflow ideayab/examples/evaluate.json
ideayab sani-workflow ideayab/examples/discover.json
ideayab intake ideayab/examples/intake.json
ideayab market-plan ideayab/examples/config.json
```

Expect the distribution version above, product 1.11.2, build 3HANDOFF and verified_bytes_and_lookup equal to true for each verification. A ready preview grants no authority.

See [standalone setup](../skill/ideayab/INSTALL.md) for the skill. The separate workflow-plugin ZIP is text-only. Use the [chat guide](../IDEAYAB-CHAT.md) when no runtime is available. Keep previous installations and data separate. Roll back by selecting the prior verified environment and matching snapshot. Do not transfer authority, sessions or pending operations.
