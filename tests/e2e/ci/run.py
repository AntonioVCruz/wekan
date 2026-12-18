"""Opt-in, synchronous CI runner. No credential defaults or root synchronization."""
import hashlib
import json
import os
import re
import subprocess
import sys
import time
import xml.etree.ElementTree as ET
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
HERE = Path(__file__).resolve().parent
TARGET = "http://localhost:17300"
ID = re.compile(r"[A-Za-z0-9-]{1,100}\Z")


def require(ok, message):
    if not ok:
        raise ValueError(message)


def write(path, value):
    # Flush durable execution identity/exit before any evidence processing.
    with path.open("x", encoding="utf-8") as handle:
        json.dump(value, handle, indent=2)
        handle.write("\n")
        handle.flush()
        os.fsync(handle.fileno())


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def profile():
    return json.loads((HERE / "profile.json").read_text(encoding="utf-8"))


def verify_inputs(p):
    files = sorted((ROOT / "tests/e2e/test-cases").glob("*.yaml"))
    files += sorted((ROOT / "tests/e2e/rules").glob("*.txt"))
    files += [ROOT / "tests/e2e/fixtures/wekan-attachment-probe.txt"]
    actual = {str(x.relative_to(ROOT)).replace("\\", "/"): digest(x) for x in files}
    require(actual == p["inputs"], "case/rule/FILE content or scope differs from reviewed profile")


def trusted(env):
    return (env.get("GITHUB_EVENT_NAME") == "workflow_dispatch"
            and env.get("GITHUB_REF") == "refs/heads/" + env.get("DEFAULT_BRANCH", "")
            and bool(env.get("CI_REPOSITORY"))
            and env.get("GITHUB_REPOSITORY") == env.get("CI_REPOSITORY"))


def ready(env, p):
    return (trusted(env) and env.get("CI_ENABLED") == "true"
            and env.get("CI_REPOSITORY_PUBLIC") == "true"
            and bool(env.get("TESTRIGOR_API_KEY"))
            and env.get("TESTRIGOR_SUITE_ID") == p["suite_id"]
            and env.get("CI_OWNERSHIP") == p["suite_id"] + ":exclusive-primary"
            and env.get("CI_RETRY_PROFILE") == "reruns=0;previous-click=false;chrome=1"
            and env.get("CI_TOKEN_TYPE") == "PAT")


def metadata(report, manifest):
    # NTFS/WSL can round mtime below the wall-clock start. A fresh exclusive job
    # directory prevents report reuse; allow at most one second of rounding.
    require(report.is_file() and report.stat().st_mtime_ns + 1_000_000_000 >= manifest["started_ns"], "missing/stale JUnit")
    # Reject DTD/entity inputs before parsing, including crafted fixtures.
    raw = report.read_bytes()
    require(len(raw) < 4_000_000 and b"<!DOCTYPE" not in raw.upper() and b"<!ENTITY" not in raw.upper(), "unsafe JUnit")
    root = ET.fromstring(raw)
    suites = [root] if root.tag == "testsuite" else root.findall("testsuite")
    require(len(suites) == 1, "unexpected JUnit suite count")
    suite = suites[0]
    props = {x.get("name"): x.get("value") for x in suite.findall("properties/*")}
    expected = {"testSuiteId": manifest["suite"], "branchName": manifest["branch"],
                "commit": manifest["source"], "siteUrl": TARGET}
    require(all(props.get(k) == v for k, v in expected.items()), "JUnit scope identity mismatch")
    task = props.get("taskId", "")
    require(ID.fullmatch(task), "exact run identity unavailable")
    return task, suite


def validate_report(suite, expected_ids, count):
    rows = suite.findall("testcase")
    require(int(suite.get("tests", "-1")) == len(rows) == count, "JUnit execution count mismatch")
    require(all(int(suite.get(k, "0")) == 0 for k in ("failures", "errors", "skipped")), "failing JUnit totals")
    require(all(not any(row.find(k) is not None for k in ("failure", "error", "skipped"))
                and row.get("status", "").lower() in {"success", "passed"} for row in rows), "non-passing JUnit case")
    ids = [x.get("value") for row in rows for x in row.findall("properties/*") if x.get("name") == "testCaseUuid"]
    require(len(ids) == count and len(set(ids)) == count and set(ids) == set(expected_ids), "wrong/missing/duplicate JUnit case IDs")


