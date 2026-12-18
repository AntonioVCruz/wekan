"""Stop only our fixture and retain bounded, allowlisted service-log diagnostics."""
import json
import os
import shutil
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
state = ROOT / ".tools/ci-fixture"
output = ROOT / ".tools/testrigor-results"
output.mkdir(exist_ok=True)
print("GitHub Actions run: " + os.environ.get("GITHUB_SERVER_URL", "https://github.com") + "/"
      + os.environ.get("GITHUB_REPOSITORY", "unknown") + "/actions/runs/" + os.environ.get("GITHUB_RUN_ID", "unknown"))
if not list(output.glob("*/run-identity.json")):
    print("No testRigor run started, or exact run identity unavailable.")
# Keep original service output local: it may include request values or signed URLs.
# Counts of fixed diagnostic categories are the only published service-log material.
counts = {}
for service in ("mongo", "wekan"):
    path = state / "primary/current" / (service + ".log")
    if path.is_file() and not path.is_symlink():
        data = path.read_bytes()[-65536:].decode(errors="replace").lower()
        counts[service] = {word: data.count(word) for word in ("error", "fatal", "exception", "listening")}
(output / "failure-log-summary.json").write_text(json.dumps(counts, indent=2) + "\n")
code = 0
if (state / ".fixture-root").is_file():
    result = subprocess.run(["bash", str(ROOT / "tests/e2e/install-wekan.sh"), "stop", "primary"],
                            cwd=ROOT, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    code = result.returncode
(output / "cleanup.json").write_text(json.dumps({"fixture_stop_exit": code, "ephemeral_runner_destroy_required": True}) + "\n")
# Remove only this job's credential/tunnel configuration, after the CLI terminated.
for path in output.glob("*/*"):
    if path.name in {"cli-home", "tmp"} and path.is_dir() and not path.is_symlink():
        assert path.resolve().is_relative_to(output.resolve())
        shutil.rmtree(path)
if code:
    raise SystemExit("Fixture stop failed; destroy the ephemeral runner and inspect locally.")
