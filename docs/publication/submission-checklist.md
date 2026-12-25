# G7 submission checklist

Deadline: 2026-12-27, 11:59 PM PST (DEV challenge page). Requirements from the official launch post and challenge page (fetched 2026-12-24).

## 1. Official requirements

| Requirement | Status | Evidence / action |
|---|---|---|
| Agent sends traces to Sentry: model calls, tool calls, token usage | Met | Phase A server export reconciled: 45 chat spans with tokens equal to gateway usage, 45 tool spans, 15 agent spans (`docs/reports/g6-phase-a-sentry-reconciliation.md`) |
| Post uses traces to show setup, performance and debugging | Drafted | `article-draft.md` sections "How I Traced…", "What the Traces Showed", "Results" |
| Traces **and screenshots from Sentry** in the post | Met (2026-12-25) | 22 operator screenshots preserved and reviewed; 16 publication copies in `screenshots/`; 10 embedded in the article |
| Brief write-up | Drafted | ~2,100 words; may need trimming |
| Demo: video or working link | Met (2026-12-25) | https://youtu.be/h1R_3PAnyJo, public, 2:46, approved by the operator (v2, Kokoro narration); embedded in the article |
| Tag `#sentrychallenge` (template also uses `devchallenge`) | Ready | Front matter `devchallenge, sentrychallenge, ai, agents` |
| Use the submission template sections | Ready | What I Built, Demo, Code, How I Traced, What the Traces Showed, Traces and Screenshots, Bonus |
| One entry per participant; 18+; team handles if any | Operator | Confirm |
| Testing credentials if login needed | Not applicable | No login; judges read the post and video |
| Code link | Ready | https://github.com/ContardoRM/agenttrustbench (public, empty until the operator approves the first push) |
| Bonus: Conversations, broken tool calls, wasted tokens | Ready | Conversations view (run `2f7cdd89…`), failed and recovered tool calls, token cost, one observed cached call |
| Credit prior work, no plagiarism | Ready | No third-party code beyond declared dependencies |
| AI disclosure on DEV | Operator | Set DEV's AI-assistance option; disclosure paragraph is in the draft |

## 2. Readiness

| Area | Status | What remains |
|---|---|---|
| Article | Demo embed, repository link and cover URL set; DEV-ready copy `article-dev.md` with absolute image URLs (`image-upload-map.md`); numbers verified (22/22) | After the first push: check the 16 image URLs; paste `article-dev.md` into DEV; set the AI-assistance option; final read |
| Figures | 4 data charts as SVG and PNG; 3 Mermaid diagrams as source | Export `fig-architecture.mmd` (and optionally the other two) to PNG, e.g. mermaid.live or `npx @mermaid-js/mermaid-cli` (not installed here) |
| Demo | Storyboard and narration (2:40) | Record, edit, upload (YouTube or similar), link in the post |
| Sentry evidence | Phase A and Phase B core: PASS WITH DOCUMENTED VERIFICATION LIMITATIONS. Representative run `2f7cdd89…`: `http_503`, attempt linkage and order, hierarchy, model attributes, no input or output, root without conversation id, one cached call, all observed directly (`docs/reports/g7-representative-server-evidence.md`). Dashboard totals reconcile exactly (30 runs + 2 trace-isolation runs) | Experiment-wide, still NOT EVALUATED: the same attributes on the other runs (no attribute export). Not a blocker; the article states the scope |
| Repository | Sanitized candidate builds; 0 credential matches; 503 tests pass from the staged tree | Operator decisions in `release-plan.md` §3; create the public repository; push only after approval |

## 3. Blockers

1. ~~Sentry screenshots~~ done 2026-12-25.
2. ~~Demo video (required)~~ uploaded 2026-12-25: https://youtu.be/h1R_3PAnyJo.
3. ~~Phase B server-side export~~ done 2026-12-25 (core PASS WITH DOCUMENTED VERIFICATION LIMITATIONS). Remaining deferred checks are not blockers; the article states them as unverified.

## 4. Estimated effort

| Task | Estimate |
|---|---|
| Phase B export, reconciliation run, credential scan | done |
| Screenshots and sensitive-content check | done |
| Mermaid export | 10 min |
| Demo recording and editing | 2–3 h |
| Article finalization and DEV formatting (images upload) | 1–1.5 h |
| Repository decisions, final staging, public repository creation | 45 min |
| **Total** | **about 4–5 h** |

## 5. Claims the article must not make

- Production readiness, general validity across models or agents, statistical significance.
- That the correction succeeded overall: persistent failure stays 0/5 and UNC-MISSING regressed 5/5 → 0/5.
- Which of the three changes caused which effect (no ablation).
- Server-side verification of error classification, span hierarchy, extra attributes or stored content, until the operator's export shows it.
- That the existing Desktop screenshots show the experiment.