def validate_remote(reader, task, m, p, suite):
    summary = reader.call("get_run", testSuiteId=m["suite"], taskId=task)
    require(summary.get("id") == task and summary.get("application_id") == m["suite"]
            and summary.get("branch_name") == m["branch"] and summary.get("branch_commit") == m["source"]
            and summary.get("url", "").rstrip("/") == TARGET, "remote run identity mismatch")
    response = reader.call("list_run_test_cases", testSuiteId=m["suite"], taskId=task, page=0, pageSize=100)
    rows = response["test_cases"]
    require(response["task_id"] == task and response["total_elements"] == len(rows) == len(p["cases"])
            and {x["name"] for x in rows} == set(p["cases"]), "remote case scope/multiplicity mismatch")
    require(summary.get("status") == "Finished", "remote run not finished")
    evidence = []
    for row in rows:
        flows = row["executions"]
        require(row["status"] == "Passed" and row.get("retry_count", row.get("retries", 0)) in (0, None)
                and len(flows) == 1 and flows[0]["status"] == "Passed", "remote failure/retry/multiplicity")
        flow = flows[0]["flow_uuid"]
        details = reader.call("get_execution_details", testSuiteId=m["suite"], taskId=task,
                              testCaseUuid=row["test_case_uuid"], flowUuid=flow, includeScreenshots=False)
        require(details.get("task_id") == task and details.get("test_case_uuid") == row["test_case_uuid"]
                and details.get("flow_uuid") == flow and details.get("steps"), "remote flow identity missing")
        require(not any(str(x.get("status", "")).lower() in {"warning", "failed", "error"}
                        or x.get("errors") for x in details["steps"]), "remote step warning/error")
        evidence.append({"case": row["name"], "case_id": row["test_case_uuid"], "flow_id": flow, "status": "Passed"})
    validate_report(suite, [x["case_id"] for x in evidence], len(p["cases"]))
    return evidence


def log_run(task, p, env):
    actions = env.get("GITHUB_SERVER_URL", "https://github.com") + "/" + env.get("GITHUB_REPOSITORY", "unknown") + "/actions/runs/" + env.get("GITHUB_RUN_ID", "unknown")
    if task and p.get("visibility") == "public" and p.get("public_url_validated") is True:
        print("testRigor run: https://app.testrigor.com/public/" + p["suite_id"] + "/runs/" + task, flush=True)
    else:
        print("GitHub Actions run: " + actions, flush=True)
        if not task:
            print("No testRigor run started, or exact run identity unavailable.", flush=True)
        else:
            print("testRigor suite private/unknown or public URL not validated; see authorized evidence.", flush=True)


def invocation(cli, m):
    return [str(cli), "test-suite", "run", m["suite"], "--localhost", "--url", TARGET,
            "--test-cases-path", "tests/e2e/test-cases/*.yaml", "--rules-path", "tests/e2e/rules/*.txt",
            "--labels", "wekan-phase4-primary", "--branch", m["branch"], "--commit", m["source"],
            "--junit-report-save-path", str(Path(m["directory"]) / "raw-junit.xml")]


