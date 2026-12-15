# Local WeKan browser E2E fixture

Use a dedicated Linux checkout for the source build. Install the Node and npm
versions in its `Dockerfile` and the Meteor release in `.meteor/release`. The
installer requires Bash, Git, curl, flock, setsid and ss. It uses Meteor's bundled Node
and MongoDB for the running fixture. See the
[repository build guide](../../docs/DeveloperDocs/Build-and-Create-Pull-Request.md)
for workstation setup.

```bash
export WEKAN_E2E_SOURCE=/absolute/path/to/dedicated/wekan
export WEKAN_E2E_REVISION='FULL_SOURCE_COMMIT_SHA'
export TOOL_NODE_FLAGS=--max-old-space-size=4096
export NODE_OPTIONS=--max-old-space-size=6144
bash tests/e2e/install-wekan.sh build
bash tests/e2e/install-wekan.sh install primary
bash tests/e2e/install-wekan.sh status primary
```

Build compiles the selected source into `.build/bundle` and records the revision,
toolchain, and entry manifest fingerprints in
`$WEKAN_E2E_SOURCE/.tools/wekan-e2e`. Use a distinct state directory for each
source checkout or revision. To relocate state, set `WEKAN_E2E_STATE` to a new
absolute directory dedicated to this checkout. The root Dockerfile packages a
published ZIP. For a separate release comparison, provision a pinned published
image and its own state independently of this source fixture.

| Lane | Browser origin | Local MongoDB port | Synthetic username |
| --- | --- | ---: | --- |
| `primary` | `http://wekan-primary.localhost:17300` | 27300 | `phase2-primary` |
| `dev-a` | `http://wekan-dev-a.localhost:17301` | 27301 | `phase2-dev-a` |
| `dev-b` | `http://wekan-dev-b.localhost:17302` | 27302 | `phase2-dev-b` |

Each service binds to IPv4 loopback. The browser must resolve its
`.localhost` hostname to loopback and reach the same local listener. Use a
fresh browser context, register through `/sign-up` as the first user using the
lane's synthetic username, matching `@example.invalid` address and a
fixture-only password, and keep that password in the test session. The first
user is an administrator. The installer supplies no mail or external auth
configuration. The lane gets its own database process, data, writable files,
home, cache and temporary directory. Distinct hostnames also scope host-only
session cookies.

Use `install` again to reuse the current data and processes, `restart` to
restart both current processes, `logs` to show their current log tails and
`stop` to stop just that lane. `reset` shuts down the lane and moves its
current run into a sibling `retired-*` directory before starting a fresh
database and writable state. It preserves old fixture data and logs in that
local directory, which you can remove after verifying the exact retired path.
Register the first user again in a fresh browser context after reset.

`status` checks process ownership, a MongoDB ping, the sign-in HTTP response,
and the SockJS discovery endpoint. Browser rendering and remote reachability
require separate checks.

## Optional testRigor CI

The [manual workflow](../../.github/workflows/e2e-tests.yml) is a fork-first proposal.
The repository's native browser tests retain their ownership. No schedule, push,
PR trigger, required branch check, or routine root synchronization is added.
Configuration and hosted execution require separate approval.
A green gate with E2E skipped establishes no browser result.

The selected profile is ten YAML journeys and eight text rules, recorded by exact
file hashes in [ci/profile.json](ci/profile.json). It targets the public primary
suite `DtLMeE4EfcYiRzjzs`; neither development suite is a CI lane. Do not substitute
another suite without reviewing its ownership, baseline, synthetic FILE, visibility,
retry settings and profile. The primary must be reserved exclusively during CI
ownership. Local/manual/other-repository clients must coordinate with its owner.
The repository concurrency group is suite-specific, with cancellation disabled;
GitHub can still replace pending jobs. It is not a global lock or a promise that
every dispatch will run. The remote active-run check is deliberately fail-closed
but cannot eliminate races between independent clients.

