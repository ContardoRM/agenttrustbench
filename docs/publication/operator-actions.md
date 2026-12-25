# Operator actions before submission

Deadline: 2026-12-27, 11:59 PM PST. Order matters: S1 (export) → S2 (screenshots) → V (video) → A (article) → R (repository).

## 1. Repository metadata (item 4)

- Name: `ContardoRM/agenttrustbench`
- Description (≤ 350 characters): `Reliability lab for an AI infrastructure-investigation agent: real Kubernetes, simulated dependency failures, Sentry Agent Tracing, and a deterministic evaluator. Baseline vs corrected agent under a frozen contract: recovery fixed, evidence reporting not.`
- Topics: `ai-agents`, `llm-evaluation`, `agent-reliability`, `sentry`, `observability`, `tracing`, `opentelemetry`, `kubernetes`, `fault-injection`, `spec-driven-development`, `kiro`, `python`
- Licence: Apache-2.0 (already in `LICENSE` and `pyproject.toml`)
- Website field: the DEV article URL, once published
- Create the repository empty (no README, licence or .gitignore from GitHub), so the staged tree is the first commit.

## 2. S1: Phase B Sentry export (item 7): DONE 2026-12-25

Core reconciliation PASS WITH DOCUMENTED VERIFICATION LIMITATIONS (`docs/reports/g7-phase-b-sentry-reconciliation.md`). The export had 15 columns; the attribute columns below were not included. Optional: repeat the export with them to close the NOT EVALUATED items, or use attribute screenshots S2-4a to 4d instead.


Explore → Traces → Spans · project `traceops-ai` · time range **2026-12-24 19:55 to 20:02 UTC**

Filter: `traceops.experiment_id:B-corrected`. If that attribute is not offered as a filter, use the time range alone. The reconciliation ignores spans outside the 15 Phase B traces.

Columns, in this order:

```
id, trace, parent_span, transaction, transaction.span_id, span.op, span.name, span.description, span.status,
span.duration, timestamp, traceops.run_id, traceops.variant, traceops.agent_version, gen_ai.conversation.id,
gen_ai.agent.name, gen_ai.request.model, gen_ai.response.model, gen_ai.tool.name, gen_ai.usage.input_tokens,
gen_ai.usage.output_tokens, error.type, sentry.status.message, traceops.tool_invocation_id, traceops.tool_outcome,
traceops.tool_attempt, traceops.tool_attempt_of,
gen_ai.request.messages, gen_ai.response.text, gen_ai.input.messages, gen_ai.output.messages, gen_ai.tool.input, gen_ai.tool.output
```

The last six are content columns. Their expected value is empty; if the column picker does not offer one, write down its name.

Expected: 135 spans in 15 traces; tokens 45,696 input, 3,381 output.

Optional, same columns, for the deferred Phase A checks: time range 2026-12-24 18:43 to 18:48 UTC, filter `traceops.experiment_id:A-baseline`.

Download as JSONL and tell me where the file is. I will copy it byte for byte into the evidence, then run `reconcile-sentry-phase.py` and the on-host credential scan. **Do not type any key or DSN fragment into Sentry.**

## 3. S2: six Sentry screenshots (item 6): DONE 2026-12-25

22 originals preserved and reviewed (`docs/evidence/g7-screenshots/README.md`); approved copies in `docs/publication/screenshots/`. The table below is kept as the record of what was requested.


Before each capture: close attribute panels that show the org or user email; check for keys, DSN, tokens or IP addresses; use a browser width of about 1600 px. Save PNGs to `~/Desktop/agenttrustbench-shots/` with these names.

