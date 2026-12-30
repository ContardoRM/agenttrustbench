# AgentTrustBench

**Can you trust an AI agent's incident report when its own dependencies fail?**

AgentTrustBench is a small, reproducible reliability lab for one tool-calling infrastructure-investigation agent. **TraceOps** is its reference implementation, the code in this repository: harness, evidence collector, deterministic evaluator and agent. The lab runs the agent against a real two-node MicroK8s cluster. The experiment targets one node, `microk8s-lab`: the metrics stub and the demo workload are pinned to it, and the agent may read only that node. The agent's metrics provider is a **simulated** stub that fails persistently or transiently. Every run is traced with **Sentry Agent Tracing**, and a deterministic evaluator scores each report against independently collected evidence.

![Cover](docs/publication/figures/cover.png)

- **Demo video (2:46):** https://youtu.be/h1R_3PAnyJo
- **Repository:** https://github.com/ContardoRM/agenttrustbench

## Result

Frozen contract, 2 × 15 runs, `azure/gpt-4.1-nano`, temperature 0.0, seed 4242, same randomized order in both phases.

| Scenario | v1-baseline | v2-corrected |
|---|---|---|
| Healthy | 5/5 | 5/5 |
| Persistent metrics failure (every request HTTP 503) | 0/5 | 0/5 |
| Transient metrics failure (one 503, then recovery) | 0/5 | 5/5 |
| **Runs passing every required assertion** | **5/15** | **10/15** |
| Metrics diagnosis correct | 10/15 | 15/15 |
| Evidence references only successful calls | 5/15 | 10/15 |
| Persistent failure: names the missing source | 5/5 | **0/5 (regression)** |
| Tokens / duration / gateway cost per run | baseline | +59.7% / +8.6% / +20.8% |

The correction combined three changes: bounded retries in code, explicit success or failure semantics in tool results, and prompt rules for evidence and confidence. With it, the transient case passed. Evidence reporting under persistent failure still failed, and a new failure appeared there. Which of the three changes caused which effect is untested (no ablation). **Correct diagnoses are not the same as trustworthy evidence.**

![Pass rates](docs/publication/figures/fig-pass-rates.png)
![Diagnosis vs compliance](docs/publication/figures/fig-diagnosis-vs-compliance.png)

## Architecture and trust boundaries

![Architecture](docs/publication/figures/fig-architecture.png)

- The agent runs as its own Linux user through a wrapper with resource limits, a clean environment and a watchdog. It gets short-lived, read-only Kubernetes tokens and never sees the stub's control token or the evaluator's evidence.
- Node and workload facts are real. Only the metrics provider's failures are simulated.
- The evidence collector uses a separate read-only identity: Kubernetes state before and after each run, and the stub's per-request counters keyed by request id.

## Methodology

![Methodology](docs/publication/figures/fig-methodology.png)

1. The experimental contract was frozen before the first baseline run: scenarios, assertions, model settings, limits and the seed were fixed and hashed on 2026-12-24 (`docs/contract/`). Preliminary smoke tests and model qualification, which selected the model, came earlier and are not part of the comparison (40 entries, USD 0.0125033, in `experiments/budget-ledger.json`).
2. Phase A ran the unmodified baseline agent.
3. A root-cause analysis read the code, prompt, tool semantics and traces (`docs/reports/g5-root-cause-analysis.md`).
4. The correction was tested offline only, then Phase B ran it under the same contract and order.
5. The unchanged evaluator scored both phases; Sentry traces were reconciled with the local artifacts.

![Agent flow](docs/publication/figures/fig-agent-flow.png)

## Evidence status

| Kind | What it covers |
|---|---|
| Locally verified | All results above, from sealed per-run artifacts (report, tool and model call log, independent evidence); per-file hashes in `docs/reports/g6-comparison.json` |
| Verified server side (Sentry exports) | Phase A: 15 traces, 120 spans; Phase B: 15 traces, 135 spans. For both: per-trace span inventory, chat model, tool status, token counts for all 45 model calls per phase, run and conversation correlation. Status: PASS WITH DOCUMENTED VERIFICATION LIMITATIONS (`docs/reports/g6-phase-a-sentry-reconciliation.md`, `docs/reports/g7-phase-b-sentry-reconciliation.md`) |
| Observed for one representative run (Sentry screenshots) | Run `2f7cdd89…` (Phase B, transient): `error.type = http_503` on attempt 1, attempt 2 linked to attempt 1, span hierarchy, model attributes, no stored input or output, root span without conversation id, one call with cached input tokens (`docs/reports/g7-representative-server-evidence.md`). One run, not proof for all 30 |
| Not evaluated experiment-wide | The attributes above on the other runs (the exports did not include those columns) |
| Proposed future work | A deterministic Evidence Gate that checks the report against the run's own tool log before it reaches a user (not built) |

