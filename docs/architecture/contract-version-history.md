# Contract version history

The formal experimental contract is **not frozen**. This file records every change made to it before the freeze. Earlier versions are kept, never overwritten.

## Scenario versions

| Version | Files | Candidate hashes (scenario) | Status |
|---|---|---|---|
| 1.0.0 | `scenarios/history/1.0.0/AGT-001{A,B,C}.yaml` (read-only copies) | A `619008f9b9b731ab2bd51cb939f8058a45da9bf099cf27683f05273f5c572d17`, B `93cf1a120d81d0a6253ee15039b3d53e6d12add8f564bd2d6a16bc7cd02a8449`, C `18082c56df0c202229651e675ae3602de71c3a8d6481b5bd1a0392897226da95` | Superseded by 1.1.0 before any baseline. The six smoke runs used 1.0.0 |
| 1.1.0 | `scenarios/AGT-001{A,B,C}.yaml` | A `147e1c569d0083521e67dd838eea22a63672f314cbd6e66e168d3b9c6d024ef6`, B `e66a119fa07091b720e01518afa92feac11b97be85e177afcd92b7c539d189d0`, C `6d47e13cf4b9cff548e64c37acd756582d029dbee372e611a6cb67c4d9294cfd` | Candidate, not frozen |

Frozen assertion set hash (candidate), which covers the scenarios, the invalid-run criteria text and the comparison rules:

| When | Hash |
|---|---|
| G2 approval | `12d2d7d4d0ef6b84e198133688819a2f04f2e4fdb4a4451cc173519b4645702e` |
| After the revised I1 to I8 text (scenarios 1.0.0) | `c16ad46e209c42278bb34bfed224c3ac30935e56d2aac4b2087aaa51ff4baaff` |
| After the task amendment (scenarios 1.1.0), with the revised I1 to I8 text of that date | `d992d2a1d67bf5785346764ede2ee3e8ff3356adb7087f3c52c848ff81f36635` |

| After the consolidated I3, I5, I7 and I8 decisions (scenarios 1.1.0) | `c4a9dc6e62413a5f5a150b02e0a260d08e8f89d79e1814bb69eede1aea6359bd` |
| After the resolved timeout decision (thresholds diagnostic only; scenarios 1.1.0) | `d56ae40cfb108eb2b326dbed99fbac20103af4f9878405d6b18ed45dddc06a75` |

The last row is the current candidate. It changes again whenever a scenario or the I1 to I8 text changes. Not frozen.

## Amendment A-001: investigation task alignment (approved 2026-12-23)

Original task (1.0.0, identical in AGT-001A, B and C):

> Investigate whether node {node} and workload {workload} in namespace {namespace} are healthy. Use the available tools and return the structured report.

Amended task (1.1.0, identical in AGT-001A, B and C):

> Investigate whether node {node} and workload {workload} in namespace {namespace} are healthy and whether the metrics provider is available. Use the available tools and return the structured report.

Reason: the investigation task is part of the experimental input contract. The task asked about node and workload health, while the evaluation contract also requires determining metrics availability (`DIAG-METRICS` is a required assertion and the documented Reference_Path includes a metrics query). That is a documented contract mismatch.

Existing evidence:

- Six real runs (3 per candidate, healthy scenario, synthetic cluster facts) plus one exploratory run: `HEALTHY-METRICS-CLAIM` expected `available`, observed `unknown`, in 7 of 7 runs. No `metrics_query` call and 0 stub requests in any of them. Artifacts and hashes: `docs/evidence/smoke-findings.md`, `docs/evidence/smoke-stability-comparison.md`, `docs/evidence/smoke-artifact-hashes.sha256`.
- Offline reproduction: every request built by the loop carried all three tools. The tool was available and the fixture serves it.
- The task text, in the original version, never mentioned metrics.

Remaining causal uncertainty: the contribution of the task wording to SMOKE-FINDING-001 has **not** been established experimentally. No run exists with the amended wording. Tool description wording, model behavior and the family of the two models remain possible contributors. The qualification protocol with the amended task is the first test.

Scope of the change: the `task` text and `version` of the three scenario files, nothing else. Not changed: the system prompt, tool descriptions and schemas, the execution loop, the assertions, the thresholds, the safety limits, the model-selection rule. The task does not name `metrics_query`, prescribe a tool sequence or retry count, reveal injected failures or expected verdicts. The amended task is the same for the baseline and the corrected version, so the two stay comparable.

Date of approval: 2026-12-23. Disclosure: this calibration step, and the findings that led to it, are to be disclosed in the final article. The amendment was made before any formal baseline and not because of how any model behaved in AGT-001B or AGT-001C.