| # | File | View | What must be visible |
|---|---|---|---|
| 1 | `s1-span-list.png` | Explore span list, filter `traceops.experiment_id:B-corrected` | `span.op`, `span.status`, token columns; error rows for `execute_tool metrics_query` |
| 2 | `s2-persistent-pair.png` | Two waterfalls side by side (or two shots): A `7a0d11c975c34524926dbff5f2c45c9c`, B `55e8d0d146c54a0d920243cddf2cae24` | A: one red metrics span; B: three red metrics spans, then the final chat |
| 3 | `s3-transient-pair.png` | Waterfalls A `14707847275a4890906fb2fa109102fb`, B `d6b36a633d104efba7b3fedbbdaea932` | A: one red span and the run ends; B: red attempt 1, green attempt 2 |
| 4a | `s4a-attempt1-attributes.png` | B `d6b36a633d104efba7b3fedbbdaea932`, the **error** `execute_tool metrics_query` span, span details → Attributes | `error.type` (expect `http_503`), `sentry.status.message`, `traceops.tool_invocation_id` (expect `tc-2f7cdd89-03`), `traceops.tool_attempt` 1, `gen_ai.tool.name` |
| 4b | `s4b-attempt2-attributes.png` | same trace, the **ok** `execute_tool metrics_query` span, Attributes | `traceops.tool_invocation_id` `tc-2f7cdd89-04`, `traceops.tool_attempt` 2, `traceops.tool_attempt_of` `tc-2f7cdd89-03`, and the parent span shown in the waterfall |
| 4c | `s4c-chat-attributes.png` | same trace, one `chat azure/gpt-4.1-nano` span, Attributes (scroll the full list) | `gen_ai.request.model`, token attributes, and **no** prompt or completion content attributes |
| 4d | `s4d-root-attributes.png` | same trace, the `traceops.run AGT-001C` root span, Attributes (full list) | `traceops.run_id` present, **no** `gen_ai.conversation.id` |
| 5 | `s5-ai-agents-dashboard.png` | Dashboards → AI Agents (Overview, Models or Tools), 18:40 to 20:05 UTC | `azure/gpt-4.1-nano` calls and tokens; `metrics_query` tool errors |
| 6 | `s6-conversation.png` | Conversations view for run `2f7cdd89-8408-49f7-af5f-7c4515fc7df0` (B transient) | One conversation per run; three model turns and the tool calls |

Copy the files into the repository only after I confirm that they contain no sensitive content.

## 4. V: demo recording (item 9; storyboard `demo-storyboard.md`, 2:40)

- [ ] S1 reconciled and S2 captured first, so the video shows verified traces.
- [ ] Screen 1920×1080, browser zoom 110%, notifications off, bookmarks bar hidden, only the Sentry tab open.
- [ ] Sentry signed in, project `traceops-ai`, time range 18:40 to 20:05 UTC, the six traces in shots 2 and 3 open in tabs.
- [ ] Terminal: repository root, large font, history cleared; only the read-only `jq` command from scene 4 is typed.
- [ ] Figures open in a viewer, in scene order: architecture, pass rates, trade-offs, recovery and evidence, diagnosis versus compliance.
- [ ] Caption overlays: "Simulated fault injection" on stub shots; "Phase A = v1 baseline, Phase B = v2 corrected, n = 5 per scenario".
- [ ] Narration recorded separately and checked against `docs/reports/g6-comparison-report.md` (5/15 → 10/15; transient 0/5 → 5/5; persistent 0/5 → 0/5; UNC-MISSING 5/5 → 0/5; +59.7% tokens, +8.6% duration, +20.8% cost).
- [ ] Review the final video frame by frame for the org avatar, emails, keys, IPs and DSNs; blur if needed.
- [ ] Upload (YouTube unlisted or public, or another DEV-embeddable host); keep the duration under 3:00.

## 5. A: article placeholders: RESOLVED 2026-12-25

Demo embed (`https://youtu.be/h1R_3PAnyJo`), repository link and cover URL are set in `article-draft.md`. `article-dev.md` is the DEV-ready copy with absolute image URLs; `image-upload-map.md` lists every image and its fallback. Still the operator's: DEV's AI-assistance option. The table below is kept as the record.

| Placeholder | Required input |
|---|---|
| `cover_image` (front matter) | URL of `figures/cover.png` after uploading it in the DEV editor |
| Demo | Video URL (`{% embed <url> %}`) |
| Code | `https://github.com/ContardoRM/agenttrustbench` after the repository is public, otherwise remove the link |
| AI disclosure (last line) | Choose the DEV AI-assistance option that matches the disclosure paragraph |

Upload every embedded image (`figures/*.png`, 10 files from `screenshots/`) in the DEV editor and replace the relative paths with the returned URLs. Remove the HTML comment at the top before publishing.

## 6. R: repository release

1. Rebuild and recheck: `.venv/bin/python docs/operations/g7/stage-public-release.py`, then the staged pattern scan, the on-host credential scan and pytest from `build/public-staging/` (I can run these on request).
2. Add the screenshots only after the content check (section 3).
3. Initialize a fresh git repository in a copy of `build/public-staging/` and push it to the empty `ContardoRM/agenttrustbench`. **Only after your explicit go-ahead; I do not commit or push.**
4. Set the description, topics and website field from section 1.

## 7. Open after submission (not blockers)

- Deferred Sentry checks that the export may not close (for example, if a column is unavailable).
- The Evidence Gate is future work; the article describes it as not built.
