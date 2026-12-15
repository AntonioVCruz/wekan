"""Offline integration fixtures for the documented workflow/installer/runner paths.

Run on Linux: python3 tests/e2e/ci/test_ci.py. No credentials or remote calls.
"""
import contextlib
import io
import hashlib
import json
import os
import subprocess
import tempfile
import tarfile
import textwrap
import time
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path
from unittest.mock import patch

import run as ci
import bootstrap
import resources
from suite_reader import SuiteReader


class Offline(unittest.TestCase):
    def setUp(self):
        scratch = ci.ROOT / ".tools/tmp"
        scratch.mkdir(parents=True, exist_ok=True)
        self.tmp = tempfile.TemporaryDirectory(prefix="wekan-ci-offline-", dir=scratch)
        self.addCleanup(self.tmp.cleanup)
        self.job = Path(self.tmp.name)
        self.p = ci.profile()
        self.m = {"suite": self.p["suite_id"], "source": "a" * 40, "branch": "main",
                  "directory": str(self.job), "started_ns": time.time_ns()}
        self.env = {"GITHUB_EVENT_NAME": "workflow_dispatch", "GITHUB_REF": "refs/heads/main",
                    "DEFAULT_BRANCH": "main", "GITHUB_REPOSITORY": "fixture/wekan", "CI_REPOSITORY": "fixture/wekan",
                    "CI_ENABLED": "true", "CI_REPOSITORY_PUBLIC": "true", "TESTRIGOR_API_KEY": "OFFLINE-NOT-A-CREDENTIAL",
                    "TESTRIGOR_SUITE_ID": self.p["suite_id"], "CI_OWNERSHIP": self.p["suite_id"] + ":exclusive-primary",
                    "CI_RETRY_PROFILE": "reruns=0;previous-click=false;chrome=1", "CI_TOKEN_TYPE": "PAT",
                    "GITHUB_RUN_ID": "123",
                    "GITHUB_SERVER_URL": "https://github.com"}

    def report(self, change=None):
        root = ET.Element("testsuite", tests="10", failures="0", errors="0", skipped="0")
        props = ET.SubElement(root, "properties")
        for k, v in {"testSuiteId": self.m["suite"], "branchName": self.m["branch"], "commit": self.m["source"],
                     "siteUrl": ci.TARGET, "taskId": "Run123"}.items():
            ET.SubElement(props, "properties", name=k, value=v)
        for n, case in enumerate(self.p["cases"]):
            # Filtered JUnit may lack case names: UUID reconciliation is mandatory.
            row = ET.SubElement(root, "testcase", name="Test Case UUID=", status="success")
            ET.SubElement(ET.SubElement(row, "properties"), "properties", name="testCaseUuid", value="case-" + str(n))
        if change:
            change(root)
        path = self.job / "raw-junit.xml"
        ET.ElementTree(root).write(path, encoding="utf-8")
        # Anchor this synthetic report to its manifest clock; WSL and NTFS can
        # disagree after host suspension. The stale fixture overrides this time.
        os.utime(path, ns=(self.m["started_ns"], self.m["started_ns"]))
        return path

    def reader(self, change=None):
        p, m = self.p, self.m

        class FakeReader:
            def call(self, name, **args):
                if name == "get_run":
                    return {"id": "Run123", "application_id": m["suite"], "branch_name": m["branch"],
                            "branch_commit": m["source"], "url": ci.TARGET, "status": "Finished"}
                if name == "list_run_test_cases":
                    rows = [{"name": case, "test_case_uuid": "case-" + str(n), "status": "Passed",
                             "executions": [{"flow_uuid": "flow-" + str(n), "status": "Passed"}]}
                            for n, case in enumerate(p["cases"])]
                    if change:
                        change(rows)
                    return {"task_id": "Run123", "total_elements": len(rows), "test_cases": rows}
                return {"task_id": "Run123", "test_case_uuid": args["testCaseUuid"], "flow_uuid": args["flowUuid"],
                        "steps": [{"status": "Passed"}]}
        return FakeReader()

    def execute(self, code=0, change=None, remote=None, stale=False, no_report=False, output=None):
        def cli(args, **kwargs):
            self.assertNotIn("--explicit-mutations", args)
            self.assertNotIn("--settings-path", args)
            self.assertNotIn("--token", args)
            self.assertEqual(kwargs["env"]["TESTRIGOR_API_KEY"], "OFFLINE-NOT-A-CREDENTIAL")
            self.assertNotIn("TR_BRANCH", kwargs["env"])
            if not no_report:
                report = self.report(change)
                if stale:
                    os.utime(report, ns=(1, 1))
            data = output if output is not None else "https://app.testrigor.com/test-suites/" + self.m["suite"] + "/runs/Run123"
            return subprocess.CompletedProcess(args, code, data.encode())
        self.env["TR_BRANCH"] = "stale-context"
        log = io.StringIO()
        with patch.object(ci.subprocess, "run", side_effect=cli), contextlib.redirect_stdout(log):
            code = ci.execute(Path("fixture-cli"), self.m, self.p, self.reader(remote), self.env)
        self.log = log.getvalue()
        return code

    def test_actual_workflow_gate(self):
        yaml = (ci.ROOT / ".github/workflows/e2e-tests.yml").read_text()
        start = yaml.index("          ready=false")
        end = yaml.index("\n\n  e2e:", start)
        shell = textwrap.dedent(yaml[start:end])
        for key, bad in ((None, None), ("GITHUB_EVENT_NAME", "pull_request"), ("GITHUB_REF", "refs/heads/untrusted"),
                         ("TESTRIGOR_API_KEY", ""), ("CI_ENABLED", ""), ("CI_REPOSITORY_PUBLIC", "false"), ("TESTRIGOR_SUITE_ID", "wrong-suite"),
                         ("CI_REPOSITORY", "other/fork"), ("CI_OWNERSHIP", "dev-a"),
                         ("CI_RETRY_PROFILE", "reruns=1"), ("CI_TOKEN_TYPE", "CI_TOKEN")):
            env = dict(os.environ, **self.env)
            if key:
                env[key] = bad
            dest = self.job / ("gate-" + str(key))
            env["GITHUB_OUTPUT"] = str(dest)
            completed = subprocess.run(["bash", "-euo", "pipefail", "-c", shell], env=env, capture_output=True, text=True)
            self.assertEqual(completed.returncode, 0, completed.stderr)
            self.assertEqual(dest.read_text().strip(), "ready=" + str(key is None).lower())
            self.assertNotIn("OFFLINE-NOT-A-CREDENTIAL", completed.stdout)
        self.assertTrue(ci.ready(self.env, self.p))
        self.assertNotIn("pull_request_target", yaml)
        self.assertNotIn("workflow_run:", yaml)
        self.assertIn("cancel-in-progress: false", yaml)
        self.assertNotIn("/opt/wekan-ci", yaml)
        self.assertNotIn("TESTRIGOR_RUNNER", yaml)
        self.assertNotIn("TESTRIGOR_CI_APPROVAL", yaml)
        self.assertNotIn("CI_APPROVAL", self.env)
        self.assertIn("runs-on: ubuntu-24.04", yaml)
        self.assertIn("--max-old-space-size=6144", yaml)

    def test_success_exact_scope_and_public_link(self):
        self.assertEqual(self.execute(), 0)
        self.assertIn("/public/" + self.p["suite_id"] + "/runs/Run123", self.log)
        self.assertTrue(json.loads((self.job / "result.json").read_text())["verified"])
        self.assertEqual(len(json.loads((self.job / "exact-results.json").read_text())), 10)
        self.assertFalse((self.job / "raw-junit.xml").exists())

    def test_failure_exit_and_link_survive(self):
        self.assertEqual(self.execute(code=7, change=lambda root: root.set("failures", "1")), 7)
        self.assertIn("/runs/Run123", self.log)
        self.assertEqual(json.loads((self.job / "cli-exit.json").read_text()), {"exit": 7})
        self.assertFalse(json.loads((self.job / "result.json").read_text())["verified"])

    def test_stale_report_rejected(self):
        self.assertEqual(self.execute(stale=True), 1)

    def test_wrong_suite_rejected(self):
        def wrong(root):
            root.find("properties")[0].set("value", "wrong-suite")
        self.assertEqual(self.execute(change=wrong), 1)

    def test_wrong_case_rejected(self):
        self.assertEqual(self.execute(remote=lambda rows: rows[0].update(name="unapproved-case")), 1)

    def test_duplicate_flow_rejected(self):
        self.assertEqual(self.execute(remote=lambda rows: rows[0]["executions"].append(rows[0]["executions"][0])), 1)

    def test_remote_retry_rejected(self):
        self.assertEqual(self.execute(remote=lambda rows: rows[0].update(retry_count=1)), 1)

    def test_skipped_report_rejected(self):
        self.assertEqual(self.execute(change=lambda root: ET.SubElement(root.find("testcase"), "skipped")), 1)

    def test_wrong_case_uuid_rejected(self):
        self.assertEqual(self.execute(change=lambda root: root.find("testcase/properties")[0].set("value", "wrong-case")), 1)

    def test_mismatched_run_id_rejected(self):
        self.assertEqual(self.execute(output="https://app.testrigor.com/test-suites/" + self.p["suite_id"] + "/runs/OtherRun"), 1)

    def test_no_run_logs_identity_unavailable(self):
        self.assertEqual(self.execute(code=9, no_report=True, output="OFFLINE-NOT-A-CREDENTIAL https://signed.invalid/?secret=x"), 9)
        self.assertIn("identity unavailable", self.log)
        for path in self.job.glob("*.json"):
            self.assertNotIn("OFFLINE-NOT-A-CREDENTIAL", path.read_text())
            self.assertNotIn("signed.invalid", path.read_text())

    def test_private_unknown_visibility_actions_link(self):
        self.p["visibility"] = "unknown"
        self.assertEqual(self.execute(), 0)
        self.assertIn("/actions/runs/123", self.log)
        self.assertNotIn("/public/", self.log)

    def test_profile_matches_reviewed_scope(self):
        ci.verify_inputs(self.p)
        self.p["inputs"]["extra-case.yaml"] = "invalid"
        with self.assertRaises(ValueError):
            ci.verify_inputs(self.p)

    def test_actual_installer_unsafe_reuse_and_interruption(self):
        revision = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ci.ROOT, text=True).strip()
        installer = ci.ROOT / "tests/e2e/install-wekan.sh"
        state = self.job / "state"
        state.mkdir()
        env = dict(os.environ, WEKAN_E2E_SOURCE=str(ci.ROOT), WEKAN_E2E_REVISION=revision,
                   WEKAN_E2E_STATE=str(state), WEKAN_E2E_HOST_OVERRIDE="localhost")
        (state / "unrelated.txt").write_text("preserve")
        result = subprocess.run(["bash", str(installer), "status"], env=env, capture_output=True, text=True)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("not empty", result.stderr)
        (state / "unrelated.txt").unlink()
        (state / ".fixture-root").write_text("wrong-checkout")
        result = subprocess.run(["bash", str(installer), "status"], env=env, capture_output=True, text=True)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("another source", result.stderr)
        (state / ".fixture-root").write_text(str(ci.ROOT) + "\n" + revision + "\nhost=localhost\napi=true\n")
        (state / "build-started").touch()
        result = subprocess.run(["bash", str(installer), "build"], env=env, capture_output=True, text=True)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("interrupted build", result.stderr)
        (state / ".fixture-root").unlink()
        (state / ".fixture-root").symlink_to(self.job / "outside-marker")
        result = subprocess.run(["bash", str(installer), "stop"], env=env, capture_output=True, text=True)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("symbolic link", result.stderr)

    def test_actual_cli_installer_interrupted_install(self):
        fake = self.job / "bin"
        fake.mkdir()
        for name, body in {"node": "echo v22.15.0", "npm": "exit 143"}.items():
            path = fake / name
            path.write_text("#!/bin/bash\n" + body + "\n")
            path.chmod(0o700)
        env = dict(os.environ, PATH=str(fake) + ":" + os.environ["PATH"])
        dest = self.job / "cli"
        script = ci.ROOT / "tests/e2e/ci/install-cli.sh"
        result = subprocess.run(["bash", str(script), str(dest)], env=env, capture_output=True, text=True)
        self.assertEqual(result.returncode, 143)
        self.assertTrue((dest / ".installing").exists())
        self.assertFalse((dest / ".ready").exists())
        repeat = subprocess.run(["bash", str(script), str(dest)], env=env, capture_output=True, text=True)
        self.assertNotEqual(repeat.returncode, 0)
        self.assertIn("must be new", repeat.stderr)

    def test_cli_installer_rejects_path_escape(self):
        result = subprocess.run(["bash", str(ci.ROOT / "tests/e2e/ci/install-cli.sh"),
                                 str(ci.ROOT / ".tools/tmp/../../outside-fixture")], capture_output=True, text=True)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("unsafe parent", result.stderr)

    def test_mcp_rejects_wrong_suite_and_mutation(self):
        reader = object.__new__(SuiteReader)
        reader.suite = self.p["suite_id"]
        reader.schemas = {}
        for name in ("create_test_case", "get_run"):
            with self.assertRaises(ValueError):
                reader.call(name, testSuiteId="wrong-suite")

    def archive(self, name="bin/fixture", kind=None):
        path = self.job / "fixture.tar.gz"
        with tarfile.open(path, "w:gz") as bundle:
            entry = tarfile.TarInfo(name)
            entry.size = 2
            if kind == "symlink":
                entry.type = tarfile.SYMTYPE
                entry.linkname = "../../outside-fixture"
                entry.size = 0
                bundle.addfile(entry)
            else:
                bundle.addfile(entry, io.BytesIO(b"ok"))
        return path, hashlib.sha256(path.read_bytes()).hexdigest()

    def test_bootstrap_verified_archive(self):
        archive, sha = self.archive()
        bootstrap.verified_extract(archive, self.job / "unpacked", sha)
        self.assertEqual((self.job / "unpacked/bin/fixture").read_bytes(), b"ok")

    def test_bootstrap_wrong_checksum(self):
        archive, sha = self.archive()
        with self.assertRaisesRegex(ValueError, "checksum"):
            bootstrap.verified_extract(archive, self.job / "unpacked", "0" * 64)
        self.assertFalse((self.job / "unpacked").exists())

    def test_bootstrap_archive_traversal(self):
        archive, sha = self.archive("../../outside-fixture")
        with self.assertRaises(tarfile.FilterError):
            bootstrap.verified_extract(archive, self.job / "unpacked", sha)
        self.assertFalse((self.job.parent / "outside-fixture").exists())

    def test_bootstrap_escaping_symlink(self):
        archive, sha = self.archive("escape", "symlink")
        with self.assertRaises(tarfile.FilterError):
            bootstrap.verified_extract(archive, self.job / "unpacked", sha)

    def test_bootstrap_interrupted_download_and_reuse(self):
        prefix = self.job / "tools"
        spec = {"archives": [{"name": "archive.tar.gz", "url": "offline", "destination": ".", "sha256": "0" * 64}]}
        def broken(url, target):
            target.write_bytes(b"partial")
            raise OSError("offline interruption")
        with self.assertRaises(OSError):
            bootstrap.install(prefix, spec, fetch=broken)
        self.assertTrue((prefix / ".installing").exists())
        self.assertFalse((prefix / ".ready.json").exists())
        with self.assertRaisesRegex(ValueError, "already exists"):
            bootstrap.install(prefix, spec, fetch=broken)

    def test_standard_runner_resource_admission(self):
        measured = {"os": "Linux", "arch": "x86_64", "ubuntu": "24.04", "python": "3.12.3",
                    "ram_bytes": 16 * resources.GIB, "cpus": 4, "free_disk_bytes": 14 * resources.GIB}
        resources.check(measured)
        for field, value in (("ram_bytes", 8 * resources.GIB), ("cpus", 2), ("free_disk_bytes", 11 * resources.GIB),
                             ("arch", "aarch64"), ("python", "3.11.0")):
            with self.subTest(field=field), self.assertRaises(ValueError):
                resources.check(dict(measured, **{field: value}))
        resources.check(dict(measured, free_disk_bytes=8 * resources.GIB), build=True)
        with self.assertRaises(ValueError):
            resources.check(dict(measured, free_disk_bytes=7 * resources.GIB), build=True)


if __name__ == "__main__":
    unittest.main(verbosity=2)