def execute(cli, m, p, reader, env):
    job = Path(m["directory"])
    child_env = dict(env)
    child_env.pop("TR_BRANCH", None)
    child_env.pop("TR_COMMIT", None)
    # Isolate credentials and caches; no fallback to a pre-existing CLI profile.
    child_env["TESTRIGOR_CLI_HOME"] = str(job / "cli-home")
    child_env["TMPDIR"] = str(job / "tmp")
    (job / "tmp").mkdir()
    (job / "cli-home").mkdir()
    output = ""
    task = None
    code = None
    problem = None
    try:
        completed = subprocess.run(invocation(cli, m), cwd=ROOT, env=child_env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        code = completed.returncode
        write(job / "cli-exit.json", {"exit": code})
        output = completed.stdout.decode(errors="replace")
        # Do not retain arbitrary service output, signed URLs, or raw reports.
        links = set(re.findall(r"https://app\.testrigor\.com/(?:test-suites|suites)/([A-Za-z0-9-]+)/runs/([A-Za-z0-9-]+)", output))
        candidates = {run for sid, run in links if sid == m["suite"]}
        require(not any(sid != m["suite"] for sid, run in links) and len(candidates) <= 1, "CLI run identity conflict")
        task = next(iter(candidates), None)
        if task:
            write(job / "run-identity.json", {"suite": m["suite"], "run_id": task, "source": "CLI"})
        reported, suite = metadata(job / "raw-junit.xml", m)
        require(not task or task == reported, "CLI/JUnit run identity conflict")
        task = reported
        if not (job / "run-identity.json").exists():
            write(job / "run-identity.json", {"suite": m["suite"], "run_id": task, "source": "JUnit"})
        evidence = validate_remote(reader, task, m, p, suite)
        write(job / "exact-results.json", evidence)
        # Reconstruct minimal JUnit without arbitrary messages/properties.
        safe = ET.Element("testsuite", tests=str(len(evidence)), failures="0", errors="0", skipped="0")
        for row in evidence:
            ET.SubElement(safe, "testcase", name=row["case"], classname="wekan.testrigor")
        ET.ElementTree(safe).write(job / "junit.xml", encoding="utf-8", xml_declaration=True)
    except Exception:
        # Error text from remote APIs may contain protected values. Keep a fixed diagnostic.
        problem = "Execution/report verification failed; inspect authorized testRigor run."
    finally:
        log_run(task, p, env)
        write(job / "result.json", {"cli_exit": code, "run_id": task, "verified": not problem and code == 0, "problem": problem})
        if not (job / "junit.xml").exists():
            safe = ET.Element("testsuite", tests="1", failures="0", errors="1", skipped="0")
            row = ET.SubElement(safe, "testcase", name="exact-evidence-verification", classname="wekan.testrigor")
            ET.SubElement(row, "error", message="Exact E2E verification unavailable; see result.json and authorized run.")
            ET.ElementTree(safe).write(job / "junit.xml", encoding="utf-8", xml_declaration=True)
        (job / "raw-junit.xml").unlink(missing_ok=True)
    # Preserve a real nonzero CLI status through collection/link logging.
    return code if code not in (0, None) else (1 if problem else 0)


def run():
    p = profile()
    require(ready(os.environ, p), "untrusted ref or missing/incorrect approved configuration")
    verify_inputs(p)
    require(subprocess.check_output(["node", "--version"], text=True).strip() == "v22.15.0", "wrong CLI runtime")
    cli = ROOT / ".tools/testrigor-cli/node_modules/.bin/testrigor"
    require((cli.parents[2] / ".ready").is_file() and not (cli.parents[2] / ".installing").exists(), "incomplete CLI installation")
    require("/3.0.0 " in subprocess.check_output([str(cli), "--version"], text=True), "wrong CLI version")
    source = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip()
    require(source == os.environ["GITHUB_SHA"], "checkout does not match candidate")
    tooling = ROOT / ".tools/ci-toolchain"
    require(not (tooling / ".installing").exists(), "interrupted toolchain installation")
    ready_tools = json.loads((tooling / ".ready.json").read_text())
    require(ready_tools.get("spec_sha256") == digest(HERE / "bootstrap.json")
            == p["ci_execution_profile"]["bootstrap_spec_sha256"], "toolchain bootstrap identity mismatch")
    from suite_reader import SuiteReader
    reader = SuiteReader(os.environ["TESTRIGOR_API_KEY"], p["suite_id"])
    saved = reader.call("list_test_cases", testSuiteId=p["suite_id"], page=0, pageSize=100)
    require(saved["total_elements"] == len(saved["test_cases"]) == len(p["cases"])
            and {x["description"] for x in saved["test_cases"]} == set(p["cases"])
            and all(x.get("disabled") is False for x in saved["test_cases"]), "saved suite scope differs; no run started")
    variables = reader.call("list_global_variables", testSuiteId=p["suite_id"], page=0, pageSize=100)
    require(variables["total_elements"] == len(variables["global_variables"])
            and any(x.get("key") == "wekan-e2e-attachment-fixture" and str(x.get("type", "")).upper() == "FILE"
                    for x in variables["global_variables"]), "approved FILE metadata unavailable")
    provenance = (ROOT / ".tools/ci-fixture/provenance").read_text()
    require("source=" + source + "\n" in provenance and "framework=METEOR@3.6.2\n" in provenance
            and "database=db version v8.0.29\n" in provenance and "bundle_node=v26.13.1\n" in provenance, "fixture build profile differs")
    # Cross-client ownership must already have been coordinated; this detects an active run,
    # but cannot make the remote preflight and subsequent launch atomic.
    for status in ("New", "In progress"):
        state = reader.call("list_runs", testSuiteId=p["suite_id"], page=0, pageSize=100, status=status)
        require(state["total_elements"] == 0 and not state["runs"], "suite busy; never cancel another run")
    key = os.environ["GITHUB_RUN_ID"] + "-" + os.environ["GITHUB_RUN_ATTEMPT"]
    require(re.fullmatch(r"[0-9]+-[0-9]+", key), "unsafe job identity")
    job = ROOT / ".tools/testrigor-results" / key
    job.mkdir(parents=True, exist_ok=False)
    m = {"suite": p["suite_id"], "source": source, "harness": source,
         "branch": os.environ["GITHUB_REF_NAME"], "started_ns": time.time_ns(),
         "directory": str(job), "profile_sha256": digest(HERE / "profile.json"),
         "inputs": p["inputs"], "scope": {x: 1 for x in p["cases"]},
         "cli": "3.0.0", "cli_node": "22.15.0",
         "dispatch": {"event": os.environ["GITHUB_EVENT_NAME"], "environment": "testrigor-ci",
                      "actions_run_id": os.environ["GITHUB_RUN_ID"], "attempt": os.environ["GITHUB_RUN_ATTEMPT"]},
         "fixture_provenance_sha256": digest(ROOT / ".tools/ci-fixture/provenance"),
         "bootstrap_spec_sha256": digest(HERE / "bootstrap.json"),
         "runner_resources": json.loads((ROOT / ".tools/testrigor-results/resources-start.json").read_text()),
         "retry_evidence": "Operator attestation: " + os.environ["CI_RETRY_PROFILE"]}
    write(job / "manifest.json", m)
    return execute(cli, m, p, reader, os.environ)


if __name__ == "__main__":
    try:
        if sys.argv[1:] == ["gate"]:
            ok = ready(os.environ, profile())
            print("ready=" + str(ok).lower())
            if not ok:
                print("E2E skipped: untrusted ref or missing approved configuration. No E2E proof.")
        else:
            sys.exit(run())
    except Exception:
        print("CI preflight failed; no testRigor run started or identity unavailable.", file=sys.stderr)
        log_run(None, profile(), os.environ)
        sys.exit(1)
