"""Resource admission for the standard public GitHub Ubuntu runner profile."""
import json
import os
import platform
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
GIB = 1024**3


def check(measured, build=False):
    if measured["os"] != "Linux" or measured["arch"] != "x86_64" or measured["ubuntu"] != "24.04":
        raise ValueError("Ubuntu 24.04 x64 required")
    if measured["python"] != "3.12.3":
        raise ValueError("Ubuntu Python 3.12.3 required")
    if measured["ram_bytes"] < 14 * GIB or measured["cpus"] < 4:
        raise ValueError("standard public runner profile requires >=14 GiB RAM and four CPUs")
    if measured["free_disk_bytes"] < (8 if build else 12) * GIB:
        raise ValueError("insufficient workspace disk for this build stage")


def main():
    os_release = dict(x.split("=", 1) for x in Path("/etc/os-release").read_text().splitlines() if "=" in x)
    measured = {"os": platform.system(), "arch": platform.machine(), "ubuntu": os_release.get("VERSION_ID", "").strip('"'),
                "python": platform.python_version(), "cpus": os.cpu_count(),
                "ram_bytes": int(Path("/proc/meminfo").read_text().split("MemTotal:")[1].split()[0]) * 1024,
                "free_disk_bytes": shutil.disk_usage(ROOT).free,
                "image_os": os.environ.get("ImageOS", "unavailable"), "image_version": os.environ.get("ImageVersion", "unavailable")}
    build = sys.argv[1:] == ["--build"]
    if sys.argv[1:] not in ([], ["--build"]):
        raise ValueError("unknown resource check mode")
    check(measured, build)
    for command in ("bash", "git", "curl", "flock", "setsid", "ss") + (("meteor", "node", "npm") if build else ()):
        if not shutil.which(command):
            raise ValueError("missing tool: " + command)
    target = ROOT / ".tools/testrigor-results"
    target.mkdir(parents=True, exist_ok=True)
    (target / ("resources-build.json" if build else "resources-start.json")).write_text(json.dumps(measured, indent=2) + "\n")
    print("Standard-runner resource preflight passed; not build or E2E proof.")


if __name__ == "__main__":
    main()