This profile builds the checked-out source with Node 26.15.0, npm 12.2.3 and Meteor
3.6.2, using the repository lockfile. Meteor supplies Node 26.13.1 and MongoDB
8.0.29 for the fixture. It enables `WITH_API=true`, starts a fresh
isolated primary database and serves `http://localhost:17300`. Use
`WEKAN_E2E_HOST_OVERRIDE=localhost` with a new state directory. Changing this value
on existing state is refused. The CLI 3.0.0 runs with Node 22.15.0 and its localhost
tunnel. The [verified GitHub execution](https://github.com/AntonioVCruz/wekan/actions/runs/49540152782)
built source `1da783d400d9035d0d0ad6d33266cf16249fca1f` and exercised this Linux
tunnel profile: [all ten cases passed](https://app.testrigor.com/public/DtLMeE4EfcYiRzjzs/runs/TAvsYvL5CtTcLxYoo),
with CLI exit 0 and zero JUnit failures, errors or skips. Exact remote case/flow
identities and fixture shutdown were checked. This is one hosted compatibility
execution. A successful local HTTP probe alone does not prove cloud reachability.

The workflow uses GitHub's standard `ubuntu-24.04` x64 runner for a **public fork**.
No separately provisioned runner, self-hosted agent, VM deployment or
`TESTRIGOR_RUNNER` variable is needed. GitHub documents four CPUs, 16 GB RAM and
14 GB SSD for this public-repository runner; the smaller private-repository profile
is outside this configuration. See [GitHub runner specifications](https://docs.github.com/en/actions/reference/runners/github-hosted-runners).

Admission requires at least 14 GiB RAM, four CPUs and 12 GiB free disk before
installation, then 8 GiB free before building. The tool heap is capped at 4 GiB and
the application/build-child heap at 6 GiB. A local fresh-source build completed
under a 14 GiB/no-swap/four-CPU-quota scope using these flags; it used cached
toolchain/npm downloads. This is resource-feasibility evidence, not hosted proof
or a guarantee that every future dependency graph fits. The linked hosted execution
also verified the cold runner toolchain, source build and cloud tunnel profile.

[ci/bootstrap.py](ci/bootstrap.py) installs both exact Node versions and the
official versioned Meteor bootstrap into `.tools/ci-toolchain`, verifies each
archive against [ci/bootstrap.json](ci/bootstrap.json), and verifies npm 12.2.3 and
Meteor 3.6.2 before declaring the installation ready. Node digests come from the
versioned official SHASUMS256; the Meteor digest was computed from the exact
official bootstrap archive. The script uses the archive selected by Meteor's
official shell installer, avoiding a global launcher or modifying an existing
Meteor home. Ubuntu Python 3.12.3, Bash, Git, curl, util-linux, iproute2 and CA
certificates come from the runner image; the workflow installs libatomic1 through
the repository's apt helper. It records the actual image version and resources. Download/extraction
failure leaves an incomplete marker and reuse is refused. No cross-run toolchain
cache or artifacts from another workflow are trusted. GitHub disposes of the VM
after the job, including cancellation; normal cleanup also stops this fixture and
removes its credential/tunnel configuration.

After explicit activation approval, configure an environment named `testrigor-ci`
with deployment limited to the repository default branch. Use it in both jobs.
For shared maintainer ownership, add required reviewers. Configure these repository variables:

| Variable | Value |
| --- | --- |
| `TESTRIGOR_CI_ENABLED` | `true` only after approval; absent skips |
| `TESTRIGOR_CI_REPOSITORY` | exact approved `owner/repository` |
| `TESTRIGOR_SUITE_ID` | `DtLMeE4EfcYiRzjzs` |
| `TESTRIGOR_CI_OWNERSHIP` | `DtLMeE4EfcYiRzjzs:exclusive-primary` |
| `TESTRIGOR_RETRY_PROFILE` | `reruns=0;previous-click=false;chrome=1` |
| `TESTRIGOR_CI_TOKEN_TYPE` | `PAT` |

Neither `TESTRIGOR_RUNNER` nor `TESTRIGOR_CI_APPROVAL` is required. Hosted-run
authorization is recorded separately; use the manual dispatch and protected
`testrigor-ci` environment access controls rather than a custom approval variable.

Store the designated testRigor PAT only as environment secret `TESTRIGOR_CI_TOKEN`.
The workflow maps it to `TESTRIGOR_API_KEY`; no token is passed in process arguments.
Exact remote reconciliation uses read-only MCP and therefore requires a PAT: a
suite-only CI token is unsupported by this collector and must not be relabelled PAT.
Use the narrowest available account access for this suite, a recorded expiry and a
named token holder. Do not copy a workstation token into the contribution. A
missing token, variable, ownership grant or untrusted ref skips before checkout
and before starting the E2E job. A private repository also skips this public-runner
profile. No PR code, cross-workflow artifacts or
caller-supplied deployment URL reaches the secret-bearing job. Protect default-branch
writes and workflow/helper reviews as well as the environment; a trusted default
branch executes source dependencies before receiving the credential.

Before dispatch, the suite owner must freshly verify zero failed-test reruns,
disabled previous-click retries, desktop Chrome with one node, no active run,
and the existing synthetic FILE `wekan-e2e-attachment-fixture`. Its local source is
`fixtures/wekan-attachment-probe.txt`, SHA-256
`41b6e76f9463873795f9ea29d9534f1821dc6e6210bfa9386f0a2b39ff468d43`.
This workflow does not upload or change that FILE or suite settings. API access
does not expose all general settings, so the variable is a dated operator
attestation, not an API-verified setting. Visible per-case retries and warning/error
steps also cause verification failure. Current operator confirmations and the
first logged-out public-link validation are recorded privately; they do not grant
permission for a hosted run. A new public suite needs its own first-use validation.

For the first hosted run, obtain approval for one serial full ten-case branch
execution with possible ordinary case/rule persistence, pinned source/harness
candidate and standard Ubuntu runner profile, primary ownership and synthetic data. Use manual
dispatch on the protected default branch after a human publishes the reviewed
candidate. It is advisory by adoption: do not add it to required checks. An enabled
job reports real failures and has a 90-minute ceiling. Never add
`--explicit-mutations` to ordinary CI. If a job is interrupted, disable further
dispatch and reconcile the exact remote run and ownership; GitHub destroys the VM.
Do not automatically cancel a remote run or spend another grant.

Local offline verification, from the repository root on Linux:

```bash
mkdir -p .tools/tmp
export TMPDIR="$PWD/.tools/tmp" PYTHONDONTWRITEBYTECODE=1
python3 tests/e2e/ci/test_ci.py
bash -n tests/e2e/install-wekan.sh
bash -n tests/e2e/ci/install-cli.sh
node tests/run-node-suites.cjs meteor3BuildMenu playwrightBaseUrlMatchesRootUrl playwrightReachableServer playwrightSingleSpec
```

For an isolated Linux rehearsal of the documented job-local tool installation,
use a dedicated clean source checkout and the system prerequisites above:

```bash
/usr/bin/python3 tests/e2e/ci/resources.py
/usr/bin/python3 tests/e2e/ci/bootstrap.py
export WEKAN_CI_TOOLCHAIN="$PWD/.tools/ci-toolchain"
export WEKAN_E2E_SOURCE="$PWD"
export WEKAN_E2E_REVISION="$(git rev-parse HEAD)"
export WEKAN_E2E_STATE="$PWD/.tools/ci-fixture"
export WEKAN_E2E_HOST_OVERRIDE=localhost
export PATH="$WEKAN_CI_TOOLCHAIN/node-v26.15.0-linux-x64/bin:$WEKAN_CI_TOOLCHAIN/home/.meteor:$PATH"
# In a subshell so the caller's HOME is preserved:
(
  export HOME="$WEKAN_CI_TOOLCHAIN/home"
  export TOOL_NODE_FLAGS=--max-old-space-size=4096
  export NODE_OPTIONS=--max-old-space-size=6144
  /usr/bin/python3 tests/e2e/ci/resources.py --build
  bash tests/e2e/install-wekan.sh build
  bash tests/e2e/install-wekan.sh install primary
  bash tests/e2e/install-wekan.sh status primary
)
export PATH="$WEKAN_CI_TOOLCHAIN/node-v22.15.0-linux-x64/bin:$PATH"
bash tests/e2e/ci/install-cli.sh "$PWD/.tools/testrigor-cli"
/usr/bin/python3 tests/e2e/ci/run.py gate  # readiness only; no execution
# Only within an explicit run grant and CI-equivalent environment:
/usr/bin/python3 tests/e2e/ci/run.py
/usr/bin/python3 tests/e2e/ci/cleanup.py
```

The runner writes an exclusive run directory and manifest before launch, capturing
source/harness SHA, profile, bootstrap and input hashes, case multiplicity, Actions
run identity and protected environment name.
It writes the actual numeric CLI exit before parsing. CLI/JUnit exact run metadata,
fresh matching JUnit UUIDs and the exact remote case/flow results must agree. A
zero exit without verified evidence fails. A real nonzero exit is preserved even
if report collection fails. A minimal sanitized JUnit, identity, exit and result
are uploaded for three days. An evidence-verification failure produces a diagnostic
JUnit error, not a fabricated ten-case report. Raw CLI output, raw JUnit, remote
step payloads, screenshots and data are excluded. Service logs are local process
logs in this deployment; only bounded category counts are uploaded, avoiding
arbitrary log messages, credentials or signed URLs. There are no container logs
for this source-bundle profile.

Confirmed public exact runs print a credential-free `/public/<suite>/runs/<run>`
URL on success and failure. Private/unknown visibility prints the Actions URL;
absent run identity is logged explicitly. No latest-run link is accepted.

The operator owns suite access, token rotation, dispatch approval, triage and
removal until maintainers explicitly accept ownership. On failure, inspect the
exact run and redacted identity artifacts before retrying. Rotate the token by
revoking the old one and replacing only the environment secret with a newly
approved credential; recheck read access and expiry. To remove the integration,
unset the enable variable, reconcile any active run, revoke the credential and
remove the workflow. Keep historical evidence. No upstream maintainer account,
paid runner, self-hosted runner registration or service ownership is assumed.
