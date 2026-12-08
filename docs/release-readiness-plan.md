# Release Readiness Plan

**Status:** HOLD — release candidate not approved  
**Last reviewed:** 2026-12-08  
**Tracked branch:** `feat/runtime-refresh-api`  
**Pull request:** [#17](https://github.com/That-Tech-Geek/valuation-api/pull/17)  
**Rule:** This plan does not authorize merging, tagging, publishing, deployment, secret changes, or production changes.

This document separates implementation from verification. A feature is not considered complete merely because code or a test exists. Every gate must pass on the exact candidate commit.

## 1. Current evidence and baseline

### Verified on `main` at `816bdaa819ba6e99c3f36bd89340ed7682df8fed`

Latest scheduled run inspected: [CI #141](https://github.com/That-Tech-Geek/valuation-api/actions/runs/48069073560), 2026-12-08.

- Rust formatting: passed.
- Rust unit/integration tests: passed (3 unit + 1 integration in the workflow log).
- Clippy with warnings denied: passed.
- Release binary build and <15 MiB size gate: passed.
- Rust dependency audit: passed.
- Python dependency audit: passed.
- Maturin Linux CPython 3.11 wheel build: passed.
- Installed-wheel Python tests: 8 passed.
- Deterministic 1,000-row Parquet fixture: generated.
- Live Axum HTTP benchmark: passed.
- Measured: startup 27.877 ms; single p95 0.318 ms; 1,000-row JSON batch p95 2.441 ms; peak RSS 22.398 MiB.
- CI thresholds: startup 2,000 ms; single p95 5 ms; batch p95 200 ms; RSS 250 MiB.
- Benchmark artifact: [run #141 artifact](https://github.com/That-Tech-Geek/valuation-api/actions/runs/48069073560/artifacts/16172830342).

These are measurements of the main commit only. They are not evidence for PR #17's feature head.

### Feature branch facts

At review time PR #17 points to `9b9abdf3a828deb46f4aed2cc79d3e778ec0b04b`. GitHub compare reports 23 commits ahead and 3 behind main, with a diverged history. No pull-request workflow run was returned for that exact head SHA. The feature branch's NWC, cash-bridge, DCF snapshot, reload and container changes therefore remain unverified by current-head CI.

The feature branch includes:
- Two-period operating NWC derivation; missing balance-sheet components are rejected rather than zero-filled.
- Cash plus short-term investments are used in the cash bridge.
- A hand-calculated DCF reference snapshot.
- Container runtime, readiness, metadata and authenticated reload implementation.
- Parquet/store validation and structured/legacy manifest compatibility.

## 2. Release gates

Status values: **Implemented** = code exists; **Tested** = automated test exists and has passed on candidate SHA; **Benchmarked** = reproducible measurement exists on candidate SHA; **Planned** = not yet implemented. A test written but not run on the candidate is **Implemented / verification pending**, not Tested.

| Gate | Current assessment | Acceptance evidence |
|---|---|---|
| Rust fmt, tests, Clippy | Main tested; PR head pending | All green on exact candidate SHA |
| Release binary and size | Main tested; PR head pending | Reproducible build; binary <15 MiB |
| Python extension and wheel | Main Linux CPython 3.11 tested; PR head pending | Wheel installs in clean env; package tests pass |
| Full wheel matrix and sdist | Planned / not verified | Supported OS/Python matrix plus sdist build and install test |
| Rust/Python dependency audits | Main passed; PR head pending | cargo audit and pip-audit on candidate |
| DCF golden snapshot | Hand-calculated; feature test exists, candidate CI pending | Exact assertions pass on candidate |
| DCF domain/edge validation | Incomplete | Reject non-finite inputs, invalid tax/share/price/debt, invalid discount denominator and terminal growth >= WACC; tests in Rust and Python |
| NWC derivation | Implemented; feature tests exist, candidate CI pending | Two annual periods; consistent operating current asset/liability definitions; no silent zero defaults |
| Provider statement mapping | Incomplete | Fixture evidence for each supported provider label; ambiguous/missing labels dropped with explicit reason |
| API single/batch parity | Incomplete | Same ticker produces numerically equivalent JSON and Arrow results through single and batch endpoints |
| API HTTP error cases | Incomplete | Unknown ticker, invalid format, malformed data, overload and disabled/unauthorized reload tested |
| Snapshot reload rollback | Implemented by inspection; fault-injection test pending | Invalid candidate snapshot leaves old in-memory snapshot and metadata unchanged |
| Parquet/store loading | Implemented; limited fixture tests | Schema, null, NaN/Inf, duplicate normalized ticker, manifest mismatch and truncated-file tests |
| On-disk atomic ingestion | Not release-ready | Immutable generation directory, checksums, fsync files and directory, atomically replace one active-generation pointer; crash/fault-injection recovery tests |
| 1,000-company batch latency | Main benchmarked; PR head unbenchmarked | Exact candidate p95 <=10,000 ms; retain stricter CI gate <=200 ms |
| Process RSS | Main benchmarked; PR head unbenchmarked | Exact candidate peak RSS <=250 MiB |
| Scalar/SIMD claims | Scalar implemented and measured on main; SIMD not implemented | Do not claim SIMD unless explicit vectorized implementation and reproducible scalar-vs-SIMD benchmark are added |
| Container build | Historical feature workflow design; latest main run did not run Docker | Docker build and non-root runtime smoke test on candidate |
| Release eligibility | Blocked | Trusted base workflow accepts intentional container/docs files and enforces coordinated version increase |
| Human review | Pending | Maintainer review/approval on exact final candidate SHA |
| Hosting/production readiness | Not established | Separately selected container host, ingress, TLS, rate limiting, monitoring, licensed data source and operational runbook |

## 3. Required engineering work

### P0 — financial correctness

1. Add an explicit DCF input-validation boundary. The current kernel clamps terminal growth when it is greater than or equal to WACC and floors the spread at 0.0001. This can turn an invalid Gordon-growth assumption into a plausible-looking value. Prefer a typed validation error or explicit invalid-input result; do not silently manufacture a valid-looking valuation.
2. Validate every required input for finiteness and economic domain before arithmetic. Define and document the accepted domain for tax, shares, price, debt, rates, beta and growth.
3. Add Rust unit tests and Python binding tests for each invalid-input class, including NaN and infinities.
4. Expand DCF golden tests to cover explicit forecast PV, terminal value PV, enterprise-to-equity bridge and per-share value independently.
5. Confirm NWC provider labels against actual supported issuer statements. Do not infer missing operating current liabilities or current debt as zero.
6. Validate period alignment: latest and prior balance-sheet columns must be distinct annual periods, sorted by date, with a documented policy for fiscal-year changes and stale statements.

### P0 — snapshot durability

1. Stop publishing Parquet and manifest as two independently replaced files.
2. Write each snapshot into a new immutable generation directory, including Parquet, manifest and checksum.
3. Flush and fsync each file; fsync the generation directory.
4. Validate schema, checksum, row count, ticker uniqueness and required data before activation.
5. Atomically replace a small active-generation pointer file; fsync its parent directory.
6. On startup/reload, resolve only a complete generation and verify its checksum.
7. Add fault-injection tests at every write/rename/fsync boundary. Recovery must select either the old complete generation or the new complete generation, never a mixed pair.
8. Add an API reload integration test proving a failed reload preserves the old snapshot and a successful reload changes rows and metadata together.

### P1 — API and benchmark correctness

1. Add test-only router/service integration tests without binding a public port.
2. Assert numerical parity for the same fixture ticker across Rust core, Python binding, single HTTP JSON, batch HTTP JSON and Arrow IPC.
3. Assert response cardinality and deterministic ordering for batch results.
4. Assert malformed format, missing ticker, disabled admin, bad token, short token, invalid snapshot and overload status codes.
5. Make benchmark port configurable rather than hard-coded to 8080; use an isolated temporary data directory and guaranteed process cleanup.
6. Benchmark must verify numerical response values against a known fixture oracle, not only row count and HTTP success.
7. Record runner OS/architecture, Rust/Python versions, fixture checksum, commit SHA, sample count, warm-up count, p50/p95/p99 and RSS methodology.
8. Keep the existing CI p95 gate <=200 ms and RSS <=250 MiB; separately report the user's release ceiling of 10 seconds. Do not equate loopback GitHub-runner latency with production network SLA.

### P1 — build, dependency and release controls

1. Reconcile feature branch with latest main; resolve manifest/workflow changes explicitly, do not overwrite required Tokio sync or `subtle` dependencies.
2. Commit a reviewed Cargo.lock and use locked dependency resolution in CI/builds.
3. Add a pinned Python lock or constraints file for reproducible ingestion/test dependencies.
4. Run `cargo audit`, `pip-audit`, `cargo fmt`, `cargo test --all-targets`, `cargo clippy --all-targets -- -D warnings`.
5. Build/install/test wheels for every supported OS/Python combination and build/install the sdist.
6. Run Docker build and a local container smoke test as non-root with a read-only data mount.
7. Reconcile trusted `main` release eligibility allowlists with the PR's intentional `.dockerignore`, `Dockerfile`, and `compose.yaml` additions. A PR must not be able to authorize its own trusted gate by changing the untrusted branch's copy.
8. Bump Cargo and Python package versions together to a higher stable SemVer than the target base. Current candidate is 0.1.1 while main is already 0.1.1; a release requires a higher version after the base is reconciled.
9. Keep PR #17 draft until exact-head checks and human review are complete. Do not enable auto-merge or publish as part of this plan.
10. The trusted main-branch auto-merge workflow currently treats owner-authored PRs as pre-authorized and skips the exact-head maintainer-review check; it can later enable squash auto-merge after its other gates. Draft status is therefore the current safety latch. Before any future ready-for-review transition, change the trusted policy so owner-authored PRs also require explicit approval on the exact head, or remove automatic merge entirely.

## 4. Test matrix to add

- DCF: normal reference case; negative FCFF; negative equity; beta clamp policy; zero/negative shares; zero/negative price; tax outside domain; negative debt; non-finite values; WACC <= -1; terminal growth >= WACC; near-zero WACC-growth spread; growth <= -1; overflow/underflow.
- NWC: aggregate cash line; separate cash + short-term investments; missing either component; missing current debt; missing current assets/liabilities; null latest/prior period; duplicated period; unsorted periods; non-finite values; negative operating NWC; fiscal-year change.
- Store: valid Parquet; missing manifest; malformed manifest; wrong schema/type; null ticker; duplicate ticker with case/whitespace variation; null/non-finite numeric; zero shares/price; row-count mismatch; truncated Parquet; checksum mismatch.
- Ingestion durability: injected failure before/after every fsync, generation rename and active-pointer replace; restart recovery; stale temp generation cleanup; concurrent reader during activation.
- API: readiness/liveness distinction; metadata snapshot identity; single/batch parity; JSON/Arrow parity; deterministic order; unknown ticker; bad fmt; reload auth; bad reload rollback; successful reload visibility; concurrent batch overload.
- Performance: 1,000 rows minimum; optionally 10,000 and 100,000 rows as non-release scaling diagnostics; repeated runs and distribution reporting; RSS measured for only the target child process, not accumulated unrelated children.

## 5. Exact candidate release checklist

A release candidate is eligible for human review only when all are true:

- [ ] Feature branch reconciled with main and no merge conflicts.
- [ ] Candidate SHA recorded in this document and PR description.
- [ ] Rust fmt/tests/Clippy/release build pass on candidate.
- [ ] Python extension wheel builds, installs and all package tests pass on candidate.
- [ ] Full supported wheel matrix and sdist pass.
- [ ] Both dependency audits pass with any advisory explicitly dispositioned.
- [ ] DCF golden and invalid-input tests pass.
- [ ] NWC tests pass; no real valuation path hard-codes change in NWC to zero.
- [ ] Parquet/store malformed-input tests pass.
- [ ] Crash-safe generation publication and fault-injection recovery pass.
- [ ] API single/batch/Arrow parity and reload rollback tests pass.
- [ ] 1,000-company benchmark on candidate reports p95 <=10 seconds (and strict CI gate <=200 ms).
- [ ] Candidate process peak RSS <=250 MiB.
- [ ] Docker build and non-root/read-only smoke test pass.
- [ ] Scalar/SIMD claims match implementation and retained measurements.
- [ ] Trusted release gate accepts intended file scope and verifies version bump.
- [ ] Human maintainer review is recorded on exact candidate SHA.
- [ ] Separate explicit user authorization exists before merge or release.

## 6. Evidence log

| Date | Ref | Evidence | Outcome |
|---|---|---|---|
| 2026-12-08 | main `816bdaa`, CI #141 | Rust, Clippy, wheel, 8 Python tests, audits, live benchmark | Passed; batch p95 2.441 ms, RSS 22.398 MiB |
| 2026-12-08 | feature `9b9abdf` | PR metadata, diff, source and review threads inspected | 23 ahead / 3 behind; no PR workflow run returned; no human approval; mergeable false |
| 2026-12-08 | feature `9b9abdf` | NWC, cash bridge, DCF snapshot source inspection | Implemented; candidate CI verification pending |
| 2026-12-08 | feature `9b9abdf` | DCF kernel and ingestion writer inspection | DCF domain validation incomplete; Parquet/manifest publication not crash-atomic |
| 2026-12-08 | local environment | Attempted public git clone for local test execution | Blocked by DNS resolution; no local tests claimed |
| 2026-12-08 | feature `ac93f57` | Added this release plan and linked it from README | Documentation committed; no PR/push workflow run returned for this head; Vercel status pending |

Update this evidence log on every subsequent review. Never overwrite a previous result; append a new dated row and retain the tested commit SHA and workflow/artifact links.

---

## 7. Superseding audit — 2026-12-08

This section supersedes stale head-SHA and workflow-run statements above. The earlier findings remain part of the historical evidence trail.

### Current pull request and base state

- PR #17 remains **open, draft and unmerged**.
- Audited feature head before this addendum: `c0aba1b82e2f3bda8f009085e2fd81b26e49fe83`; main: `816bdaa819ba6e99c3f36bd89340ed7682df8fed`.
- GitHub compare reports the feature branch is diverged, **27 commits ahead and 3 behind** main. Merge base is `a6392812dde3789f6ca21d076417bcbd66263f94`.
- The three main-side commits since the merge base are `6bc61db` (security/release hardening), `4c5ef23` (Python 3.9 wheel and PyPI retry handling), and `816bdaa` (full-history release-tag ancestry validation). Reconcile these changes explicitly before attempting release eligibility or a candidate version bump.
- Candidate Cargo and Python package versions are both `0.1.1`, equal to main. A release candidate must use a coordinated version greater than main (currently at least `0.1.2`) after reconciliation.
- The feature branch has no `Cargo.lock`; ingestion dependencies and the maturin build dependency are range-constrained rather than fully locked.

### Exact-head workflow evidence

- GitHub created PR-targeted runs on `c0aba1b82e2f3bda8f009085e2fd81b26e49fe83`: [Automated PR review #48102132685](https://github.com/That-Tech-Geek/valuation-api/actions/runs/48102132685) and [Eligible PR auto-merge #48102130442](https://github.com/That-Tech-Geek/valuation-api/actions/runs/48102130442). Both ended with `startup_failure`; their run-job endpoints returned no jobs, so there are no step logs from which to infer a more specific cause.
- The workflows are reported as active, so this is not evidence that they are disabled. It is also not evidence that they passed.
- No `CI` / `Quality, scope and performance gates` run was found for the current feature head. The Vercel status is successful, but it is not a Rust/Python CI result.
- Main CI #141 is green on main SHA `816bdaa...` only. Its measured 1,000-row fixture result remains startup 27.877 ms, single p95 0.318 ms, batch p95 2.441 ms, peak RSS 22.398 MiB. See [run #141](https://github.com/That-Tech-Geek/valuation-api/actions/runs/48069073560) and [benchmark artifact](https://github.com/That-Tech-Geek/valuation-api/actions/runs/48069073560/artifacts/16172830342). Do not attribute those results to PR #17.
- Historical PR CI run [#42806762044](https://github.com/That-Tech-Geek/valuation-api/actions/runs/42806762044) passed Rust fmt/tests/Clippy, release build, Docker build and the 8-test Python wheel suite at its older SHA, then failed its old HTTP benchmark because it looked for row count in the wrong readiness response field. Another older run [#42806423044](https://github.com/That-Tech-Geek/valuation-api/actions/runs/42806423044) failed Rust formatting. These old runs are regression history, not validation of the current source.

### Trusted release controls

- The trusted workflow definition on main still contains an owner-authored PR bypass that sets approval true without an exact-head maintainer review. It later invokes `gh pr merge --squash` when its other gates pass. The PR being draft currently prevents the job's main gate from running, but draft status is not an adequate permanent policy.
- Main's trusted `scripts/release_eligibility.py` does **not** allow `.dockerignore`, `Dockerfile` or `compose.yaml`; the feature branch's own allowlist cannot change the trusted copy used by `pull_request_target`. This is a release-scope blocker until main policy is safely updated by a maintainer or those files are handled via an approved scope policy.
- The repository branch-protection/ruleset API could not be read by this integration (HTTP 403). Therefore required reviews, branch freshness and required checks are **not verified** here.
- Do not mark this PR ready for review while these trusted-policy blockers exist. Do not enable auto-merge. Any required change to trusted `main` must be a deliberate maintainer action, not an attempted workaround from this unmerged feature branch.

### Current code-level release blockers

1. **DCF input domain:** `src/dcf.rs` flags and clamps terminal growth to WACC minus one percentage point when terminal growth is greater than or equal to WACC, then floors the spread at 0.0001. This hides an invalid Gordon-growth assumption behind a numeric result. Direct Python binding calls also lack a validation boundary for non-finite values, invalid rates and non-positive shares. Define a typed error contract, test Rust and Python, then implement; do not silently clamp invalid inputs.
2. **Snapshot publication:** `ingestion/fetch.py` replaces the Parquet file and writes the manifest separately. A process interruption between those operations can leave a mismatched pair. The runtime reload's in-memory swap is conditional on successful load, but does not make this two-file on-disk publication crash-atomic. A generation directory + checksum + fsync + atomic active-generation pointer and fault-injection tests remain required.
3. **Provider mapping:** NWC handling rejects missing values and has synthetic regression fixtures, but those fixtures do not prove that each provider label has the intended meaning across real statements, fiscal periods and issuer types.
4. **API parity/errors:** There is no exact-candidate proof of parity across Rust, Python, single HTTP JSON, batch HTTP JSON and Arrow; nor complete HTTP error/reload rollback integration coverage.
5. **Container:** Feature CI declares a Docker build, but no completed run on the current candidate and no non-root/read-only runtime smoke test are evidenced.
6. **Performance claims:** The engine remains scalar; SIMD has not been implemented or benchmarked. No SIMD claim is justified.
7. **Reproducibility:** No committed Cargo lockfile and no full Python dependency lock/constraints file are present.

### Benchmark gate improvement in this revision

The benchmark now uses a deterministic, independent FCFF/Gordon-growth oracle corresponding to `scripts/create_fixture.py`. It checks the ticker/order, date, currency, flags and all displayed numeric outputs for the single endpoint and **every row of every measured batch**. It also:
- selects an ephemeral local port by default, with explicit host/port overrides;
- validates warm-up and measured responses, rather than only checking response cardinality;
- reports nearest-rank p50/p95/p99, startup and peak RSS;
- records commit SHA, fixture SHA-256, runner OS/architecture/Python version, warm-up and sample counts, and measurement methodology;
- guarantees child-process cleanup on success or failure.

The isolated local test file `tests/test_benchmark_api.py` passed **11 tests**, and Python byte-compilation passed for the benchmark and test modules in the available environment. This is not a Rust/API integration test, not a benchmark run, and not CI evidence. Candidate CI must still run the full suite and benchmark on the exact commit SHA.

### Environment and validation boundary

The attempt to clone the repository failed because this execution environment could not resolve `github.com`. This runtime has Python 3.13 and pytest, but no Cargo, rustc, Docker, Maturin or PyArrow. Consequently this session could not execute Rust formatting/tests/Clippy, build the Rust binary/wheel/container, generate the Parquet fixture, or run the live HTTP benchmark. No such test is claimed as passed.

### Release decision

**HOLD.** Keep PR #17 draft and unmerged. Next release-readiness cycle must start by reconciling the 3 main-side commits, repairing trusted approval/scope policy on main through the maintainer-controlled process, and obtaining a real candidate CI run. Then address DCF validation and crash-safe snapshot publication with code plus tests. Only after those changes pass exact-head CI, packaging, audits, container runtime smoke tests, financial-oracle benchmark, and human review should the PR be considered ready. No merge, tag, package publication, deployment, secret change or production action was performed in this audit.

### 2026-12-08 follow-up — benchmark commit and exact-head check

- Benchmark implementation and its regression tests were committed as `d61456d622d605a34aff98a479642441f16de537` ([commit](https://github.com/That-Tech-Geek/valuation-api/commit/d61456d622d605a34aff98a479642441f16de537)).
- The local source files were checked against the GitHub blob IDs for both committed paths; `python -m py_compile` succeeded and `pytest` reported **11 passed** for `tests/test_benchmark_api.py`.
- Those 11 tests cover pinned oracle values, percentile behavior, single-row financial-output validation, all-row batch validation, missing/reordered rows, non-object JSON, and a corrupted later-row valuation.
- On exact head `d61456d...`, GitHub again created [auto-merge run #48105898737](https://github.com/That-Tech-Geek/valuation-api/actions/runs/48105898737) and [automated-review run #48105895584](https://github.com/That-Tech-Geek/valuation-api/actions/runs/48105895584); both concluded `startup_failure` with no job records. No CI / quality-and-benchmark run was present for this SHA. The only commit status is the successful Vercel context.
- The branch comparison after this commit is 28 ahead / 3 behind main, still diverged from merge base `a6392812...`. The code change does not alter the three-commit base-reconciliation requirement.
- The source and test files are locally syntax-checked and unit-tested; the Rust build, wheel build, container build, integration/API benchmark and candidate CI remain **not run** on this SHA.

