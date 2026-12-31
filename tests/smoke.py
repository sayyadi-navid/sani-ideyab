"""Offline check of an installed CLI with fictional inputs. No store operations."""
from importlib.metadata import version
import json
import shutil
import subprocess
import sys
import sysconfig
from pathlib import Path


def cli(*args):
    exe = shutil.which("ideayab")
    if not exe or Path(exe).resolve().parent != Path(sysconfig.get_path("scripts")).resolve():
        raise SystemExit("Activate a clean virtual environment with ideayab installed.")
    result = subprocess.run([exe, *args], capture_output=True, check=True, timeout=30)
    return json.loads(result.stdout.decode("utf-8"))


def require(condition):
    if not condition:
        raise SystemExit("Unexpected CLI result")


if __name__ == "__main__":
    examples = Path(__file__).resolve().parents[1] / "skill" / "ideayab" / "examples"
    require(version("ideayab-engine") == "1.11.3.dev1")
    require(cli("--build-info") == {"product": "1.11.3.dev1", "build": "4NATIVE"})
    for locale, direction in (("fa", "rtl"), ("en", "ltr")):
        greeting = cli("sani-wizard", "--state", "welcome", "--locale", locale, "--text-only")
        require(greeting["dir"] == direction and greeting["state"] == "welcome")
    intake = cli("intake", str(examples / "intake.json"))
    require(intake["status"] == "ready" and intake["execution"] == "not_started")
    require(intake["answers"]["dataset"] == "synthetic" and not intake["scheduler_authorized"])
    plan = cli("market-plan", str(examples / "config.json"))
    require(plan["route"]["execution"] == "not_started" and plan["budget"]["requests"] == 4)
    require(len(plan["approval_sha256"]) == 64)
    print("Offline preview OK. Intake, RTL/LTR wizard and plan only.")