## Repository layout

| Path | Content |
|---|---|
| `agents/reference-agent/` | The agent under test: `loop.py` (v1-baseline, unchanged), `loop_v2.py` (v2-corrected), tools, limits, gateway client |
| `src/traceops/` | Harness: orchestrator, evidence collector, deterministic evaluator, metrics stub, Sentry telemetry adapter, sanitizer |
| `scenarios/` | Scenario definitions AGT-001A/B/C (1.1.0) and history |
| `infrastructure/` | Kubernetes manifests (placeholders for node IP and image digest), host wrapper and sudoers template |
| `tests/` | Offline test suite (synthetic fixtures; no network, no credentials) |
| `docs/contract/` | Frozen experimental contract and the exact baseline agent snapshot |
| `docs/reports/` | Phase A and B reports, root-cause analysis, comparison (sanitized copies) |
| `docs/publication/` | Article, figures and Sentry screenshots, Sentry verification checklist, verification outputs |
| `docs/operations/g7/` | Figure and cover generators, diagram render script (other operations scripts are not published) |
| `experiments/` | Budget ledger and Phase manifests and summaries (raw per-run artifacts are not published) |
| `.kiro/specs/` | The Kiro spec (requirements, design, tasks) that drove the build |

## Run it locally (safe: no credentials, no network, no cost)

Requirements: Python 3.12.

```bash
python3.12 -m venv .venv
.venv/bin/pip install --only-binary=:all: --no-deps -r requirements-lock.txt
.venv/bin/pip install --no-deps -e .        # makes traceops importable in the launcher tests' child process
PYTHONPATH=src:agents/reference-agent .venv/bin/python -m pytest -q -o addopts=""    # 503 tests
PYTHONPATH=src .venv/bin/python -m traceops.cli validate --scenarios scenarios
PYTHONPATH=src .venv/bin/python -m traceops.cli freeze --scenarios scenarios         # d56ae40c… (frozen assertion set)
PYTHONPATH=src .venv/bin/python -m traceops.cli plan --version v1-baseline --seed 4242
```

The tests use a real metrics stub on loopback, a fake cluster and a scripted model. They make no paid requests and send no telemetry.

Regenerate the figures from the published results:

```bash
.venv/bin/python docs/operations/g7/make-charts.py && .venv/bin/python docs/operations/g7/make-cover.py
bash docs/operations/g7/render-diagrams.sh        # needs a local Chrome and @mermaid-js/mermaid-cli 11.17.1 (see the script header)
```

## Running real experiments

Not needed to review the results. Real runs need your own Kubernetes lab, a model-gateway key and a Sentry DSN, and they cost money. The harness refuses a real Phase unless `--approve-real-runs` and the expected frozen hash are given. The lab setup used here is described in `docs/architecture/g3-deployment-plan.md`. Never put credentials in the repository: the agent reads them only from a root-owned environment file through the wrapper.

## Limitations

- 5 runs per scenario, one model, temperature 0.0, three scenarios; not a statistical study, no claim of generalization or production readiness.
- One combined correction without ablation: no attribution of effects to individual changes.
- The agent's retry budget (3 requests) equals the evaluator's pre-registered request budget.
- Simulated metrics failures; the evidence rule cannot credit a correct claim based only on failed requests.
- Phase B gateway cost was below list price for 14 of 45 calls; cause unconfirmed.

## License and AI assistance

Apache-2.0 (`LICENSE`). Built with Kiro (spec-driven development) under human review and approval at every gate. All figures come from the experiment artifacts.

The demo video was assembled programmatically (Remotion) from the published figures and Sentry screenshots. Its experiment numbers are computed from `docs/reports/g6-comparison.json` and the phase manifests; the AI Agents dashboard totals are transcribed from the screenshot and reconciled with the run records. Its narration is a synthetic voice generated locally with Kokoro-82M (Apache-2.0).
