"""Install pinned tools into a new job-owned prefix; no global installation/cache."""
import hashlib
import json
import os
import platform
import subprocess
import tarfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
SPEC = Path(__file__).with_suffix(".json")


def download(url, target):
    # Match Meteor's documented transport. Some archive hosts reject urllib's
    # client while accepting curl; integrity is always checked before extraction.
    with target.open("xb"):
        pass
    subprocess.run(["curl", "--fail", "--location", "--silent", "--show-error", "--retry", "2",
                    "--connect-timeout", "15", "--max-time", "180", "--output", str(target), url], check=True)


def verified_extract(archive, target, expected):
    with archive.open("rb") as source:
        actual = hashlib.file_digest(source, "sha256").hexdigest()
    if actual != expected:
        raise ValueError("tool archive checksum mismatch")
    target.mkdir(parents=True, exist_ok=True)
    with tarfile.open(archive) as bundle:
        bundle.extractall(target, filter="data")


def install(prefix, spec, fetch=download):
    if prefix.exists() or prefix.is_symlink():
        raise ValueError("toolchain prefix already exists; interrupted/reused installs are refused")
    prefix.mkdir(parents=True)
    marker = prefix / ".installing"
    marker.touch()
    downloads = prefix / "downloads"
    downloads.mkdir()
    for item in spec["archives"]:
        if Path(item["name"]).name != item["name"] or item["destination"] not in {".", "home"}:
            raise ValueError("unsafe bootstrap archive specification")
        archive = downloads / item["name"]
        fetch(item["url"], archive)
        verified_extract(archive, prefix / item["destination"], item["sha256"])
        archive.unlink()
    return marker


def main():
    if platform.system() != "Linux" or platform.machine() != "x86_64":
        raise ValueError("Ubuntu x64 toolchain required")
    spec = json.loads(SPEC.read_text())
    prefix = ROOT / ".tools/ci-toolchain"
    if prefix.resolve() != prefix.absolute():
        raise ValueError("toolchain prefix has a symlink parent")
    (ROOT / ".tools/tmp").mkdir(parents=True, exist_ok=True)
    marker = install(prefix, spec)
    source = prefix / ("node-v" + spec["source_node"] + "-linux-x64")
    cli = prefix / ("node-v" + spec["cli_node"] + "-linux-x64")
    meteor = prefix / "home/.meteor/meteor"
    env = dict(os.environ, HOME=str(prefix / "home"), TMPDIR=str(ROOT / ".tools/tmp"),
               npm_config_cache=str(ROOT / ".tools/npm-cache"),
               PATH=str(source / "bin") + ":" + str(meteor.parent) + ":" + os.environ["PATH"])
    for node, version in [(source / "bin/node", spec["source_node"]), (cli / "bin/node", spec["cli_node"])]:
        if subprocess.check_output([str(node), "--version"], env=env, text=True).strip() != "v" + version:
            raise ValueError("Node version mismatch")
    npm = [str(source / "bin/node"), str(source / "lib/node_modules/npm/bin/npm-cli.js")]
    if subprocess.check_output(npm + ["--version"], env=env, text=True).strip() != spec["source_npm"]:
        subprocess.run(npm + ["install", "--global", "--prefix", str(source), "npm@" + spec["source_npm"],
                             "--audit=false", "--fund=false"], env=env, check=True)
    if subprocess.check_output(npm + ["--version"], env=env, text=True).strip() != spec["source_npm"]:
        raise ValueError("npm version mismatch")
    if subprocess.check_output([str(meteor), "--version"], cwd=ROOT, env=env, text=True).strip() != "Meteor " + spec["meteor"]:
        raise ValueError("Meteor version mismatch")
    if subprocess.check_output([str(meteor), "node", "--version"], cwd=ROOT, env=env, text=True).strip() != "v" + spec["bundle_node"]:
        raise ValueError("bundle Node version mismatch")
    node_path = subprocess.check_output([str(meteor), "node", "-e", "process.stdout.write(process.execPath)"], cwd=ROOT, env=env, text=True).strip()
    mongod = Path(node_path).parent.parent / "mongodb/bin/mongod"
    if subprocess.check_output([str(mongod), "--version"], env=env, text=True).splitlines()[0] != "db version v" + spec["database"]:
        raise ValueError("bundled MongoDB version mismatch")
    ready = {"source_node": spec["source_node"], "cli_node": spec["cli_node"], "source_npm": spec["source_npm"],
             "meteor": spec["meteor"], "bundle_node": spec["bundle_node"], "database": spec["database"],
             "spec_sha256": hashlib.sha256(SPEC.read_bytes()).hexdigest()}
    with (prefix / ".ready.json").open("x") as output:
        json.dump(ready, output, indent=2)
        output.write("\n")
    marker.unlink()
    print("Pinned toolchain installed in job workspace; no global launcher or saved credentials.")


if __name__ == "__main__":
    main()
